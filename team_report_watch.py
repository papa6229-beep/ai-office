"""Local report tracking. Only read the configured, verified NateOn conversation."""
import datetime as dt
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing

import team_desk as desk
import team_reports
import report_delivery

DB = desk.ROOT / 'office.db'
REQUEST = re.compile(r'보고서|보고\s*(?:일|용|가능|해|부탁|요청|자료|예정|드|바랍|하|할|기한)|(?:관련|업무|보고)\s*피드백|보완\s*(?:요청|해)|재보고')
FOLLOW = re.compile(r'보고|자료|공유|협의|문의|취합|정리|예정|확인하|제출|마감|전달|보완|까지|가능|일정|잡아|[월화수목금토일]요일|오늘|내일|다음\s*주|차주|팀장|기한|요청|완료|배포|기다리|추가|예상|조사|복귀')
SKIP = re.compile(r'비밀번호|비번|아이디(?!어)|인증번호|계좌번호|급여|인사평가|진급|퇴사|퇴직|면담|징계|경조사|부고|주민번호|권고사직',re.I)
TIME = re.compile(r'(\d{1,2}):(\d{2})\s*(AM|PM|오전|오후)?',re.I)


def compact(text):
    return re.sub(r'\s+', '', text).casefold()


def fingerprint(side, text):
    return hashlib.sha256((side+'|'+compact(text)).encode()).hexdigest()


def read_messages(nodes):
    out=[]
    previous={}
    for kind,value in nodes:
        if kind in ('send_time','receive_time'):
            m=TIME.search(value)
            if m:
                h,minute,part=m.groups()
                h=int(h) if not part else int(h)%12+(12 if part.upper() in ('PM','오후') else 0)
                side=kind.split('_')[0]
                previous[side]=f'{h:02}:{minute}'
                # The Android card's time node precedes its body. A clipped
                # previous bubble must not borrow the next attachment's time.
        if kind in ('receive_message','send_message','send_file_name') and value.strip():
            side=kind.split('_')[0]
            file=kind=='send_file_name'
            key=fingerprint(side,value)
            clock=previous.pop(side,'')
            if file or (side=='send' and report_delivery.URL.search(value)):
                key=hashlib.sha256((side+'|'+value.strip()).encode()).hexdigest()
            out.append(dict(side=side,body=value.strip(),clock=clock,key=key,file=file))
            previous.clear()
        if kind=='send_file_size' and out and out[-1].get('file'):
            out[-1]['size']=value
    return out


def join(older,newer):
    for length in range(min(len(older),len(newer)),0,-1):
        if [x['key'] for x in older[-length:]]==[x['key'] for x in newer[:length]]:
            merged=[dict(x) for x in newer]
            for a,b in zip(older[-length:],merged):
                for field in ('size','clock'):
                    if not b.get(field) and a.get(field):b[field]=a[field]
            return older[:-length]+merged
    return None


def cursor(messages,tail):
    for length in range(min(len(tail),len(messages)),0,-1):
        for i in range(len(messages),length-1,-1):
            if [m['key'] for m in messages[i-length:i]]==tail[-length:]:
                if length>1 or len(messages[i-1]['body'])>=8:
                    return i
    return None


def config(c):
    r=c.execute("SELECT body FROM snapshots WHERE key='reportWatch'").fetchone()
    return json.loads(r[0]) if r else {}


def notifications(sender,since):
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=4)) as c:
        return c.execute("""SELECT received,body FROM office_notifications
            WHERE source='네이트온' AND title=? AND received>? ORDER BY received LIMIT 100""",
            (sender,since)).fetchall()


def screen(guest,tree,sender):
    from nateon_file_send import NATE
    prefix=NATE+':id/'
    labels=[n.get('text') for n in tree.iter('node') if n.get('resource-id')==prefix+'header_title']
    if labels!=[sender]:
        raise ValueError('대화방 확인 필요')
    nodes=[(n.get('resource-id','')[len(prefix):],n.get('text',''))
           for n in tree.iter('node') if n.get('resource-id','').startswith(prefix)]
    if any(re.search('send.*(?:fail|retry|resend)|(?:fail|retry).*send',k) for k,_ in nodes):
        raise ValueError('발신 상태 확인 필요')
    return read_messages(nodes)


def matches(text,body):
    prefix=compact((body or '').rstrip('.…'))
    return len(prefix)>5 and compact(text).startswith(prefix)


def open_inbox(guest,nate,sender):
    """Read-only fallback for a Compose list without accessible room titles."""
    try:
        return nate._open_chat(guest,sender)
    except ValueError as exc:
        if str(exc)!='가상기기 화면에서 지정된 방 하나를 확인하지 못했어요.':
            raise
    import base64,io,os,subprocess,tempfile
    from pathlib import Path
    from PIL import Image
    tree=guest.tree()
    if nate._id(tree,nate.NATE+':id/tab_main') is None:
        raise ValueError('대화방 확인 필요')
    # Enlarge the title column for Korean OCR. Never guess by position or
    # substring. In particular the participant list of a group is not a match.
    frame=Image.open(io.BytesIO(guest.call('exec-out','screencap','-p',binary=True)))
    w,h=frame.size
    left,top=w//6,round(h*580/2400)
    cut=frame.crop((left,top,round(w*700/1080),round(h*2200/2400)))
    scale=min(2,4000/max(cut.size))
    with tempfile.TemporaryDirectory(dir=nate.nateon_guest.ROOT) as tmp:
        path=Path(tmp)/'titles.png'
        cut.resize(tuple(round(k*scale) for k in cut.size)).save(path)
        proc=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',
            base64.b64encode(nate._OCR.encode('utf-16-le')).decode()],
            env=dict(os.environ,AEMEATH_NATE_OCR_IMAGE=str(path)),capture_output=True,
            timeout=30,creationflags=nate.nateon_guest.NO_WINDOW,check=True)
        rows=json.loads(proc.stdout.decode('utf-8-sig'))
    matches=[r for r in rows if compact(r['text'])==compact(sender) and r['x']/scale<w*.11]
    if len(matches)!=1:
        raise ValueError('대화방 확인 필요')
    r=matches[0]
    x,y=left+round(r['x']/scale),top+round(r['y']/scale)
    # Don't tap a row that moved while OCR was running.
    fresh=Image.open(io.BytesIO(guest.call('exec-out','screencap','-p',binary=True)))
    area=(left,y-20,left+w//4,y+20)
    if frame.crop(area).tobytes()!=fresh.crop(area).tobytes():
        raise ValueError('대화 동기화 대기')
    guest.call('shell','input','tap',str(x),str(y))
    def verified(t):
        header=nate._id(t,nate.NATE+':id/header_title')
        return t if header is not None and header.get('text')==sender else None
    return guest.wait(verified,'대화방 확인 필요',seconds=8)


def collect(cfg,alerts):
    import nateon_guest as ng
    import nateon_file_send as nate
    sender=cfg['sender']
    watch_delivery=report_delivery.enabled(sender)
    if not watch_delivery and not alerts and not ng._port_open(ng.PORTS[0]):
        raise ValueError('네이트온 연결 대기')
    class Reader(nate.Guest):
        # Loading a report preview can take longer than a normal text screen.
        def call(self,*args,**kwargs):
            if args==('shell','-T','sh','-s'):
                kwargs.setdefault('timeout',32)
            return super().call(*args,**kwargs)
    ng.connect()
    with ng._startup_lock(time.monotonic()+3,'send.lock'):
        guest=Reader()
        tree=guest.tree()
        if tree.tag=='unavailable':
            raise ValueError('기기 화면 응답 지연')
        header=nate._id(tree,nate.NATE+':id/header_title')
        if header is None or header.get('text')!=sender:
            if not watch_delivery and not alerts and not cfg.get('waiting'):
                raise ValueError('수신 대기')
            tree=open_inbox(guest,nate,sender)
        latest=screen(guest,tree,sender)
        if not latest:
            raise ValueError('대화 확인 필요')
        # A new notification can precede the synchronized chat by a few seconds.
        # Do not consume it until the actual request is also visible.
        request_alerts=[b for _,b in alerts if b and REQUEST.search(b) and not SKIP.search(b)]
        messages=latest
        # On the dedicated guest only, bridge a clipped long message with exact overlap.
        moved=0
        try:
            for _ in range(6):
                pos=cursor(messages,cfg['tail'])
                if pos is not None and all(any(m['side']=='receive' and matches(m['body'],b)
                                               for m in messages) for b in request_alerts):
                    return messages[pos:],latest
                if pos is not None:
                    raise ValueError('대화 동기화 대기')
                # When the previous tail has scrolled off, a long, unique
                # notification can anchor the first request in the new batch.
                if not watch_delivery and request_alerts and len(compact(request_alerts[0]))>=30:
                    hits=[i for i,m in enumerate(messages) if m['side']=='receive' and matches(m['body'],request_alerts[0])]
                    if len(hits)==1 and all(any(m['side']=='receive' and matches(m['body'],b)
                                                 for m in messages[hits[0]:]) for b in request_alerts):
                        return messages[hits[0]:],latest
                if nate._id(tree,nate.NATE+':id/view_list') is None:
                    break
                guest.call('shell','input','swipe','113','512','113','1710','525')
                moved+=1
                tree=guest.tree()
                earlier=screen(guest,tree,sender)
                merged=join(earlier,messages)
                if not merged or len(merged)==len(messages):
                    break
                messages=merged
        finally:
            for _ in range(moved):
                screen(guest,tree,sender)
                guest.call('shell','input','swipe','114','1850','114','385','340')
                tree=guest.tree()
                current=screen(guest,tree,sender)
                if current and current[-1]['key']==latest[-1]['key']:
                    break
        raise ValueError('이전 대화와 연결 확인 필요')


def calendar_dates(body,day):
    dates=[]
    for m in re.finditer(r'(?<!\d)(\d{1,2})\s*(?:월\s*|/)(\d{1,2})일?(?!\d)',body):
        try:
            value=dt.date(day.year,int(m[1]),int(m[2]))
            if day.month==12 and value.month==1:
                value=value.replace(year=day.year+1)
            dates.append(value)
        except ValueError:
            continue
    if dates:
        return list(dict.fromkeys(dates))
    for token,offset in [('모레',2),('내일',1),('오늘',0)]:
        if token in body:
            return [day+dt.timedelta(days=offset)]
    m=re.search(r'(다음\s*주|차주|이번\s*주)?\s*([월화수목금토일])요일',body)
    if m:
        delta='월화수목금토일'.index(m[2])-day.weekday()
        if m[1] and not m[1].startswith('이번'):
            delta+=7
        elif delta<0:
            delta+=7
        return [day+dt.timedelta(days=delta)]
    return []


def put(c,key,messages,events,*,points=None,summary=None):
    t=desk.detail(c,key)
    if t.get('priority')!=team_reports.MARK:
        raise ValueError('보고서 대상 확인 필요')
    raw=t['raw']
    info=raw.setdefault('info',{})
    known={m.get('key') for m in info.get('requests',[])}
    updates=[m for m in messages if m['key'] not in known]
    if not updates:
        return 0
    info['requests']=list(reversed(updates))+info.get('requests',[])
    if points is not None:
        info['points']=points
    request=any(x['side']=='receive' and REQUEST.search(x['body']) for x in updates)
    if summary:
        info['brief']=summary
    elif request or not (t['state']=='완료' and raw.get('deliveryId')):
        # A later reply does not confirm a submission or replace agreed dates.
        raw['reportPreview']=updates[-1]['label']+' · '+updates[-1]['body'].splitlines()[0][:100]
    plan=raw.setdefault('reportPlan',[])
    for event in events:
        if not any((e['date'],e['title'])==(event['date'],event['title']) for e in plan):
            plan.append(event)
    raw['reportChanged']=desk.now()
    local=json.loads(c.execute('SELECT local FROM tasks WHERE id=?',(key,)).fetchone()[0])
    if request:
        local['state']='진행 중'
    c.execute('UPDATE tasks SET raw=?,local=?,changed=?,rev=rev+1,seen=0 WHERE id=?',
              (desk.dump(raw),desk.dump(local),desk.now(),key))
    return len(updates)


def message(row,when,sender):
    return dict(label=sender if row['side']=='receive' else '내 답변',side=row['side'],
                when=when,key=when+'|'+row['key'],body=row['body'])


def route(c,cfg,rows,alerts,channel='네이트온'):
    now=dt.datetime.now(desk.TZ)
    active=cfg.get('active')
    recent=cfg.get('lastRelevant',0)
    groups={}
    scheduled={}
    for row in rows:
        text=row['body']
        incoming=row['side']=='receive'
        is_request=incoming and REQUEST.search(text)
        if is_request and re.fullmatch(r'(?:네|넵)?[ ,.!]*보고서?(?:는|를|도)?\s*(?:잘\s*)?(?:받았습니다|확인했습니다|확인했어요|감사합니다|수고하셨습니다)[ .!~]*(?:감사합니다[ .!~]*)?',text):
            continue
        if SKIP.search(text):
            active=None
            continue
        hits=[k for k,words in cfg['topics'].items() if any(
            compact(w) in compact(text) and not re.search(r'언제까지|보고가능|알려주세요|부탁드립니다',compact(w))
            for w in words)]
        if not is_request and len(hits)==1 and FOLLOW.search(text):
            active=hits[0]
            recent=now.timestamp()
        if not is_request and (not active or now.timestamp()-recent>3600 or not FOLLOW.search(text)):
            continue
        if is_request:
            if len(hits)==1:
                active=hits[0]
            elif len(hits)>1 or not active or now.timestamp()-recent>3600 or len(text)>220:
                title=text.splitlines()[0].strip()[:80]
                active=team_reports.create(c,title,instruction='새 보고 요청 · 내용과 연결 대상 확인',start=now.date().isoformat(),info={'from':channel+' · '+cfg['sender']})
                if len(title)>6 and not re.search(r'언제까지|보고가능|알려주세요|부탁드립니다',compact(title)):
                    cfg['topics'][active]=[title]
        if not active:
            continue
        recent=now.timestamp()
        stamp=next((ts for ts,b in alerts if incoming and matches(text,b)),None)
        day=dt.datetime.fromtimestamp(stamp,desk.TZ).date() if stamp else now.date()
        clock=dt.datetime.fromtimestamp(stamp,desk.TZ).strftime('%H:%M') if stamp else row['clock']
        when=day.isoformat()+' '+(clock or now.strftime('%H:%M')+' 확인')
        event=message(row,when,cfg['sender'])
        event['via']=channel
        groups.setdefault(active,[]).append(event)
        if not re.search(r'취소|연기|미정|어렵|불가|지난|완료했던',text):
            for line in text.splitlines():
                if not re.search(r'까지|예정|공유|전달|보고|잡아|취합|가능|정리|제출|하겠',line):
                    continue
                for date in calendar_dates(line,day):
                    if day<=date<=day+dt.timedelta(days=90):
                        scheduled.setdefault(active,[]).append(dict(date=date.isoformat(),kind='확인 필요',
                            title=line.strip()[:85],detail='대화에서 추출한 일정 후보 · '+when))
    cfg.update(active=active,lastRelevant=recent,waiting=bool(active and now.timestamp()-recent<3600))
    return sum(put(c,k,ms,scheduled.get(k,[])) for k,ms in groups.items())


def collect_hanbiro(cfg):
    """Only new, named inbound requests in one matching notification room."""
    with desk.connection() as c:
        prev=c.execute("SELECT body FROM snapshots WHERE key='reportHanbiro'").fetchone()
    state=json.loads(prev[0]) if prev else {}
    since=state.get('since',time.time()) if state.get('sender')==cfg['sender'] else time.time()
    until=time.time()
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=4)) as c:
        rooms=c.execute("""SELECT id FROM notification_rooms WHERE source='Hanbiro Talk'
            AND kind='notification' AND title=?""",(cfg['sender'],)).fetchall()
        if len(rooms)>1:raise ValueError('한비로 동명 대화 확인 필요')
        incoming=c.execute("""SELECT posted,body FROM notification_room_messages
            WHERE room_id=? AND direction='in' AND sender=? AND posted>? AND posted<=?
            ORDER BY posted,id""",(rooms[0][0],cfg['sender'],since,until)).fetchall() if rooms else []
    alerts=[(stamp,b) for stamp,b in incoming if b and REQUEST.search(b) and not SKIP.search(b)]
    batch=[dict(side='receive',body=b,clock='',key=fingerprint('receive',b)) for _,b in alerts]
    with desk.connection(True) as c:
        current=config(c)
        if not current.get('enabled') or current['sender']!=cfg['sender']:return
        tracker=dict(sender=current['sender'],topics=dict(current['topics']))
        count=route(c,tracker,batch,alerts,'한비로') if batch else 0
        if tracker['topics']!=current['topics']:
            current['topics']=tracker['topics']
            desk.snapshot(c,'reportWatch',current)
        desk.snapshot(c,'reportHanbiro',dict(sender=cfg['sender'],since=until,
                      state='알림 확인' if rooms else '지정 대화 수신 대기',changed=count))


def run():
    if not desk.DATABASE.exists():
        return
    with desk.connection() as c:
        cfg=config(c)
    if not cfg.get('enabled'):
        return
    try:
        collect_hanbiro(cfg)
        with desk.connection() as c:cfg=config(c)
    except (ValueError,sqlite3.Error):
        with desk.connection(True) as c:
            r=c.execute("SELECT body FROM snapshots WHERE key='reportHanbiro'").fetchone()
            previous=json.loads(r[0]) if r else {}
            desk.snapshot(c,'reportHanbiro',dict(previous,state='대화 확인 필요',changed=0))
    try:
        alerts=notifications(cfg['sender'],cfg['since'])
        rows,latest=collect(cfg,alerts)
        with desk.connection(True) as c:
            if config(c)!=cfg:
                return
            count=report_delivery.route(c,cfg,rows,alerts,route)
            if alerts:
                cfg['since']=max(x[0] for x in alerts)
            cfg['tail']=[m['key'] for m in latest[-7:]]
            desk.snapshot(c,'reportWatch',cfg)
            desk.snapshot(c,'reportCheck',dict(state='확인',changed=count))
    except Exception as error:
        reason=str(error) if type(error) is ValueError and str(error) in {
            '기기 화면 응답 지연','발신 상태 확인 필요','대화방 확인 필요','네이트온 연결 대기','수신 대기','대화 동기화 대기','대화 확인 필요','이전 대화와 연결 확인 필요'} else '대화 연결 확인 필요'
        with desk.connection(True) as c:
            desk.snapshot(c,'reportCheck',dict(state=reason,changed=0))
    if report_delivery.enabled(cfg.get('sender')):
        report_delivery.reconcile()


if __name__=='__main__':
    run()

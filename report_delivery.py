"""File/link handoff ledger for a verified outbound NateOn conversation only."""
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit,unquote

import file_operations as ops
import team_desk as desk
import team_reports as reports

def settings():
    try:
        private=json.loads((desk.STORE/'report-delivery.json').read_text('utf-8-sig'))
        root=Path(private['archive'])
        sender=private['sender']
        if isinstance(sender,str) and sender.strip() and root.is_absolute() and len(root.parts)>2:
            return sender,root
    except (OSError,KeyError,TypeError,ValueError):
        pass
    return '',None


RECIPIENT,ROOT=settings()


def enabled(sender):
    return bool(RECIPIENT and sender==RECIPIENT and ROOT)


FORMATS={'.docx','.doc','.pptx','.ppt','.xlsx','.xls','.pdf','.hwp','.hwpx','.html','.htm'}
URL=re.compile(r"https?://[^\s<>\"']+",re.I)
REPORT=re.compile('보고서|보고드립니다|보고자료|보고합니다|최종보고|검토보고|보고드립|결과보고|보완보고|보고용|보고파일|실적보고|현황보고|보고$')
HOLD=re.compile('초안|샘플|예시|참고용|참고자료|미완성|검토용|작성중|테스트링크|전달예정|전달드릴|보낼예정|보내드릴|아직|취소|오발송|잘못보|최종본아|비밀번호|인증번호|로그인|otp|draft')
GENERIC={'업무','보고','요청','관련','보고서','보고드립니다','제출','최종본','확인','결과','자료','추가','계획','진행','현황','완료','작성','전달','검토','피드백','관련하여','입니다','보완','대상','분석','현황보고','웹디자인팀','마케팅팀'}
def norm(x):
    return re.sub('[^가-힣a-z0-9]','',str(x).lower()).replace('섬네일','썸네일').replace('움썸네일','움직이는썸네일')

def tokens(x):
    return {norm(w) for w in re.findall('[가-힣a-zA-Z]{2,}',x) if norm(w) not in GENERIC}

def digest(b):
    return hashlib.sha256(b).hexdigest()

def visible_url(body):
    hits=list(dict.fromkeys(u.rstrip('.,;)>]') for u in URL.findall(body)))
    if len(hits)!=1:return ''
    url=hits[0]
    try:
        parsed=urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password or len(url)>2000 or '\\' in url:return ''
        if re.search(r'(?:^|[?&])(token|signature|password|access_token|code|auth|key)=',parsed.query,re.I):return ''
    except ValueError:return ''
    return url


def evidence_files(year):
    # No recursion through links, unrelated drives or other employees' folders.
    for y in (year,year-1):
        base=ROOT/str(y)
        if not base.is_dir() or base.is_symlink() or base.is_junction():continue
        for parent,dirs,names in os.walk(base):
            dirs[:]=[n for n in dirs if n not in ('작성중','별도 초안','참고자료','네이트온 제출본')
                     and not Path(parent,n).is_junction() and not Path(parent,n).is_symlink()]
            for name in names:
                yield Path(parent,name)


def link_label(url,year):
    labels=[]
    for path in evidence_files(year):
        if path.suffix.lower()!='.url':continue
        try:
            if path.is_symlink() or path.stat().st_size>8192:continue
            fields=ops._guard(path,source=True).read_text('utf-8-sig').splitlines()
            if 'URL='+url in fields:labels.append(path.stem)
        except (OSError,ValueError):continue
    return ' '.join(dict.fromkeys(labels))


def fits(size,label):
    m=re.search(r'([\d,.]+)\s*([KMG]?B)',label.upper())
    if not m:return False
    number=m[1].replace(',','')
    factor={'B':1,'KB':1024,'MB':1024**2,'GB':1024**3}[m[2]]
    try:return abs(float(number)*factor-size)<=max(.5*factor*10**(-len(number.partition('.')[2])),.49)
    except ValueError:return False


def original(item):
    # A visible sent card proves submission. Copy only a single content identity
    # matching BOTH the exact filename and displayed size, never the newest draft.
    name=item['name']
    if not name or not item.get('size'):return None
    roots=[Path.home()/n for n in ('Downloads','Desktop','Documents')]
    candidates=[folder/name for folder in roots]
    candidates.extend(p for p in evidence_files(int(item['date'][:4])) if p.name==name)
    found={}
    for path in candidates:
        try:
            if not path.is_file() or path.is_symlink():continue
            path=ops._guard(path,source=True)
            stat=path.stat()
            if stat.st_mtime>item['observed']+2:continue
            if stat.st_size>25*1024**2 or not fits(stat.st_size,item['size']):continue
            data=path.read_bytes()
            if len(data)!=stat.st_size or path.stat().st_mtime_ns!=stat.st_mtime_ns:continue
            found[digest(data)]=data
        except (OSError,ValueError):continue
    return next(iter(found.values())) if len(found)==1 else None


def archive(item,data):
    folder=ROOT/item['date'][:4]/'네이트온 제출본'/item['date'][5:].replace('-','')
    if not ROOT.is_dir():raise OSError('archive unavailable')
    for p in [ROOT,folder.parent.parent,folder.parent,folder]:
        if p.is_junction() or p.is_symlink():raise ValueError('archive link')
        p.mkdir(exist_ok=True)
    folder=ops._guard(folder)
    if item['url']:
        name=re.sub(r'[\\/:*?"<>|\x00-\x1f]','_',item['title'])[:85]+' 웹 보고서.url'
        data=('[InternetShortcut]\r\nURL='+item['url']+'\r\n').encode('utf-8')
    else:
        name=item['name']
    target=folder/ops._name(name)
    if target.exists():
        if not target.is_symlink() and target.is_file() and target.stat().st_size==len(data) and target.read_bytes()==data:
            return str(target)
        target=folder/(target.stem+'_'+digest(data)[:12]+target.suffix)
    if target.exists():
        if target.is_symlink() or target.read_bytes()!=data:raise ValueError('archive conflict')
        return str(target)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        tmp=Path(f.name)
        try:f.write(data)
        except Exception:
            f.close();tmp.unlink(missing_ok=True);raise
    try:
        os.link(tmp,target)
        if digest(target.read_bytes())!=digest(data):raise OSError('archive mismatch')
    finally:tmp.unlink(missing_ok=True)
    return str(target)


def select(c,cfg,item):
    label=item['label']
    text=norm(label)
    ranked=[]
    for rec in reports.cases(c):
        key=rec['id']
        t=desk.detail(c,key)
        origin=t['raw'].get('info',{}).get('from','')
        if origin and origin not in ('네이트온 · '+cfg['sender'],'업무총괄','직접 등록'):continue
        title=norm(t['title'])
        exact=any(item['url'] and item['url']==h.get('link') or item['name'] and
                  item['name']==h.get('fileName') for h in t['history'])
        words={norm(w) for w in cfg['topics'].get(key,[]) if len(norm(w))>=4
               and not re.search('언제까지|알려주세요|부탁드립니다|보고가능',norm(w))}
        common={w for w in tokens(t['title']) if w in text}
        score=100 if exact else 80 if len(title)>=5 and title in text else 0
        if not score and any(w in text for w in words):score=50
        if not score and (len(common)>=2 or any(len(w)>=4 for w in common)):score=35
        if score:ranked.append((score,key))
    ranked.sort(reverse=True)
    if len(ranked)==1:return ranked[0][1]
    if ranked:
        if ranked[0][0]>=80 and ranked[0][0]>ranked[1][0]:return ranked[0][1]
        item['ambiguous']=True
    return ''


def identify(c,cfg,item):
    name,url=item['name'],item['url']
    caption=item.get('caption','')
    if HOLD.search(norm(name+' '+caption)) or re.search('급여|비밀번호|계좌번호|주민번호|인증번호',name+caption):return 'skip'
    local=link_label(url,int(item['date'][:4])) if url else ''
    label=(Path(name).stem if name else local+' '+unquote(urlsplit(url).path))+' '+caption
    item['label']=label
    explicit=bool(REPORT.search(norm(label)) or REPORT.search(norm(Path(name).stem)))
    key=select(c,cfg,item)
    if url and not (explicit or local):
        # Generic links remain private pending context. Never fetch a messenger URL.
        return 'wait'
    if not key and not explicit:return 'skip'
    if not key:
        if not item.get('ambiguous') and name and REPORT.search(norm(Path(name).stem)) and tokens(Path(name).stem):
            item['title']=re.sub(r'[_ ]+',' ',Path(name).stem)[:160]
            return 'new'
        return 'review'
    if name and not explicit and not re.search(r'실행계획|운영현황|인수인계|업무분장|결과분석|최종본|개선방안',norm(name)):
        return 'review'
    item['task']=key
    item['title']=desk.detail(c,key)['title']
    return 'matched'


def record(c,item,blob=None,*,recover=False):
    key=item['task']
    t=desk.detail(c,key)
    if t['priority']!=reports.MARK or t['source']!='직접 등록':raise ValueError('case mismatch')
    if recover:
        latest=next((h for h in t['history'] if h.get('author')==reports.FINAL and h['kind']=='결과 보고'),{})
        if (t['state']!='완료' or t['raw'].get('deliveryId')!=item['id']
                or latest.get('sentName')!=item['name']):return False
    stamp=item['date']+(' '+item['clock'] if item.get('clock') else ' 확인')
    note=stamp+' · 네이트온 '+RECIPIENT+' 전달 확인'
    if item['name']:note+=' · '+item['name']
    if item['url'] or blob:
        op=dict(op='report',id=key,rev=t['rev'],author=reports.FINAL,text=note,link=item['url'])
        if blob:
            op['file']=dict(name=item['name'],data=base64.b64encode(blob).decode('ascii'))
        desk.edit(c,op)
        if blob:
            item['fileId']=next(h['fileId'] for h in desk.detail(c,key)['history'] if h.get('fileId'))
    else:
        desk.record(c,key,'결과 보고',dict(author=reports.FINAL,text=note+' · 원본 확인 대기',sentName=item['name']))
    t=desk.detail(c,key)
    raw=t['raw']
    fmt='웹' if item['url'] else Path(item['name']).suffix.lstrip('.').upper()
    raw.update(deliveryId=item['id'],deliveredAs=fmt,deliveredOn=item['date'],
               reportPreview=stamp+' 보고 완료 · 네이트온 '+RECIPIENT+' · '+fmt)
    for i,e in enumerate(raw.get('reportPlan',[])):
        if e['date']==item['date'] and e.get('kind')=='확인 필요' and re.search('보고|전달|제출',e['title']):
            e['kind']='보고 완료'
            desk.record(c,key,'메모',dict(author='보고 일정',text=f"#{i+1} 확인 완료 · {e['date']} {e['title']}"))
    c.execute('UPDATE tasks SET raw=? WHERE id=?',(desk.dump(raw),key))
    if t['state']!='완료':
        desk.edit(c,dict(op='assign',id=key,rev=t['rev'],state='완료'))
    else:
        c.execute('UPDATE tasks SET rev=rev+1,changed=? WHERE id=?',(desk.now(),key))
    return True


def init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS nate_report_delivery(
        id TEXT PRIMARY KEY,state TEXT NOT NULL,body TEXT NOT NULL)''')


def store(c,item,state):
    item['state']=state
    c.execute('INSERT INTO nate_report_delivery VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state, body=excluded.body',
              (item['id'],state,desk.dump(item)))


def process(c,cfg,item):
    outcome=identify(c,cfg,item)
    if outcome=='skip':return
    if outcome not in ('matched','new'):
        if outcome=='wait' and not re.search(r'vercel\.app|report|보고서|\.html',unquote(item['url']),re.I):
            return
        store(c,item,'대상 확인')
        return
    if not item['url'] and not item.get('size'):
        store(c,item,'발신 카드 확인')
        return
    if outcome=='new':
        item['task']=reports.create(c,item['title'],start=item['date'],info={'from':'네이트온 · '+cfg['sender']})
    # Stage a durable intent before touching D:. Archive only committed deliveries.
    blob=original(item) if item['name'] else None
    record(c,item,blob)
    cfg.update(active=item['task'],lastRelevant=item['observed'],waiting=True)
    store(c,item,'보관 대기' if blob or item['url'] else '원본 확인')


def caption(row):
    if row.get('file') or row['side']!='send' or URL.search(row['body']):return ''
    body=row['body']
    if len(body)>400 or not (REPORT.search(norm(body)) or HOLD.search(norm(body))):return ''
    return body


def route(c,cfg,rows,alerts,route_messages):
    """Preserve chronology: a later revision request reopens a submitted case."""
    if not enabled(cfg['sender']):return route_messages(c,cfg,rows,alerts)
    init(c)
    now=dt.datetime.now(desk.TZ)
    pre=cfg.get('deliveryContext',{})
    count=0
    if pre.get('id') and now.timestamp()-pre['at']<600 and rows and caption(rows[0]):
        pending=c.execute("SELECT body FROM nate_report_delivery WHERE id=? AND state='대상 확인'",(pre['id'],)).fetchone()
        if pending:
            item=json.loads(pending[0])
            item['caption']=caption(rows[0])
            c.execute('DELETE FROM nate_report_delivery WHERE id=?',(pre['id'],))
            process(c,cfg,item)
    buffer=[]
    for i,row in enumerate(rows):
        url=visible_url(row['body']) if row['side']=='send' and not row.get('file') else ''
        name=row['body'] if row['side']=='send' and row.get('file') else ''
        if not (url or name):
            buffer.append(row)
            continue
        if buffer:
            count+=route_messages(c,cfg,buffer,alerts)
            buffer=[]
        if name:
            try:ops._name(name)
            except ValueError:continue
            if Path(name).suffix.casefold() not in FORMATS:continue
        if row.get('failed'):continue
        day=now.date()
        if row.get('clock') and row['clock']>now.strftime('%H:%M') and now.hour<4:
            day-=dt.timedelta(days=1)
        ident=digest(desk.dump([cfg['sender'],day.isoformat(),row['clock'],name,url]).encode())
        if c.execute('SELECT 1 FROM nate_report_delivery WHERE id=?',(ident,)).fetchone():continue
        after=caption(rows[i+1]) if i+1<len(rows) else ''
        before=caption(rows[i-1]) if i else (pre.get('caption','') if now.timestamp()-pre.get('at',0)<600 else '')
        if i>=2 and (rows[i-2].get('file') or URL.search(rows[i-2]['body'])):before=''
        inline=URL.sub('',row['body']).strip()[:400] if url else ''
        # A separate file followed by a URL must not inherit the URL's subject.
        note=inline or after or before
        if name and REPORT.search(norm(Path(name).stem)):
            note=next((s for s in (before,after) if HOLD.search(norm(s))),'')
        item=dict(id=ident,date=day.isoformat(),clock=row['clock'],observed=now.timestamp(),
                  size=row.get('size',''),name=name,url=url,caption=note)
        process(c,cfg,item)
        if i==len(rows)-1:cfg['deliveryContext']=dict(at=now.timestamp(),id=ident)
    if buffer:count+=route_messages(c,cfg,buffer,alerts)
    if rows and not (rows[-1].get('file') or (rows[-1]['side']=='send' and visible_url(rows[-1]['body']))):
        cfg['deliveryContext']=dict(at=now.timestamp(),caption=caption(rows[-1]))
    return count


def reconcile():
    """Retry private storage only. No message sending or URL navigation."""
    with desk.connection(True) as c:
        init(c)
        for ident,state,body in c.execute("""SELECT id,state,body FROM nate_report_delivery
                WHERE state IN ('원본 확인','보관 대기') ORDER BY rowid DESC LIMIT 30""").fetchall():
            item=json.loads(body)
            try:
                data=None
                if state=='원본 확인':
                    data=original(item)
                    if not data:continue
                    if not record(c,item,data,recover=True):
                        store(c,item,'이전 제출 기록')
                        continue
                    store(c,item,'보관 대기')
                if not item['url'] and data is None:
                    match=c.execute('SELECT data FROM files WHERE id=? AND task=? AND name=?',
                        (item['fileId'],item['task'],item['name'])).fetchone()
                    if not match:continue
                    data=bytes(match[0])
                try:item['archive']=archive(item,data)
                except ValueError:continue
                store(c,item,'보관 완료')
            except OSError:
                continue
        recent=[]
        for state,body in c.execute("""SELECT state,body FROM nate_report_delivery
                WHERE state!='이전 제출 기록' ORDER BY (state!='보관 완료') DESC,rowid DESC LIMIT 20"""):
            item=json.loads(body)
            recent.append(dict(id=item['id'],state=state,task=item.get('task'),title=item.get('title')
                 or item['name'] or urlsplit(item['url']).hostname,day=item['date'],clock=item['clock']))
        desk.snapshot(c,'reportDelivery',dict(items=recent,enabled=True))

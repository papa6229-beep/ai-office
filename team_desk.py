"""Private, loopback-only team desk. Source snapshots and local decisions stay separate."""
import argparse
import base64
import datetime as dt
import json
import re
import secrets
import sqlite3
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import office_security
import company_overview as site

ROOT = Path(__file__).resolve().parent
STORE = ROOT / 'local_backups' / 'team-desk'
DATABASE = STORE / 'desk.sqlite3'
PORT = 8775
OLD_PORT = 8774
TZ = dt.timezone(dt.timedelta(hours=9))
TEAMS = ('마케팅', '웹디자인', '공동')
STATES = ('미배정', '진행 중', '보고 대기', '검토 중', '보류', '완료')
TOKEN = secrets.token_hex(32)
LOCK = threading.Lock()
CHECK_HOURS = tuple(range(9,22,2))
OFFICE = 'http://127.0.0.1:8765'
WEB = 'https://webdesign-daily-report.vercel.app'


def now():
    return dt.datetime.now(TZ).isoformat(timespec='seconds')


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


@contextmanager
def connection(write=False):
    STORE.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(DATABASE, timeout=10)) as c, c:
        c.row_factory = sqlite3.Row
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield c


def init():
    with connection(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (
          id TEXT PRIMARY KEY, source TEXT, raw TEXT, local TEXT DEFAULT '{}',
          rev INTEGER DEFAULT 1, changed TEXT, seen INTEGER DEFAULT 0, missing INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS history (
          seq INTEGER PRIMARY KEY, task TEXT, at TEXT, kind TEXT, payload TEXT);
        CREATE INDEX IF NOT EXISTS history_by_task ON history(task,seq);
        CREATE TABLE IF NOT EXISTS snapshots (key TEXT PRIMARY KEY, at TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, task TEXT, name TEXT, data BLOB);
        CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, result TEXT);
        """)


def snapshot(c, key, data):
    at = now()
    if key == 'scheduled':
        # Keep each claim and its outcome together. Include the last pre-upgrade run.
        saved = c.execute("SELECT body FROM snapshots WHERE key='scheduledHistory'").fetchone()
        history = json.loads(saved[0]) if saved else []
        prev = c.execute("SELECT at,body FROM snapshots WHERE key='scheduled'").fetchone()
        if prev and not history:
            history.append(dict(json.loads(prev[1]), at=prev[0]))
        history = [dict(data, at=at)] + [r for r in history if r['slot'] != data['slot']]
        c.execute('INSERT OR REPLACE INTO snapshots VALUES (?,?,?)',
                  ('scheduledHistory', at, dump(history[:70])))
    c.execute('INSERT OR REPLACE INTO snapshots VALUES (?,?,?)', (key, at, dump(data)))


def record(c, key, kind, payload):
    c.execute('INSERT INTO history(task,at,kind,payload) VALUES (?,?,?,?)',
              (key, now(), kind, dump(payload)))


def merge(c, source, incoming, *, full=True):
    old = {r['id']: r for r in c.execute('SELECT * FROM tasks WHERE source=?', (source,))}
    if not incoming and old:
        raise ValueError('원본 목록이 비어 있어 기존 자료를 유지했습니다.')
    changes = 0
    for key, data in incoming.items():
        prev = old.get(key)
        if not prev:
            c.execute('INSERT INTO tasks(id,source,raw,changed) VALUES (?,?,?,?)',
                      (key, source, dump(data), now()))
        else:
            raw = json.loads(prev['raw'])
            if data == raw and not prev['missing']:
                continue
            fields = [k for k in data if data[k] != raw.get(k)]
            prior = {k: raw.get(k) for k in fields if k not in ('info','stamp')}
            if 'info' in fields:
                prior['stageCount'] = len(raw.get('info',{}).get('stages',[]))
            record(c, key, '원본 변경', {'fields':fields, 'before':prior})
            c.execute('UPDATE tasks SET raw=?,changed=?,seen=0,missing=0,rev=rev+1 WHERE id=?',
                      (dump(data), now(), key))
        changes += 1
    if full:
        for key in old.keys() - incoming.keys():
            if not old[key]['missing']:
                c.execute('UPDATE tasks SET missing=1,seen=0,rev=rev+1,changed=? WHERE id=?', (now(),key))
                record(c,key,'원본 목록에서 제외',{})
                changes += 1
    return changes


def import_company(data):
    if data.get('state') != 'ok':
        raise ValueError('업무총괄 로그인이 필요합니다. 에이메스에 업무총괄 로그인을 요청하세요.')
    with connection(True) as c:
        incoming = {}
        for item in data['rows']:
            key = 'S'+str(item['id'])
            if 'info' not in item:
                old = c.execute('SELECT raw FROM tasks WHERE id=?',(key,)).fetchone()
                item['info'] = json.loads(old[0])['info'] if old else {}
                if item['id'] in data['faults']:
                    item['stamp'] = ''
            item['stageCount'] = len(item['info'].get('stages',[]))
            item['state'] = '완료' if item['group']=='done' else '미배정'
            incoming[key] = item
        count = merge(c, '업무총괄', incoming)
        import report_ai
        report_ai.sync_inbox(c)
        unavailable=[]
        for key,label in (('orders','매출'),('yearly','연도별 추이'),('budget','지출')):
            if data.get(key):
                snapshot(c,key,data[key])
            else:
                unavailable.append(label)
        snapshot(c,'company',dict(counts=data['counts'],faults=data['faults'],
                 selected=len(incoming),changed=count,unavailable=unavailable))
        return count


def company_sync(space=None, *, scheduled_login=False, check=None):
    # CLI, scheduled and web readers must not launch overlapping Ego sessions.
    with closing(sqlite3.connect(STORE/'reader.lock.sqlite3',timeout=0)) as guard:
        try:
            guard.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError:
            raise ValueError('업무총괄 갱신이 이미 진행 중입니다.') from None
        if scheduled_login and space is None:
            return _authenticated_company_sync(check)
        return _company_sync(space)


def _authenticated_company_sync(check):
    """Use the same site-specific login as Office, in one fresh scheduled space."""
    import ego_report_session
    import ego_workspace

    def permitted():
        if check is not None:
            check()
        with connection() as c:
            row=c.execute("SELECT body FROM snapshots WHERE key='schedule'").fetchone()
        if not row or json.loads(row[0]).get('login')!='song':
            raise ValueError('업무총괄 예약 로그인이 꺼져 있습니다.')

    permitted()
    # A scheduled read has its own lifetime. Never re-use a completed chat request.
    run='team-desk-'+uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        folder=Path(tmp)
        with ego_report_session.Session(site.DB,run,folder) as session:
            if not session.blank_available:
                raise ValueError('업무총괄 작업 화면 확인 필요 · 중복 로그인 방지')
            page=session.new_page()
            space=int(session.space_id)
            if page.label!='p1':
                raise ValueError('업무총괄 첫 화면을 확인할 수 없습니다.')
            def checkpoint():
                session.checkpoint()
                permitted()
            state=site._login(page,checkpoint,folder)
            requested=(folder/'login.intent').exists()
            hidden=(folder/'notification-hidden').exists()
            checkpoint()

    def end_round(action):
        result=subprocess.run([ego_workspace.executable(),'nodejs','-e',
            f'const task=await useTaskSpace({space});await task.'+action],
            capture_output=True,timeout=25,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError('업무총괄 브라우저 상태 확인 필요 · 재시도하지 않았습니다.')

    if state in ('manual_login','manual_sms','challenge'):
        end_round('handOff()')
        if hidden:
            raise ValueError(f'업무총괄 문자 알림 내용이 가려졌습니다. Ego 공간 {space}에서 인증해 주세요. 휴대폰 에이메스 연결 앱의 3번 기기 승인 상태도 확인해 주세요.')
        reason='자동완성' if state=='manual_login' else '문자 인증'
        raise ValueError(f'업무총괄 {reason} 확인 필요 · Ego 공간 {space}에서 로그인을 완료해 주세요.')
    if state!='authenticated':
        raise ValueError(f'업무총괄 로그인 결과 미확인 · Ego 공간 {space} 확인 필요')
    permitted()
    changed=_company_sync(space)
    with connection(True) as c:
        snapshot(c,'companyLogin',dict(method='sms' if requested else 'session'))
    end_round('finish({keep:[]})')
    return changed


def _company_sync(space):
    import ego_workspace
    with connection() as c:
        known = {k[1:]:json.loads(v).get('stamp') for k,v in
                 c.execute("SELECT id,raw FROM tasks WHERE source='업무총괄'")}
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        folder=Path(tmp)
        out=folder/'data.json'
        cfg=folder/'job.json'
        cfg.write_text(dump(dict(known=known, space=space, name='팀 업무 갱신 '+uuid.uuid4().hex[:10],
                                 output=out.as_posix())), encoding='utf8')
        entry=folder/'read.mjs'
        entry.write_text('globalThis.deskJob='+dump(cfg.as_posix())+';await import('+
                         dump((ROOT/'team_desk_sync.mjs').as_uri())+');',encoding='utf8')
        result=subprocess.run([ego_workspace.executable(),'nodejs','-e',"await import('"+entry.as_uri()+"')"],
                              capture_output=True, timeout=200, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode or not out.is_file():
            raise ValueError('업무총괄 연결을 확인하세요. 직전 자료를 유지했습니다.')
        return import_company(json.loads(out.read_text('utf8')))


def scheduled():
    # One local claim per Seoul slot. Never replay a missed or uncertain run.
    moment=dt.datetime.now(TZ)
    if moment.weekday() >= 5 or moment.hour not in CHECK_HOURS or moment.minute>=10 or not DATABASE.is_file():
        return
    slot=moment.strftime('%Y-%m-%dT%H:00')
    with connection(True) as c:
        prev=c.execute("SELECT body FROM snapshots WHERE key='scheduled'").fetchone()
        if prev and json.loads(prev[0]).get('slot')==slot:
            return
        config=c.execute("SELECT body FROM snapshots WHERE key='schedule'").fetchone()
        login=bool(config and json.loads(config[0]).get('login')=='song')
        snapshot(c,'scheduled',dict(slot=slot,running=True))
    try:
        result=dict(changed=company_sync(scheduled_login=login))
    except Exception as exc:
        error=str(exc) if type(exc) is ValueError and str(exc).startswith(('업무총괄','원본 목록')) else '업무총괄 연결 실패 · 직전 자료 유지'
        result=dict(error=error)
    with connection(True) as c:
        if 'changed' in result:
            row=c.execute("SELECT body FROM snapshots WHERE key='company'").fetchone()
            info=json.loads(row[0]) if row else {}
            result.update(unavailable=info.get('unavailable',[]), faults=len(info.get('faults') or []))
        snapshot(c,'scheduled',dict(slot=slot,**result))
    if 'error' in result:
        raise SystemExit(1)


def design_read(day):
    try:
        with urllib.request.urlopen(WEB+'/api/report?date='+day,timeout=15) as resp:
            if not resp.url.startswith(WEB+'/'):
                return None
            data=json.load(resp)
        if not all(isinstance(data.get(k),list) for k in ('members','brandTasks','departmentRequests')):
            return None
        return {k:data.get(k) for k in ('kpis','members','memberTotals','brandTasks','departmentRequests','leadNote')}
    except (OSError,ValueError,TypeError):
        return None


def design_sync():
    today=dt.datetime.now(TZ).date()
    days=[(today-dt.timedelta(days=i)).isoformat() for i in range(8)]
    with ThreadPoolExecutor(3) as pool:
        reports=dict(zip(days,pool.map(design_read,days)))
    with connection(True) as c:
        for date, report in reports.items():
            if report:
                snapshot(c,'design:'+date,report)
        latest=reports[days[0]]
        if not latest:
            raise ValueError('오늘 웹디자인 보고서를 가져오지 못했습니다. 직전 자료를 유지했습니다.')
        rows={}
        for x in latest['departmentRequests']:
            if not x.get('uid') or not x.get('content'):
                continue
            key='D'+x['uid']
            rows[key]=dict(title=x['content'].splitlines()[0][:100],team='웹디자인',
                assignee_name='',requester=x['team'],ordered_at=x.get('startDate'),due_at=x.get('dueDate'),
                status=x['status'],state='완료' if x['status']=='완료' else '미배정',
                info={'detail':x['content']},basis='타부서 요청')
        changes=merge(c,'타부서 요청',rows)
        snapshot(c,'design',dict(day=days[0],unavailable=[d for d,v in reports.items() if not v]))
        return changes


def sync():
    if not LOCK.acquire(blocking=False):
        raise ValueError('이미 갱신 중입니다.')
    result={}
    try:
        for kind,fn in (('company',company_sync),('design',design_sync)):
            try:
                result[kind]=dict(changed=fn())
            except Exception as exc:
                result[kind]=dict(error=str(exc) if type(exc) is ValueError and str(exc).startswith(('업무총괄','오늘 웹','원본 목록')) else '연결 실패 · 직전 자료 유지')
        with connection(True) as c:
            snapshot(c,'sync',result)
        return result
    finally:
        LOCK.release()


def wire(row):
    raw=json.loads(row['raw'])
    local=json.loads(row['local'])
    fields=dict(title=raw['title'],team=raw['team'],state=raw['state'],owner='',due=raw.get('due_at') or '',
                start='',instruction='',priority=str(raw.get('grade') or ''))
    fields.update(local)
    return dict(id=row['id'],source=row['source'],rev=row['rev'],changed=row['changed'],
                seen=bool(row['seen']),missing=bool(row['missing']),raw=raw,**fields)


def detail(c,key):
    row=c.execute('SELECT * FROM tasks WHERE id=?',(key,)).fetchone()
    if not row:
        raise ValueError('업무를 다시 선택하세요.')
    item=wire(row)
    item['history']=[dict(at=a,kind=k,**json.loads(v)) for a,k,v in
                     c.execute('SELECT at,kind,payload FROM history WHERE task=? ORDER BY seq DESC',(key,))]
    return item


def sent_reports(c,tasks):
    """Keep individual submissions visible even when a new request reopens the task."""
    docs={t['id']:t for t in tasks if t['source']=='직접 등록' and t['priority']=='보고관리'}
    sent=[]
    for key,at,payload in c.execute("SELECT task,at,payload FROM history WHERE kind='결과 보고' ORDER BY seq DESC"):
        if key not in docs:continue
        h=json.loads(payload)
        if h.get('author')!='전달 최종본':continue
        text=h.get('text','')
        if '동일한 워드본' in text or '참고용 사본' in text:continue
        link=h.get('link','')
        if not re.match(r'^https?://',link,re.I):link=''
        name=h.get('fileName') or h.get('sentName')
        if not (link or name):continue
        day,clock,dated=at[:10],'',False
        # Earlier handoffs used dotted dates. Keep a registration date distinct
        # from a known send time for items imported later.
        m=re.search(r'(\d{4})[.-](\d{2})[.-](\d{2})\s+([0-2]\d:[0-5]\d|확인)',text)
        short=re.search(r'(\d{1,2})월\s*(\d{1,2})일.{0,35}전달',text)
        try:
            if m:
                day=dt.date(*map(int,m.groups()[:3])).isoformat()
                clock='' if m[4]=='확인' else m[4]
                dated=True
            elif short:
                day=dt.date(int(at[:4]),*map(int,short.groups())).isoformat()
                dated=True
        except ValueError:pass
        row=dict(id=key,day=day,clock=clock,dated=dated,link=link,name=name or '',fileId=h.get('fileId',''))
        if not row['fileId'] and name and any(x['id']==key and x['name']==name and
                x['day']==day and x['clock']==clock and x['fileId'] for x in sent):continue
        sent.append(row)
    return sorted(sent,key=lambda x:(x['day'],x['clock']),reverse=True)


def overview():
    with connection() as c:
        tasks=[]
        for row in c.execute('SELECT * FROM tasks ORDER BY changed DESC,id'):
            t=wire(row)
            info=t['raw'].pop('info',{})
            last=(info.get('stages') or [{}])[-1]
            t['preview']=(last.get('content') or info.get('detail') or '')[:180]
            t['lastKind']=last.get('kind')
            tasks.append(t)
        meta={k:dict(at=a,data=json.loads(v)) for k,a,v in c.execute(
            "SELECT * FROM snapshots WHERE key NOT LIKE 'design:%' OR key IN (SELECT key FROM snapshots WHERE key LIKE 'design:%' ORDER BY key DESC LIMIT 15)")}
        recent=[dict(id=k,at=a,kind=g,**json.loads(v)) for k,a,g,v in c.execute(
            "SELECT task,at,kind,payload FROM history WHERE kind IN ('결과 보고','보완 요청','검토 완료','업무 배정','메모') ORDER BY seq DESC LIMIT 100")]
        return dict(tasks=tasks,meta=meta,recent=recent,sentReports=sent_reports(c,tasks),
                    teams=TEAMS,states=STATES,today=now()[:10],syncing=LOCK.locked())

def clean(value, limit=160):
    if not isinstance(value,str) or len(value)>limit or '\x00' in value:
        raise ValueError('입력 형식이나 길이를 확인하세요.')
    return value.strip()


def edit(c,data):
    op=data.get('op')
    if op in ('reportImport','reportLink'):
        import report_ai
        if op=='reportImport':return report_ai.import_item(c,data)
        item=detail(c,data['id'])
        if item['rev']!=data['rev']:raise ValueError('최신 원문을 확인하세요.')
        report_ai.link_source(c,item,data['sourceId'])
        report_ai.sync_inbox(c)
        return dict(id=item['id'])
    if op=='people':
        team=data.get('team')
        if team not in TEAMS[:2]:
            raise ValueError('팀을 선택하세요.')
        members=list(dict.fromkeys(clean(x,32) for x in data['members'] if x.strip()))
        if len(members)>80:
            raise ValueError('팀별 최대 80명까지 입력할 수 있습니다.')
        snapshot(c,'people:'+team,members)
        return dict(team=team,members=members)
    if op=='create':
        key='L'+uuid.uuid4().hex[:12]
        title=clean(data['title'],240)
        if not title or data['team'] not in TEAMS:
            raise ValueError('업무명과 팀을 입력하세요.')
        raw=dict(title=title,team=data['team'],state='미배정',ordered_at=now()[:10],info={})
        c.execute("INSERT INTO tasks(id,source,raw,changed,seen) VALUES (?,'직접 등록',?,?,1)",(key,dump(raw),now()))
    else:
        key=clean(data['id'])
    item=detail(c,key)
    if op=='seen':
        c.execute('UPDATE tasks SET seen=1 WHERE id=? AND rev=?',(key,data['rev']))
        return dict(id=key)
    if op!='create' and item['rev']!=data.get('rev'):
        raise ValueError('다른 변경이 있습니다. 새로고침 후 다시 확인하세요.')
    local=json.loads(c.execute('SELECT local FROM tasks WHERE id=?',(key,)).fetchone()[0])
    if op in ('create','assign'):
        patch={}
        for field,limit in (('title',240),('team',12),('owner',140),('start',10),('due',10),('priority',6),('instruction',8000),('state',12)):
            if field not in data:
                continue
            v=clean(data[field],limit)
            if field in ('start','due') and v and dt.date.fromisoformat(v).isoformat()!=v:
                raise ValueError('날짜를 확인하세요.')
            if field=='title' and not v:
                raise ValueError('업무명이 비어 있습니다.')
            if v!=item[field]:
                patch[field]=v
        new={**item,**patch}
        if new['team'] not in TEAMS or new['state'] not in STATES:
            raise ValueError('팀과 상태를 확인하세요.')
        if new['start'] and new['due'] and new['due']<new['start']:
            raise ValueError('기한은 시작일 이후로 지정하세요.')
        if new['owner'] and new['state']=='미배정':
            patch['state']='진행 중'
        if not patch and op!='create':
            return dict(id=key,rev=item['rev'])
        if 'owner' in patch:
            patch['assignedAt']=now() if patch['owner'] else ''
        kind='업무 배정' if patch.get('owner') else ('업무 등록' if op=='create' else '업무 수정')
        record(c,key,kind,dict(fields=patch,before={k:item.get(k) for k in patch}))
        local.update(patch)
    elif op in ('report','revise','approve','note'):
        text=clean(data.get('text',''),16000)
        link=clean(data.get('link',''),2000)
        if link:
            parsed=urllib.parse.urlsplit(link)
            if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('결과 링크는 HTTP 또는 HTTPS만 가능합니다.')
        payload=dict(text=text,link=link,author=clean(data.get('author',''),80))
        if data.get('file'):
            if item.get('priority')=='보고관리' and (op!='report' or payload['author']!='전달 최종본'):
                raise ValueError('전달한 최종본만 등록하세요.')
            name=clean(data['file']['name'],240)
            if not name or Path(name).name!=name or re.search(r'[\r\n\\/:]',name):
                raise ValueError('파일명을 확인하세요.')
            blob=base64.b64decode(data['file']['data'],validate=True)
            if not 0<len(blob)<=25*1024**2:
                raise ValueError('첨부 한도는 25MB입니다.')
            fid=uuid.uuid4().hex
            c.execute('INSERT INTO files VALUES(?,?,?,?)',(fid,key,name,blob))
            payload.update(fileId=fid,fileName=name)
        if op!='approve' and not (text or link or payload.get('fileId')):
            raise ValueError('내용이나 결과물을 추가하세요.')
        if op!='note':
            local['state']={'report':'검토 중','revise':'진행 중','approve':'완료'}[op]
            payload['state']=local['state']
        record(c,key,{'report':'결과 보고','revise':'보완 요청','approve':'검토 완료','note':'메모'}[op],payload)
    else:
        raise ValueError('지원하지 않는 작업입니다.')
    if local.get('state')=='완료':
        local.setdefault('closedAt',now())
    elif 'state' in local:
        local.pop('closedAt',None)
    c.execute('UPDATE tasks SET local=?,rev=rev+1,changed=?,seen=1 WHERE id=?',(dump(local),now(),key))
    return dict(id=key,rev=item['rev']+1)


class OfficeUnavailable(Exception):
    """The Office connection failed before a command was issued."""


def office_chat(data):
    # Only user-submitted chat text, never source data or implicit broadcasts.
    message=clean(data['message'],6000)
    if not message:
        raise ValueError('메시지를 입력하세요.')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(OFFICE+'/api/work/jobs',timeout=8) as resp:
            token=json.load(resp)['action_token']
    except (OSError,ValueError,KeyError) as exc:
        raise OfficeUnavailable() from exc
    payload=dict(token=token,request_id=data['request_id'],message=message)
    req=urllib.request.Request(OFFICE+'/api/work/command',dump(payload).encode(),
                               {'Content-Type':'application/json','Origin':OFFICE})
    with opener.open(req,timeout=1800) as resp:
        result=json.load(resp).get('result') or {}
    return dict(answer=result.get('answer') or result.get('message') or '오피스 대화창에서 처리 상태를 확인하세요.')


def apply(data,web=False):
    rid=data.get('request_id','')
    if not re.fullmatch('[0-9a-f]{32}',rid):
        raise ValueError('요청 번호를 확인하세요.')
    chat=data['op']=='chat'
    if chat and not web:
        raise ValueError('채팅은 사용자가 직접 보낸 요청만 처리합니다.')
    with connection(True) as c:
        prev=c.execute('SELECT result FROM actions WHERE id=?',(rid,)).fetchone()
        if prev:
            return json.loads(prev[0])
        if chat:
            result=dict(answer='오피스에서 처리 상태를 확인하세요. 중복 요청은 전송하지 않았습니다.')
        else:
            result=edit(c,data)
        c.execute('INSERT INTO actions VALUES (?,?)',(rid,dump(result)))
    if chat:
        try:
            result=office_chat(data)
        except Exception:
            result=dict(answer='오피스 응답이 확인되지 않았습니다. 다시 보내기 전에 오피스 채팅을 확인하세요.')
        with connection(True) as c:
            c.execute('UPDATE actions SET result=? WHERE id=?',(dump(result),rid))
    return result


class DeskServer(ThreadingHTTPServer):
    # TCPServer's default HTTP address reuse allows two listeners on Windows.
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        import socket
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LaunchPage(BaseHTTPRequestHandler):
    """Start a fresh same-site navigation after the native data: window.

    A 302 would carry the original cross-site context through to the board.
    This endpoint never serves API responses, tokens or user-supplied URLs.
    """
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != '/' or not office_security.local_request(self, allow_home_navigation=True):
            return self.send_error(404)
        destination = f'http://127.0.0.1:{PORT}/'
        body = ('<!doctype html><html lang="ko"><meta charset="utf-8">'
                f'<meta http-equiv="refresh" content="0;url={destination}">'
                f'<title>팀 업무실 열기</title><a href="{destination}">팀 업무실 열기</a></html>').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,value,code=200,mime='application/json; charset=utf-8',filename=None):
        body=value if isinstance(value,bytes) else dump(value).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cross-Origin-Opener-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; form-action 'self'")
        if filename:
            self.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+urllib.parse.quote(filename,safe=''))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not office_security.local_request(self, allow_home_navigation=True):
            return self.send({},403)
        url=urllib.parse.urlsplit(self.path)
        files={'/':'team_desk.html','/desk.css':'team_desk.css','/desk.js':'team_desk.js'}
        if url.path in files:
            name=files[url.path]
            return self.send((ROOT/name).read_bytes(),mime={'.js':'text/javascript','.html':'text/html','.css':'text/css'}[Path(name).suffix]+'; charset=utf-8')
        if url.path=='/data':
            return self.send(dict(overview(),token=TOKEN))
        if url.path=='/core':
            import team_marketing
            args=urllib.parse.parse_qs(url.query)
            try:
                result=team_marketing.review(STORE,connection,args.get('id',[''])[0],args.get('ref',[''])[0])
                return self.send(result)
            except (OSError,KeyError,ValueError):
                return self.send(dict(error='핵심 업무 자료를 확인해 주세요.'),404)
        if url.path=='/report-ai':
            import report_ai
            try:return self.send(report_ai.status(urllib.parse.parse_qs(url.query)['id'][0]))
            except (KeyError,ValueError,IndexError):
                return self.send(dict(error='선택한 보고서를 확인하세요.'),400)
        if url.path=='/item':
            with connection() as c:
                try:
                    return self.send(detail(c,urllib.parse.parse_qs(url.query)['id'][0]))
                except (KeyError,ValueError):
                    return self.send({},404)
        if url.path.startswith('/file/'):
            with connection() as c:
                f=c.execute('SELECT name,data FROM files WHERE id=?',(url.path[6:],)).fetchone()
                if f:
                    return self.send(f[1],mime='application/octet-stream',filename=f[0])
        self.send({},404)

    def do_POST(self):
        if not office_security.local_request(self) or self.path!='/action':
            return self.send({},403)
        try:
            length=office_security.json_length(self.headers,36*1024**2)
            data=json.loads(self.rfile.read(length))
            if not office_security.action_authorized(data,TOKEN):
                return self.send({},403)
            if data.get('op')=='reportAI':
                import report_ai
                result=report_ai.start(data)
            else:
                result=sync() if data.get('op')=='sync' else apply(data,web=True)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
            msg=str(exc) if isinstance(exc,ValueError) and re.match('[가-힣]',str(exc)) else '입력 항목을 확인하세요.'
            return self.send(dict(error=msg),400)
        except Exception:
            return self.send(dict(error='처리 상태를 확인하지 못했습니다. 저장 내역을 확인하세요.'),500)
        self.send(result)


def start():
    if not DATABASE.exists():
        return
    import report_writer
    report_writer.start()
    owned = set()
    for port, handler in ((PORT, Handler), (OLD_PORT, LaunchPage)):
        try:
            srv = DeskServer(('127.0.0.1', port), handler)
        except OSError:
            continue
        threading.Thread(target=srv.serve_forever, name=f'team-desk-{port}', daemon=True).start()
        owned.add(port)
    # Older standalone desks keep running across an Office update. Only
    # advertise a landing page we own, and never change the saved bookmark.
    if OLD_PORT in owned and PORT not in owned:
        import quick_launcher
        quick_launcher.team_desk_entry = (f'http://127.0.0.1:{PORT}/',
                                          f'http://127.0.0.1:{OLD_PORT}/')


def main():
    p=argparse.ArgumentParser(description='마케팅·웹디자인 통합 업무실')
    p.add_argument('command',choices=['list','show','sync','apply','reports','stats','serve','scheduled'])
    p.add_argument('--id')
    p.add_argument('--query',default='')
    p.add_argument('--request-id')
    args=p.parse_args()
    if args.command=='scheduled':
        return scheduled()
    init()
    if args.command=='serve':
        import report_writer
        report_writer.start()
        DeskServer(('127.0.0.1',PORT),Handler).serve_forever()
        return
    if args.command in ('sync','apply'):
        import office_current_task
        office_current_task.require_current(args.request_id)
        if args.command=='sync':
            result=sync()
        else:
            import sys
            data=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
            data.setdefault('request_id',uuid.uuid4().hex)
            if data.get('op') in ('sync','chat'):
                raise ValueError('별도 실행 경로를 사용하세요.')
            result=apply(data)
    elif args.command=='show':
        with connection() as c:
            result=detail(c,args.id)
    else:
        board=overview()
        report_ids={t['id'] for t in board['tasks'] if t['source']=='직접 등록' and t['priority']=='보고관리'}
        board['tasks']=[t for t in board['tasks'] if t['id'] not in report_ids]
        board['recent']=[h for h in board['recent'] if h['id'] not in report_ids]
        if args.command=='list':
            result=[{k:t[k] for k in ('id','rev','team','title','owner','state','due','seen','missing')}
                    for t in board['tasks'] if args.query.casefold() in dump(t).casefold()]
        elif args.command=='reports':
            result=dict(recent=board['recent'],design={k:v['data']['members'] for k,v in board['meta'].items() if k.startswith('design:')})
        else:
            result={k:v for k,v in board['meta'].items() if k in ('orders','budget','design','company','sync','schedule','scheduled') or k.startswith('people:')}
    print(dump(result))


if __name__=='__main__':
    main()

"""Local, durable notification inbox. Receiving never calls a model or sends replies."""
import atexit
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import uuid

ROOT=Path(__file__).resolve().parent
_guard=threading.Lock()
_SCHEMA_LOCK=threading.Lock()
_ACTION_LOCK=threading.Lock()
_service=None

ALLOWED_SOURCE_ALIASES=(
    ('messages','message','androidmessages','문자','메시지','메세지','sms'),
    ('between','비트윈'),
    ('kakaotalk','kakao','카카오톡','카카오'),
    ('hanbiro','한비로'),
    ('nateon','nate on','네이트온'),
    ('danggeun','karrot','당근마켓','당근'),
    ('coupang','쿠팡'),
)

def recent_login_notifications(db, since, *, site):
    """Read only paired message notifications, without exposing them via the UI API."""
    if site not in ('song', 'bizhost'):
        raise ValueError('Unknown login site')
    skew = 1 if site == 'song' else 15
    with contextlib.closing(sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro', uri=True, timeout=3)) as conn:
        rows = conn.execute("""
            SELECT id, title, body, received, coalesce(ingested,received)
            FROM office_notifications
            WHERE origin='android_direct' AND superseded_by IS NULL
              AND source COLLATE NOCASE IN ('메시지','메세지','문자','SMS','Messages','Google Messages')
              AND received>=? AND coalesce(ingested,received)>=?
            ORDER BY received DESC, coalesce(ingested,received) DESC LIMIT 100
        """, (since-skew, since)).fetchall()
    # A company sender is shared by both services. Never reuse a SONG message for BizHost.
    for row in rows:
        text = (row[1] or '') + ' ' + (row[2] or '')
        if site == 'bizhost' and ('[song]' in text.casefold() or '민감한 알림 콘텐츠 숨김' in text):
            continue
        yield row


def source_allowed(source):
    if not isinstance(source,str):return False
    normalized=unicodedata.normalize('NFKC',source).casefold()
    normalized=re.sub(r'[\W_]+','',normalized)
    return any(re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',alias).casefold()) in normalized
               for group in ALLOWED_SOURCE_ALIASES for alias in group)

@contextlib.contextmanager
def _db(path):
    connection=sqlite3.connect(str(path),timeout=10)
    connection.row_factory=sqlite3.Row
    try:
        with connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS office_notifications (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
                body TEXT NOT NULL, received REAL NOT NULL, confirmed REAL,
                fingerprint TEXT NOT NULL, origin TEXT NOT NULL)''')
            with _SCHEMA_LOCK:
                columns={row[1] for row in connection.execute('PRAGMA table_info(office_notifications)')}
                if 'phone_sync' not in columns:
                    connection.execute("ALTER TABLE office_notifications ADD COLUMN phone_sync TEXT NOT NULL DEFAULT 'local_only'")
                if 'event_key' not in columns:
                    connection.execute('ALTER TABLE office_notifications ADD COLUMN event_key TEXT')
                for name,declaration in {'source_state':"TEXT NOT NULL DEFAULT 'unknown'",'source_missing':'REAL','can_reply':'INTEGER NOT NULL DEFAULT 0','superseded_by':'TEXT','ingested':'REAL'}.items():
                    if name not in columns:connection.execute('ALTER TABLE office_notifications ADD COLUMN '+name+' '+declaration)
            connection.execute('''CREATE TABLE IF NOT EXISTS office_notification_actions (
                request_id TEXT PRIMARY KEY, signature TEXT NOT NULL, response TEXT, created REAL NOT NULL)''')
            connection.execute('CREATE INDEX IF NOT EXISTS office_notification_time ON office_notifications(received DESC)')
            connection.execute('CREATE TABLE IF NOT EXISTS office_notification_receipts (event_key TEXT PRIMARY KEY, recorded REAL NOT NULL)')
            yield connection
    finally:connection.close()

def _text(value,limit):
    if not isinstance(value,str):raise ValueError('알림 내용을 확인할 수 없습니다.')
    return ''.join(c for c in value if ord(c)>=32 or c in '\n\t').strip()[:limit]


def _collapse_between(connection):
    """A bodyless desktop signal is a fallback, not a second message card."""
    rows=connection.execute("SELECT id,received,title,body FROM office_notifications WHERE origin='native_between_banner' AND superseded_by IS NULL").fetchall()
    for row in rows:
        generic=row['body'].startswith('PC 비트윈 알림을 감지했어요.')
        rich=connection.execute("SELECT id FROM office_notifications WHERE origin='phone_link_panel' AND lower(source) IN ('between','비트윈') AND ABS(received-?)<=30 AND (? OR (title=? AND body=?)) ORDER BY ABS(received-?) LIMIT 1",(row['received'],generic,row['title'],row['body'],row['received'])).fetchone()
        if rich:connection.execute("UPDATE office_notifications SET superseded_by=?,confirmed=COALESCE(confirmed,?),phone_sync='superseded' WHERE id=?",(rich['id'],time.time(),row['id']))


def reconcile_source(db,event):
    """Only a connected, complete repeated inventory proves source removal."""
    entries=event.get('entries',[])
    if not isinstance(entries,list) or len(entries)>160:return
    keys={row['key'] for row in entries if isinstance(row,dict) and isinstance(row.get('key'),str) and row['key'].startswith('phone-link:') and len(row['key'])<=200}
    fingerprints={}
    for entry in entries:
        if isinstance(entry,dict) and entry.get('key') in keys and isinstance(entry.get('fingerprint'),str):fingerprints.setdefault(entry['fingerprint'],[]).append(entry['key'])
    now=time.time()
    complete=event.get('connected') is True and event.get('complete') is True
    with _db(db) as c:
        rows=c.execute("SELECT id,event_key,fingerprint,source_missing,source_state FROM office_notifications WHERE origin='phone_link_panel'").fetchall()
        for row in rows:
            legacy=fingerprints.get(row['fingerprint'],[]) if not row['event_key'] else []
            key=row['event_key'] if row['event_key'] in keys else legacy[0] if len(legacy)==1 else None
            if key:
                c.execute("UPDATE office_notifications SET source_state='present',source_missing=NULL,can_reply=0,event_key=COALESCE(event_key,?),phone_sync=CASE WHEN phone_sync='source_removed' THEN 'local_only' ELSE phone_sync END WHERE id=?",(key,row['id']))
            elif legacy:
                c.execute("UPDATE office_notifications SET source_state='present',source_missing=NULL,can_reply=0 WHERE id=?",(row['id'],))
            elif not complete:
                c.execute('UPDATE office_notifications SET source_missing=NULL WHERE id=?',(row['id'],))
            elif row['source_state']!='removed':
                if row['source_missing'] is None:c.execute('UPDATE office_notifications SET source_missing=? WHERE id=?',(now,row['id']))
                elif now-row['source_missing']>=4:
                    c.execute("UPDATE office_notifications SET source_state='removed',can_reply=0,confirmed=COALESCE(confirmed,?),phone_sync='source_removed' WHERE id=?",(now,row['id']))

def ingest(db,event):
    """Only the trusted local capture worker calls this; no public ingest endpoint."""
    source=_text(event.get('source',''),160)
    title=_text(event.get('title',''),400)
    body=_text(event.get('body',''),12000)
    if not source or not (title or body) or not source_allowed(source):return
    digest=hashlib.sha256(json.dumps([source,title,body],ensure_ascii=False).encode()).hexdigest()
    now=time.time()
    event_key=event.get('event_key')
    if event_key is not None and (not isinstance(event_key,str) or not 1<=len(event_key)<=200):return
    origin=event.get('origin') if event.get('origin') in {'phone_link_panel','native_between_banner','codex_task'} else 'windows_banner'
    with _db(db) as c:
        c.execute('BEGIN IMMEDIATE')
        if event_key:
            inserted=c.execute('INSERT OR IGNORE INTO office_notification_receipts VALUES (?,?)',(event_key,now))
            if not inserted.rowcount:return
        if not event_key and c.execute('SELECT 1 FROM office_notifications WHERE fingerprint=? AND received>?',(digest,now-90)).fetchone():return
        c.execute('INSERT INTO office_notifications (id,source,title,body,received,confirmed,fingerprint,origin,event_key) VALUES (?,?,?,?,?,NULL,?,?,?)',
                  (uuid.uuid4().hex,source,title,body,now,digest,origin,event_key))
        if origin in {'phone_link_panel','native_between_banner'}:_collapse_between(c)

def _phone_action(payload,timeout=25):
    try:
        result=subprocess.run([sys.executable,str(ROOT/'notification_reply.py')],
            input=json.dumps(payload,ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',
            timeout=timeout,env=dict(os.environ,PYTHONIOENCODING='utf-8'),
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        data=json.loads(result.stdout[:1024*1024])
    except (OSError,ValueError,subprocess.TimeoutExpired):
        raise ValueError('원본 알림 동작 결과를 확인하지 못했어요. 휴대폰 연결 상태를 확인해 주세요.') from None
    if not isinstance(data,dict) or result.returncode or data.get('error'):
        raise ValueError(data.get('error','원본 알림 동작을 완료하지 못했어요.') if isinstance(data,dict) else '원본 알림 응답을 확인하지 못했어요.')
    return data


def confirm(db,identifier=None,through=None,*,mark_local=True):
    service=start(db)
    with _ACTION_LOCK:
        with _db(db) as c:
            if identifier is not None:
                if not isinstance(identifier,str) or len(identifier)!=32:raise ValueError('알림을 다시 선택해 주세요.')
                rows=c.execute('SELECT * FROM office_notifications WHERE id=?',(identifier,)).fetchall()
            elif type(through) in (int,float) and 0<through<=time.time()+5:
                rows=c.execute("SELECT * FROM office_notifications WHERE superseded_by IS NULL AND COALESCE(ingested,received)<=? AND (confirmed IS NULL OR (origin='android_direct' AND source_state='present')) ORDER BY COALESCE(ingested,received) DESC,received DESC",(through,)).fetchall()
            else:raise ValueError('확인할 알림 범위를 다시 불러와 주세요.')
            if identifier and not rows:raise ValueError('알림을 찾지 못했어요.')
            items=[dict(row) for row in rows if source_allowed(row['source'])]
            if identifier and not items:raise ValueError('허용 목록에 없는 알림이에요.')
            local_summary=None
            if identifier is None and mark_local:
                import notification_conversations
                local_summary=notification_conversations.read_all(c,through)
            for item in items:
                if mark_local:
                    c.execute("UPDATE office_notifications SET confirmed=COALESCE(confirmed,?),phone_sync='pending' WHERE id=?",(time.time(),item['id']))
                else:
                    c.execute("UPDATE office_notifications SET phone_sync='pending' WHERE id=?",(item['id'],))
        results=[]
        if items:
            direct=[item for item in items if item['origin']=='android_direct']
            results=service.acknowledge(direct)+[{'id':item['id'],'state':'local_only'} for item in items if item['origin']!='android_direct']
            by_id={item['id']:item for item in results}
            with _db(db) as c:
                for item in items:
                    state=by_id.get(item['id'],{}).get('state','unavailable')
                    if state not in {'dismissed','not_present','unsupported','pending','local_only'}:state='unavailable'
                    if state=='pending':continue  # A fast phone acknowledgment may already have completed.
                    c.execute('UPDATE office_notifications SET phone_sync=? WHERE id=?',(state,item['id']))
        data=snapshot(db)
        if local_summary is not None:data['confirmed_all']=local_summary
        counts={key:sum(row.get('state')==key for row in results) for key in ('dismissed','not_present','unsupported','unavailable','pending','local_only')}
        data['sync_summary']=counts
        data['confirmation_message']=('오피스에서 확인했어요. 휴대폰이 실제 정리 결과를 보내면 동기화 상태가 바뀌어요.' if counts['pending'] else
            '오피스에서 확인했어요. 일부 휴대폰 알림 정리는 아직 연결되지 않았어요. 해당 카드에서 다시 확인할 수 있어요.' if counts['unavailable'] else
            '오피스와 휴대폰의 해당 알림을 정리했어요. 메신저 대화의 읽음 상태와는 별개예요.' if counts['dismissed'] else
            '확인했어요. 해당 원본 알림은 이미 없거나 현재 휴대폰 동기화 대상이 아니에요.')
        if not mark_local:data['confirmation_message']='휴대폰 알림 삭제를 요청했어요. 원본이 실제로 사라진 뒤 오피스 상태에도 반영해요. 메신저 읽음 처리는 아니에요.'
        return data


def get(db,identifier):
    if not isinstance(identifier,str) or len(identifier)!=32:raise ValueError('알림을 다시 선택해 주세요.')
    with _db(db) as c:
        row=c.execute('SELECT id,source,title,body,received,ingested,confirmed,origin,phone_sync,event_key,source_state FROM office_notifications WHERE id=?',(identifier,)).fetchone()
    if row is None:raise ValueError('알림을 찾지 못했어요. 목록을 새로 불러와 주세요.')
    if not source_allowed(row['source']):raise ValueError('허용 목록에 없는 알림이에요.')
    return dict(row)


def snapshot(db):
    through=time.time()
    with _db(db) as c:
        rows=c.execute('SELECT id,source,title,body,received,ingested,confirmed,origin,phone_sync,source_state FROM office_notifications WHERE superseded_by IS NULL AND COALESCE(ingested,received)<=? ORDER BY COALESCE(ingested,received) DESC,received DESC,rowid DESC LIMIT 4000',(through,)).fetchall()
        unread_rows=c.execute('SELECT source FROM office_notifications WHERE confirmed IS NULL AND superseded_by IS NULL').fetchall()
        import notification_conversations
        conversations=notification_conversations.summaries(c)
        support=notification_conversations.support(c)
    rows=[dict(row) for row in rows if source_allowed(row['source'])][:80]
    for row in rows:
        row['needs_confirmation']=row['confirmed'] is None
        row['needs_sync']=bool(row['confirmed'] is not None and row['origin']=='android_direct' and row['source_state']=='present')
    unread_messages=sum(source_allowed(row['source']) and not notification_conversations.messenger(row['source']) for row in unread_rows)+sum(row['unread'] for row in conversations)
    unread=sum(row['needs_confirmation'] and not notification_conversations.messenger(row['source']) for row in rows)+sum(row['needs_confirmation'] for row in conversations)
    service=_service
    status=service.status() if service else {'state':'stopped','message':'알림 수신기를 준비하고 있어요.'}
    import work_message_alerts
    return {'items':[dict(row) for row in rows],'conversations':conversations,'reply_support':support,'message_preview_version':1,
            'work_alerts':work_message_alerts.status(db),
            'unread':unread,'unread_messages':unread_messages,'unread_basis':'office_unconfirmed_cards','through':through,'receiver':status,
            'scope':'숫자는 오피스에서 아직 확인하지 않은 대화·알림 수예요. 확인 완료는 오피스에 즉시 기록하고 휴대폰 알림 정리·지원되는 PC 읽음 동기화도 요청해요. 기기의 실제 동기화 대기·실패는 별도 표시해요.'}


def wait_for(db,after,source='',seconds=20):
    """Wait on stored receipts only; never request SMS, focus a window or mark read."""
    if type(after) not in (int,float) or not time.time()-900<=after<=time.time()+5:
        raise ValueError('notifications_list의 최신 through 시각을 기준으로 대기하세요.')
    if type(seconds) is not int or not 1<=seconds<=25:
        raise ValueError('대기 시간은 1~25초로 지정하세요.')
    if not isinstance(source,str) or len(source)>160:
        raise ValueError('알림 출처를 확인하세요.')
    deadline=time.monotonic()+seconds
    while True:
        through=time.time()
        with _db(db) as c:
            rows=c.execute('SELECT id,source,title,received,ingested,confirmed,phone_sync,source_state FROM office_notifications WHERE superseded_by IS NULL AND COALESCE(ingested,received)>? AND COALESCE(ingested,received)<=? AND instr(lower(source),lower(?))>0 ORDER BY COALESCE(ingested,received) DESC,received DESC,rowid DESC LIMIT 80',(after,through,source)).fetchall()
        rows=[row for row in rows if source_allowed(row['source'])]
        if rows or time.monotonic()>=deadline:break
        time.sleep(min(1,max(0,deadline-time.monotonic())))
    service=_service
    return {'items':[dict(row) for row in rows],'after':after,'through':through,'matched':bool(rows),
            'timed_out':not bool(rows),'receiver':service.status() if service else {'state':'stopped'},
            'note':'새로 저장된 알림입니다. notification_read로 내용을 읽고 received(휴대폰 표시 시각)와 ingested(오피스 저장 시각)를 구분해 요청 맥락에 해당하는지 확인하세요.' if rows else '대기 시간 안에 조건에 맞는 새 알림이 저장되지 않았습니다. 작업을 완료한 것이 아닙니다. 같은 after로 대기를 이어갈 수 있습니다.'}

class Receiver:
    def __init__(self,db):
        self.db=db;self.stop=threading.Event();self.lock=threading.Lock();self.process=None
        self.state='starting';self.message='PC 알림 수신기를 준비하고 있어요.';self.last_heartbeat=0
        self.phone_startup={'state':'preparing','message':'휴대폰과 연결 자동 준비 중'}
        self.source_info={'connected':False,'complete':False,'sources':{}}
        self.inventory_at=0;self.last_recovery=time.monotonic();self.recovering=False
        self.thread=threading.Thread(target=self._run,name='office-notification-receiver',daemon=True)
        self.thread.start()
        threading.Thread(target=self._watchdog,name='office-notification-watchdog',daemon=True).start()
        threading.Thread(target=self._maintain_link,name='office-phone-link-keepalive',daemon=True).start()

    def status(self):
        with self.lock:
            state=self.state;message=self.message
            if state=='watching' and time.monotonic()-self.last_heartbeat>30:
                state='unavailable';message='알림 수신 상태를 확인하고 있어요.'
            if self.recovering:message='휴대폰 알림 연결을 다시 확인하고 있어요.'
            elif self.inventory_at and not self.source_info['connected']:message='휴대폰 연결이 끊겼어요. 저장된 알림을 표시하며 자동 복구를 기다리고 있어요.'
            elif self.source_info['connected'] and not self.source_info['complete']:message='휴대폰 연결됨 · 목록 일부만 확인 중, 역방향 확인 동기화 대기'
            return {'state':state,'message':message,'mode':'phone_link_panel_and_banners','uses_ai':False,
                    'phone_startup':dict(self.phone_startup),'phone_connection':dict(self.source_info),
                    'automatic_recovery':True}

    def recover(self):
        if not _ACTION_LOCK.acquire(False):raise ValueError('다른 알림 처리가 끝난 뒤 다시 연결해 주세요.')
        try:
            with self.lock:self.recovering=True;self.last_recovery=time.monotonic()
            import phone_link_runtime
            startup=phone_link_runtime.ensure_ready(timeout=15)
            try:result=_phone_action({'operation':'reconnect'},timeout=8)
            except ValueError:result={'requested':False}
            with self.lock:self.phone_startup=startup
            return {'requested':bool(result.get('requested')),'message':'기존 휴대폰 연결을 새로고침했어요. 실제 연결 상태는 수신기가 다시 확인해요.' if result.get('requested') else '연결 준비를 요청했어요. 휴대폰이나 PC에 권한 확인이 뜨면 직접 확인해 주세요.'}
        finally:
            with self.lock:self.recovering=False
            _ACTION_LOCK.release()

    def _maintain_link(self):
        while not self.stop.wait(15):
            with self.lock:
                connected=self.source_info['connected'];elapsed=time.monotonic()-self.last_recovery
            if elapsed<(180 if connected else 60):continue
            try:self.recover()
            except (ValueError,OSError):pass

    def close(self):
        self.stop.set()
        with self.lock:process=self.process
        if process and process.poll() is None:process.terminate()

    def _watchdog(self):
        while not self.stop.wait(5):
            with self.lock:
                process=self.process;stale=time.monotonic()-self.last_heartbeat>45
            # A hung third-party accessibility provider must not stop receiving
            # forever. Only terminate this application's own capture child.
            if process and process.poll() is None and stale:
                try:process.terminate()
                except OSError:pass

    def _run(self):
        if os.name!='nt':
            with self.lock:self.state='unavailable';self.message='Windows에서 알림 수신을 사용할 수 있어요.'
            return
        # This runs once per AI OFFICE start, not on capture-worker retries.
        try:
            import phone_link_runtime
            startup=phone_link_runtime.ensure_ready()
        except Exception:
            startup={'state':'launch_failed','message':'휴대폰과 연결 자동 준비를 완료하지 못했어요.'}
        with self.lock:self.phone_startup=startup
        while not self.stop.is_set():
            process=None
            try:
                environment=dict(os.environ,PYTHONIOENCODING='utf-8')
                process=subprocess.Popen([sys.executable,'-u',str(ROOT/'notification_capture.py'),'--parent',str(os.getpid())],
                    cwd=str(ROOT),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    env=environment,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                with self.lock:self.process=process;self.last_heartbeat=time.monotonic()
                with _db(self.db) as c:c.execute('UPDATE office_notifications SET source_missing=NULL')
                for raw in iter(lambda:process.stdout.readline(64001),b''):
                    if self.stop.is_set():break
                    if len(raw)>64000:raise ValueError('oversized worker event')
                    event=json.loads(raw)
                    if event.get('kind')=='notification':ingest(self.db,event)
                    elif event.get('kind')=='phone_inventory':
                        reconcile_source(self.db,event)
                        with self.lock:
                            self.inventory_at=time.monotonic()
                            self.source_info={'connected':event.get('connected') is True,'complete':event.get('complete') is True,'sources':event.get('sources',{})}
                    elif event.get('kind')=='ready':
                        with self.lock:
                            self.state='watching';self.message='휴대폰 알림 연결 확인 중';self.last_heartbeat=time.monotonic()
                    elif event.get('kind')=='heartbeat':
                        with self.lock:
                            self.last_heartbeat=time.monotonic()
                            self.message={'reading':'휴대폰 알림 목록 연결됨','partial':'휴대폰 알림 목록 일부 확인 중','disconnected':'휴대폰 연결이 끊겼어요','not_found':'휴대폰과 연결 앱을 다시 준비하고 있어요','pane_unavailable':'휴대폰과 연결의 알림 영역을 확인해 주세요'}.get(event.get('phone_state'),'휴대폰 알림 연결 확인 중')
                    elif event.get('kind')=='unavailable':raise RuntimeError('capture unavailable')
            except (OSError,ValueError,RuntimeError,sqlite3.Error):pass
            finally:
                if process:
                    if process.poll() is None:process.terminate()
                    try:process.wait(timeout=3)
                    except subprocess.TimeoutExpired:process.kill()
                    if process.stdout:process.stdout.close()
                with self.lock:
                    self.process=None;self.state='unavailable';self.message='알림 수신기를 다시 연결하고 있어요.'
            self.stop.wait(15)

def start(db):
    global _service
    with _guard:
        if _service is None:
            with _db(db) as c:_collapse_between(c)
            import direct_phone
            _service=direct_phone.start(db)
            atexit.register(_service.close)
    return _service

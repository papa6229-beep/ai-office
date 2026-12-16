"""Named NateOn attachment -> confirmed Hanbiro delivery -> delivered folder.

One durable code operation; no per-file scripts, model calls or Windows input.
"""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shlex
import time
import uuid

import messenger_runtime as runtime
import messenger_send as sender

CONFIG = sender.PRIVATE / 'nateon-receive.json'
NATE = 'Uxpp.UC:id/'
TZ = dt.timezone(dt.timedelta(hours=9))


def config():
    if not CONFIG.is_file():
        raise ValueError('네이트온 수신 단체방과 정리 위치를 먼저 등록해 주세요.')
    value = json.loads(CONFIG.read_text(encoding='utf-8'))
    if not all(isinstance(value.get(k), str) and value[k].strip()
               for k in ('room', 'incoming', 'delivered_root')):
        raise ValueError('등록한 네이트온 수신 위치가 올바르지 않아요.')
    return value


def intake_match(text):
    return isinstance(text,str) and re.fullmatch(r'네이트(?:온)?\s*(?:상품팀\s*)?(?:단톡방|단체방)에\s*(?:새로\s*)?작업\s*예정\s*파일들?(?:이|가)?\s*(?:도착했어|왔어)[.!]?\s*(?:다운받아서|다운로드해서|내려받아서)\s*예정(?:파일)?\s*폴더에\s*정리(?:해놔|해줘|해둬)[.!]?',text.strip()) is not None


def intake_continuation(text):
    return isinstance(text,str) and re.fullmatch(r'추가로\s*더\s*(?:왔을거야|왔어|도착했어)[.!]?',text.strip()) is not None


@runtime.operation
def intake(db,rid):
    """Reuse the official receiver, writing directly into planned brand folders."""
    import messenger_work_scope as scope,messenger_batch as batch
    import hanbiro_guest_send as hanbiro,nateon_file_send as nateon
    import brand_status,received_files,file_operations as ops,office_fastlane,task_control
    from messenger_file_routines import _authorize_send
    current=scope.current(rid)
    continuation=intake_continuation(current['goal']) and intake_match(current['boundary']['user_message'])
    if not intake_match(current['goal']) and not continuation:raise ValueError('현재 작업예정 자료 수신·정리 지시를 확인하세요.')
    ident=current['operation_id'];path=sender.PRIVATE/'nateon-intakes'/(ident+'.json')
    def authorize():scope.require(rid,ident,current['signature']);_authorize_send(db,rid)
    authorize();cfg=config()
    with batch._locked(batch._item_id(ident,'intake','lock')),office_fastlane.native_control(db,rid):
        plan=json.loads(path.read_text('utf-8')) if path.exists() else dict(request_id=rid,operation_id=ident,state='selecting',room=cfg['room'],items=[])
        def save():plan['timings']=runtime.metrics();sender._save(path,plan)
        if plan['state']=='completed':return plan
        if plan['room']!=cfg['room']:raise ValueError('등록 단체방이 바뀌었어요.')
        try:
            with hanbiro.connected() as guest:
                tree=nateon._open_chat(guest,plan['room'])
                if not plan['items']:
                    today=dt.datetime.now(TZ);label=f'{today.month}월{today.day}일'
                    previous={}
                    if continuation:
                        for record in path.parent.glob('*.json'):
                            old=json.loads(record.read_text('utf-8'))
                            if old.get('request_id')!=rid or old.get('state')!='completed' or old.get('day')!=today.date().isoformat():continue
                            for item in old['items']:
                                received=item['received'];saved=Path(received['path'])
                                if not saved.is_file() or sender._file_digest(saved)!=received['sha256']:raise ValueError('이미 정리한 자료가 바뀌었어요.')
                                previous[item['name']]=received
                    dates=[n for n in tree.iter('node') if n.get('package')==nateon.NATE and re.sub(r'\s+','',n.get('text','')).startswith(label)]
                    if len(dates)==1:
                        bounds=re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]',dates[0].get('bounds',''))
                        if not bounds:raise ValueError('오늘 메시지 경계를 확인하지 못했어요.')
                        lower=int(bounds[4])
                    elif continuation and previous:
                        anchors=[n for n in tree.iter('node') if n.get('resource-id')==NATE+'receive_file_name' and n.get('text') in previous]
                        positions=[re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]',n.get('bounds','')) for n in anchors]
                        if not positions or any(p is None for p in positions):raise ValueError('앞서 정리한 자료 이후의 새 첨부 경계를 확인하지 못했어요.')
                        lower=max(int(p[4]) for p in positions)
                    else:raise ValueError('최근 화면에서 오늘 날짜 경계를 확인하지 못했어요. 과거 자료를 대신 받지 않습니다.')
                    names=[]
                    for node in tree.iter('node'):
                        if node.get('resource-id')!=NATE+'receive_file_name':continue
                        box=re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]',node.get('bounds',''))
                        if box and int(box[2])>=lower and node.get('text') not in previous:names.append(node.get('text',''))
                    if not names or len(names)>60 or len(set(names))!=len(names):raise ValueError('오늘 새 수신 파일 묶음을 하나로 확인하지 못했어요.')
                    groups={}
                    for name in names:
                        ops._name(name)
                        if Path(name).suffix.casefold() in {'.xlsx','.xls','.csv'}:groups[name]=received_files._group(Path(name))
                    if not groups:raise ValueError('작업용 엑셀이 없는 자료는 임의로 예정 차수에 배치하지 않습니다.')
                    normal=lambda v:re.sub(r'[^a-z0-9가-힣]','',v.casefold())
                    root,_=brand_status._config();planned=ops._guard(root/'작업용파일_전달예정');items=[]
                    for name in names:
                        if name in groups:group=groups[name]
                        else:
                            if Path(name).suffix.casefold() not in {'.zip','.7z','.rar','.jpg','.jpeg','.png','.gif','.webp'}:raise ValueError('지원 작업자료 종류가 아니에요: '+name)
                            matches=set(g for g in groups.values() if normal(g[1][11:]) in normal(name))
                            if len(matches)!=1:raise ValueError('이미지와 예정 엑셀의 브랜드가 하나로 연결되지 않아요: '+name)
                            group=next(iter(matches))
                        items.append(dict(name=name,destination=str(planned/group[0]/group[1])))
                    plan.update(items=items,day=today.date().isoformat(),state='receiving');save()
                for index,item in enumerate(plan['items']):
                    authorize();target=Path(item['destination']);ops._guard(ops._nearest(target))
                    if not target.is_dir():
                        result=office_fastlane.run_files(db,[dict(op='mkdir',parent=ops.observe(target.parent),name=ops._name(target.name))],'작업예정 브랜드 폴더',batch._item_id(ident,'intake-folder',str(index)),root_request_id=rid)
                        if result['state']!='completed':raise ValueError('예정폴더 생성이 완료되지 않았어요.')
                    ops._guard(target)
                    if item.get('received'):
                        if sender._file_digest(Path(item['received']['path']))!=item['received']['sha256']:raise ValueError('저장한 예정파일 내용이 바뀌었어요.')
                        continue
                    if item['name'] not in _card_names(tree):_,tree=_select(guest,plan['room'],item['name'])
                    item['preserve_existing']=ident;save()
                    def preserve(destination,observed):
                        authorize()
                        if destination!=target/item['name'] or ops.live(observed)!=destination:
                            raise ValueError('기존 예정파일 위치가 달라졌어요.')
                        if not item.get('host_backup_actions'):
                            root,_=brand_status._config();archive=root/'이전 수신자료'/plan['day']/target.name
                            actions=[];made={}
                            def parent(folder):
                                if folder in made:return dict(parent_action=made[folder])
                                if folder.is_dir():return dict(parent=ops.observe(folder))
                                base=parent(folder.parent);key='archive-'+str(len(made))
                                actions.append(dict(op='mkdir',id=key,name=ops._name(folder.name),**base));made[folder]=key
                                return dict(parent_action=key)
                            base=parent(archive)
                            actions.append(dict(op='move',source=observed,**base))
                            item['host_backup_actions']=actions;save()
                        result=office_fastlane.run_files(db,item['host_backup_actions'],'기존 예정파일 내용 보존',batch._item_id(ident,'intake-previous',str(index)),root_request_id=rid)
                        item['host_backup_job']=result;save()
                        if result['state']!='completed':raise ValueError('기존 예정파일 보관을 확인하지 못했어요.')
                        job=ops.load(db,result['job_id'])
                        item['host_backup_path']=next(a['destination'] for a in job['actions'] if a['op']=='move');save()
                    result=_receive(guest,item,target,save,authorize,tree,preserve=preserve)
                    if not result:plan['state']='receive_pending';save();return plan
                    item['received']=result;save()
                    if index+1<len(plan['items']):tree=guest.tree()
                plan['state']='completed';plan.pop('error',None);save();return plan
        except task_control.Stopped:plan['state']='stopped';save();raise
        except Exception as error:
            plan.update(state='needs_reconciliation',error=str(error)[:400] if isinstance(error,ValueError) else type(error).__name__);save();return plan


def match(text):
    text = text.strip().rstrip('.!').strip()
    pattern = (r'네이트온\s*(?:상품팀\s*)?단체방(?:에서|에\s*올라온|에\s*온)\s*'
               r'[“\"]?(?P<query>[^\r\n“”\"!?]{1,140}?)[”\"]?\s*파일(?:을|를)?\s*'
               r'(?:(?:다운로드|내려|다운)?받아(?:서)?\s*)?'
               r'(?:한비로(?:톡)?(?:로|으로)?\s*)?(?P<recipient>[가-힣]{2,10})'
               r'(?:님)?(?:에게|한테)\s*(?:전달해|보내)\s*(?:줘|주세요)?'
               r'(?:\s*(?:그리고\s*)?(?:파일\s*)?정리해\s*(?:줘|주세요)?)?')
    m = re.fullmatch(pattern, text)
    return dict(query=m['query'].strip(), recipient=m['recipient']) if m else None


def authorized(text, args):
    """Structured use may be one step of a compound current user request.

    The auto-router still requires a full-sentence match, so it cannot silently
    discard an admin-update clause. No historical/negative/example text sends.
    """
    if set(args) != {'query', 'recipient'} or not all(isinstance(v, str) and v.strip() for v in args.values()):
        return False
    if match(text) == args:
        return True
    if any(word in text for word in ('예전', '과거', '인용', '예시', '테스트', '검토', '보내지', '전달하지', '전송하지', '하지마', '하지 마', '취소', '중지', '말고')):
        return False
    if not re.search(r'네이트온\s*(?:상품팀\s*)?단체방', text):
        return False
    normalized = re.sub(r'[\s_·-]+', '', text).casefold()
    terms = [re.sub(r'[\s_·-]+', '', word).casefold() for word in args['query'].split()]
    if not terms or not all(word in normalized for word in terms):
        return False
    return bool(re.search(re.escape(args['recipient']) + r'(?:\s*님)?(?:에게|한테)\s*(?:해당\s*)?(?:파일[을를]?\s*)?(?:전달해|전달하고|보내줘|보내고|보내\s*줘|전송해)', text))


def _shell(guest, text, *, timeout=12):
    return guest.call('shell', '-T', 'sh', '-s', data=(text + '\n').encode(), timeout=timeout).strip()


def _stored(guest, name):
    path = '/sdcard/Download/NateOn/' + name
    size = _shell(guest, 'test -f ' + shlex.quote(path) + ' && stat -c %s '
                  + shlex.quote(path) + ' || true')
    return path if size.isdigit() and int(size) > 0 else None


def _card_names(tree):
    return [n.get('text', '') for n in tree.iter('node')
            if n.get('resource-id') == NATE + 'receive_file_name']


def _select(guest, room, query):
    import nateon_file_send as nateon
    tree = nateon._open_chat(guest, room)
    terms = [re.sub(r'[\s_·-]+', '', term).casefold() for term in query.split()]
    found = {}
    for page in range(3):
        for name in _card_names(tree):
            normalized = re.sub(r'[\s_·-]+', '', name).casefold()
            if terms and all(term in normalized for term in terms):
                found[name] = name
        if found:
            break
        if page < 2:
            guest.call('shell', 'input', 'swipe', '100', '650', '100', '1900', '350')
            tree = guest.tree()
    if len(found) != 1:
        raise ValueError('지정 단체방의 최근 화면에서 파일 하나를 고르지 못했어요. 정확한 파일명을 지정해 주세요.')
    name = next(iter(found))
    import file_operations
    file_operations._name(name)
    return name, tree


def _download(guest, name, tree, save, authorize, item):
    remote = _stored(guest, name)
    if remote:
        if item.get('download_requested'):
            return remote
        ident=item.get('preserve_existing','')
        if not re.fullmatch('[a-f0-9]{32}',ident):
            raise ValueError('기기에 같은 이름의 기존 파일이 있어 새 첨부와 구분해야 해요. 임의로 재사용하지 않습니다.')
        # Keep the old guest copy without consuming another copy's disk space.
        # Only the intake's explicit current-request namespace can opt in.
        digest=_shell(guest,'sha256sum '+shlex.quote(remote),timeout=180).split()[0]
        backup='/sdcard/Download/NateOn/.aemeath-preserved/'+ident+'/'+name
        previous=item.get('previous_remote')
        expected=dict(path=remote,backup=backup,sha256=digest)
        if previous and previous!=expected:raise ValueError('기존 기기 보관본의 내용이 바뀌었어요.')
        item['previous_remote']=expected;save();authorize()
        command=('set -e\nsource='+shlex.quote(remote)+'\ntarget='+shlex.quote(backup)+'\n'
                 +'test "$(sha256sum "$source" | cut -d " " -f 1)" = '+shlex.quote(digest)+'\n'
                 +'test ! -e "$target"\nmkdir -p '+shlex.quote(str(Path(backup).parent).replace('\\','/'))+'\n'
                 +'mv -n "$source" "$target"\ntest ! -e "$source"\nsha256sum "$target"')
        preserved=_shell(guest,command,timeout=180).split()[0]
        if preserved!=digest:raise ValueError('기기 보관본 이동 결과를 확인하지 못했어요.')
        item['previous_remote_preserved']=True;save()
    if item.get('download_requested'):
        # A pending download is reconciled, never re-clicked on every invocation.
        return None
    existing = _shell(guest, 'ls -a /sdcard/Download/NateOn 2>/dev/null || true').splitlines()
    if any(s.startswith('.pending-') and s.endswith('-' + name) for s in existing):
        raise ValueError('같은 파일의 기존 수신이 진행 중이거나 멈춰 있어요. 중복 다운로드하지 않습니다.')
    matches = [n for n in tree.iter('node') if n.get('resource-id') == NATE + 'receive_file_name'
               and n.get('text') == name]
    if len(matches) != 1:
        raise ValueError('선택한 파일 카드가 바뀌었어요.')
    parents = {c: p for p in tree.iter() for c in p}
    row = matches[0]
    buttons = []
    while row in parents:
        row = parents[row]
        if len(_card_names(row)) == 1:
            buttons = [n for n in row.iter('node') if n.get('resource-id') == NATE + 'button_receive_file_download']
            if len(buttons) == 1:
                break
    if len(buttons) != 1:
        raise ValueError('파일 저장 버튼을 하나로 확인하지 못했어요.')
    authorize()
    guest.tap(buttons[0])
    tree = guest.tree()
    choices = [n for n in tree.iter('node') if n.get('text') == '내 폰에 저장']
    if len(choices) != 1:
        raise ValueError('내 폰에 저장 메뉴를 확인하지 못했어요.')
    # Record before the effect so recovery cannot start another download blindly.
    item['download_requested'] = time.time()
    save()
    guest.tap(choices[0])
    tree = guest.tree()
    messages = [n.get('text', '') for n in tree.iter('node') if n.get('resource-id') == 'android:id/message']
    if any('파일의 크기가 5MB를 초과' in s for s in messages):
        buttons = [n for n in tree.iter('node') if n.get('text') == '전송']
        if len(buttons) != 1:
            raise ValueError('다운로드 데이터 안내창을 확인하지 못했어요.')
        authorize()
        guest.tap(buttons[0])
    return None


def _receive(guest, item, incoming, save, authorize, tree, *, preserve=None):
    name = item['name']
    remote = _download(guest, name, tree, save, authorize, item)
    deadline = time.monotonic() + 15
    next_screen = time.monotonic() + 1
    delay = .25
    while not remote:
        authorize()
        remote = _stored(guest, name)
        if remote:
            break
        now = time.monotonic()
        if now >= next_screen or now >= deadline:
            state = guest.tree()
            if any('다운로드 실패' == n.get('text') for n in state.iter('node')):
                item['receive_state'] = 'failed'
                save()
                raise ValueError('네이트온 앱에서 다운로드 실패를 확인했어요. 같은 파일을 반복 요청하지 않습니다.')
            next_screen = time.monotonic() + 3
            if time.monotonic() >= deadline:
                authorize()
                remote = _stored(guest, name)
                break
            continue
        time.sleep(min(delay, deadline-now))
        delay = min(.75, delay*1.5)
    if not remote:
        item['receive_state'] = 'pending'
        save()
        return None
    authorize()
    digest = _shell(guest, 'sha256sum ' + shlex.quote(remote), timeout=180).split()[0]
    if not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('수신 원본 해시를 확인하지 못했어요.')
    destination = Path(incoming) / name
    existing = destination.exists()
    if existing and preserve:
        import file_operations as ops
        observed=ops.observe(destination)
    if existing and sender._file_digest(destination) == digest:
        return dict(path=str(destination), sha256=digest, name=name, received=time.time())
    if existing and not (preserve and destination.is_file()):
        raise ValueError('수신 폴더에 같은 이름의 다른 파일이 있어 덮어쓰지 않았어요.')
    authorize()
    temporary = destination.parent / ('.nateon-' + uuid.uuid4().hex + '.part')
    import os
    try:
        guest.call('pull', remote, str(temporary), timeout=180)
        if sender._file_digest(temporary) != digest:
            raise ValueError('수신 파일의 내용이 원본과 달라요.')
        # Only archive after verification. Never overwrite a concurrent arrival.
        if existing:preserve(destination,observed)
        authorize()
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return dict(path=str(destination), sha256=digest, name=name, received=time.time())


def _archive(db, rid, item, root, label, *, evidence, save=lambda: None):
    import file_operations as ops
    import office_fastlane as fast
    if evidence.get('state') != 'sent':
        raise ValueError('전송 확인 전에는 전달완료 폴더로 옮기지 않아요.')
    source = Path(item['received']['path'])
    digest = item['received']['sha256']
    if item.get('filed_path'):
        if sender._file_digest(Path(item['filed_path'])) != digest:
            raise ValueError('정리한 파일 내용이 바뀌었어요.')
        return item['filed_path']
    name = item['name']
    country = '일본' if '일본' in name else '중국' if '중국' in name else '그외'
    parent = ops._guard(Path(root) / country)
    if not parent.is_dir():
        raise ValueError('등록된 전달완료 국가 폴더가 없어요.')
    date = re.match(r'(20\d{2})[.\-_](\d{2})[.\-_](\d{2})', name)
    day = '-'.join(date.groups()) if date else dt.datetime.now(TZ).date().isoformat()
    folder = ops._name(day + ' ' + label)
    actions = item.get('filing_actions')
    if not actions:
        if sender._file_digest(source) != digest:
            raise ValueError('전달한 원본 파일 내용이 바뀌었어요.')
        actions = [dict(op='mkdir', id='delivered', parent=ops.observe(parent), name=folder),
                   dict(op='move', source=ops.observe(source), parent_action='delivered')]
        item['filing_actions'] = actions
        save()
    filing_id = uuid.uuid5(uuid.NAMESPACE_URL, rid + ':nateon-delivered:' + name).hex
    result = fast.run_files(db, actions, '메신저 파일 전달완료 정리', filing_id,
                            root_request_id=rid)
    item['filing'] = result
    save()
    if result['state'] != 'completed':
        raise ValueError('전달완료 정리가 아직 완료되지 않았어요.')
    job = ops.load(db, result['job_id'])
    target = next(a['destination'] for a in job['actions'] if a['op'] == 'move')
    if sender._file_digest(Path(target)) != digest:
        raise ValueError('정리한 파일이 전달 원본과 달라요.')
    item['filed_path'] = target
    save()
    return target


@runtime.operation
def run(db, rid, args):
    import office_current_task
    import office_fastlane
    import messenger_batch as batch
    import hanbiro_guest_send as hanbiro
    from messenger_file_routines import _authorize_send
    def authorize():
        current = office_current_task.require_current(rid)
        _authorize_send(db, rid)
        if not authorized(current['user_message'], args) or current.get('followups'):
            raise ValueError('현재 원문의 네이트온 파일·수신자와 실행 내용이 다릅니다.')
    authorize()
    cfg = config()
    import file_operations as ops
    ops._name(args['query'])
    for key in ('incoming', 'delivered_root'):
        if not ops._guard(Path(cfg[key])).is_dir():
            raise ValueError('등록한 수신·전달완료 폴더가 없어요.')
    path = sender.PRIVATE / 'nateon-workflows' / (rid + '.json')
    signature = hashlib.sha256(json.dumps([args, cfg], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with batch._locked(batch._item_id(rid, 'nateon-workflow', 'lock')), office_fastlane.native_control(db, rid):
        plan = json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(
            request_id=rid, signature=signature, state='selecting', item={}, started=time.time())
        if plan['signature'] != signature:
            raise ValueError('기존 작업의 수신자·자료·수신 설정이 달라졌어요.')
        def save():
            plan['timings'] = runtime.metrics()
            sender._save(path, plan)
        if plan['state'] == 'completed':
            return plan
        item = plan['item']
        if not item.get('received'):
            with hanbiro.connected() as guest:
                with runtime.stage('nateon_receive'):
                    name, tree = _select(guest, cfg['room'], item.get('name') or args['query'])
                    item['name'] = name
                    save()
                    received = _receive(guest, item, cfg['incoming'], save, authorize, tree)
                    if not received:
                        plan['state'] = 'receive_pending'
                        save()
                        return plan
                    item['received'] = received
                    plan['state'] = 'received'
                    save()
        # Archives containing images are never sent automatically; preserve original path.
        if Path(item['name']).suffix.casefold() not in {'.xlsx', '.xls', '.csv', '.tsv', '.docx', '.pdf', '.eventbrief'}:
            plan['state'] = 'manual_delivery'
            plan['original_path'] = item['received']['path']
            save()
            return plan
        authorize()
        delivery = plan.get('delivery', {})
        if delivery.get('state') != 'sent':
            with runtime.stage('delivery'):
                if not plan.get('batch_prepared'):
                    batch.prepare(rid, [dict(key='nateon-incoming', recipient=args['recipient'],
                        files=[dict(path=item['received']['path'], sha256=item['received']['sha256'])])], db=db)
                    plan['batch_prepared'] = True
                    save()
                delivery = batch.run(rid, db=db)
                plan['delivery'] = delivery
                save()
        if delivery['state'] != 'sent':
            plan['state'] = 'awaiting_confirmation'
            save()
            return plan
        with runtime.stage('delivered_filing'):
            _archive(db, rid, item, cfg['delivered_root'], args['query'], evidence=delivery, save=save)
        plan['state'] = 'completed'
        plan['completed'] = time.time()
        save()
        return plan


def registered(db, rid, args, *, action='forward'):
    import subprocess
    from messenger_attachments import _runtime
    import task_control
    task_control.checkpoint()
    result = subprocess.run([str(_runtime()), '-X', 'utf8', str(Path(__file__).resolve())],
        input=json.dumps(dict(db=str(Path(db).resolve()), request_id=rid, args=args,action=action), ensure_ascii=False),
        text=True, encoding='utf-8', capture_output=True, timeout=1800,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError('파일 작업이 중단됐어요. 기존 작업 원장에서 남은 단계만 확인하세요.')
    response = json.loads(result.stdout)
    if response.get('stopped'):
        raise task_control.Stopped()
    if response.get('error'):
        raise ValueError(response['error'])
    return response['data']


if __name__ == '__main__':
    import sys
    import task_control
    try:
        payload = json.load(sys.stdin)
        response = dict(data=intake(payload['db'],payload['request_id']) if payload.get('action')=='intake' else run(payload['db'], payload['request_id'], payload['args']))
    except task_control.Stopped:
        response = dict(stopped=True)
    except Exception as error:
        response = dict(error=str(error) if isinstance(error, ValueError) else '수신·전달 작업이 중단됐어요. 기존 기록을 보존했습니다.')
    print(json.dumps(response, ensure_ascii=False))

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
        raise ValueError('기기에 같은 이름의 기존 파일이 있어 새 첨부와 구분해야 해요. 임의로 재사용하지 않습니다.')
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


def _receive(guest, item, incoming, save, authorize, tree):
    name = item['name']
    remote = _download(guest, name, tree, save, authorize, item)
    deadline = time.monotonic() + 15
    while not remote and time.monotonic() < deadline:
        authorize()
        remote = _stored(guest, name)
        if remote:
            break
        state = guest.tree()
        if any('다운로드 실패' == n.get('text') for n in state.iter('node')):
            item['receive_state'] = 'failed'
            save()
            raise ValueError('네이트온 앱에서 다운로드 실패를 확인했어요. 같은 파일을 반복 요청하지 않습니다.')
        time.sleep(.25)
    if not remote:
        item['receive_state'] = 'pending'
        save()
        return None
    digest = _shell(guest, 'sha256sum ' + shlex.quote(remote), timeout=180).split()[0]
    destination = Path(incoming) / name
    if destination.exists() and sender._file_digest(destination) != digest:
        raise ValueError('수신 폴더에 같은 이름의 다른 파일이 있어 덮어쓰지 않았어요.')
    if not destination.exists():
        temporary = destination.parent / ('.nateon-' + uuid.uuid4().hex + '.part')
        guest.call('pull', remote, str(temporary), timeout=180)
        if sender._file_digest(temporary) != digest:
            raise ValueError('수신 파일의 내용이 원본과 달라요.')
        # Hard-link publication cannot clobber a concurrently created destination.
        import os
        os.link(temporary, destination)
        temporary.unlink()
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


def registered(db, rid, args):
    import subprocess
    from messenger_attachments import _runtime
    import task_control
    task_control.checkpoint()
    result = subprocess.run([str(_runtime()), '-X', 'utf8', str(Path(__file__).resolve())],
        input=json.dumps(dict(db=str(Path(db).resolve()), request_id=rid, args=args), ensure_ascii=False),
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
        response = dict(data=run(payload['db'], payload['request_id'], payload['args']))
    except task_control.Stopped:
        response = dict(stopped=True)
    except Exception as error:
        response = dict(error=str(error) if isinstance(error, ValueError) else '수신·전달 작업이 중단됐어요. 기존 기록을 보존했습니다.')
    print(json.dumps(response, ensure_ascii=False))

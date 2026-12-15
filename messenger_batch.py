"""Immutable, resumable Hanbiro deliveries through the existing sender.

No AI calls, desktop input, app restart, automatic resend or source-file changes.
One batch identity per actual Office request; completion requires every receipt.
"""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time

import messenger_send as sender
import messenger_runtime as runtime


def _record(request_id):
    return sender._record(request_id).parent.parent / 'batches' / (request_id + '.json')


@contextmanager
def _locked(request_id):
    path = _record(request_id).with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError('이 묶음의 실행 잠금이 있어요. 기존 실행과 발신 기록을 먼저 확인해 주세요.') from None
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps(dict(pid=os.getpid(), started=time.time())))
        yield
    finally:
        path.unlink()


def _authorize(db, request_id, expected=None, *, root_request_id=None):
    import office_current_task
    from messenger_file_routines import _authorize_send

    root_request_id=root_request_id or request_id
    boundary = office_current_task.require_current(root_request_id)
    _authorize_send(db, root_request_id)
    if root_request_id!=request_id:
        import messenger_work_scope
        if request_id not in messenger_work_scope.current(root_request_id)['operation_ids']:
            raise ValueError('전송 작업이 현재 추가 지시와 일치하지 않아요.')
    signature = hashlib.sha256(json.dumps({key: boundary.get(key) for key in (
        'source', 'thread_id', 'user_message', 'followups', 'input_revision', 'followup_input_id')},
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if expected is not None and signature != expected:
        raise ValueError('준비 후 사용자 지시가 바뀌었어요. 기존 발신 결과를 보존하고 새 지시를 확인해 주세요.')
    return signature


def _item_id(request_id, key, role):
    return hashlib.sha256(json.dumps([request_id, key, role], ensure_ascii=False).encode()).hexdigest()[:32]


def status(request_id):
    """Read only, including after the originating request has ended."""
    return json.loads(_record(request_id).read_text('utf-8'))


@runtime.operation
def prepare(request_id, jobs, *, db, root_request_id=None):
    """Resolve all original files and exact private rooms before any dispatch.

    jobs: [{key, recipient, files: [{path, sha256}], text?: str}]. Stable keys
    identify one assignment; changing an existing batch is rejected.
    """
    path = _record(request_id)
    db = str(Path(db).resolve())
    root_request_id=root_request_id or request_id
    boundary = _authorize(db, request_id,root_request_id=root_request_id)
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 20:
        raise ValueError('전송 묶음은 1~20개 업무로 지정해 주세요.')
    manifest, keys, items = [], set(), set()
    for job in jobs:
        if not isinstance(job, dict) or set(job) - {'key', 'recipient', 'files', 'text'}:
            raise ValueError('전송 업무의 항목을 확인해 주세요.')
        key, recipient, files, text = (job.get('key'), job.get('recipient'), job.get('files'), job.get('text', ''))
        if not isinstance(key, str) or not 1 <= len(key) <= 100 or key in keys:
            raise ValueError('업무별로 고유한 고정 키가 필요해요.')
        keys.add(key)
        if not isinstance(recipient, str) or not recipient.strip():
            raise ValueError('정확한 한비로 수신자를 지정해 주세요.')
        if not isinstance(files, list) or not 1 <= len(files) <= 30:
            raise ValueError('업무별 원본 파일 1~30개를 지정해 주세요.')
        if not isinstance(text, str) or len(text) > 2000:
            raise ValueError('전달 문구는 2000자 이내로 지정해 주세요.')
        room = sender.private_room(recipient)
        entry = dict(key=key, recipient=recipient, room=room, files=[], text=text)
        for index, item in enumerate(files):
            if not isinstance(item, dict) or set(item) != {'path', 'sha256'}:
                raise ValueError('원본 절대경로와 확인한 SHA-256을 모두 지정해 주세요.')
            digest = item['sha256']
            if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError('원본 파일의 SHA-256을 확인해 주세요.')
            source = sender.ops._guard(Path(item['path']))
            identity = (room, str(source).casefold())
            if identity in items:
                raise ValueError('같은 수신자에게 같은 파일을 중복 지정했어요.')
            items.add(identity)
            if len(items) > 60:
                raise ValueError('한 묶음에는 원본 파일을 60개까지 지정해 주세요.')
            if not source.is_file() or not 0 < source.stat().st_size <= 2 * 1024**3:
                raise ValueError('원본 파일의 존재와 크기를 확인해 주세요.')
            if sender._file_digest(source) != digest:
                raise ValueError('원본 파일의 SHA-256이 준비값과 달라요.')
            entry['files'].append(dict(id=_item_id(request_id, key, f'file-{index}'),
                                       path=str(source), sha256=digest))
        if text.strip():
            entry['text_id'] = _item_id(request_id, key, 'text')
        manifest.append(entry)
    with _locked(request_id):
        if path.exists():
            old = status(request_id)
            if old['manifest'] != manifest or old['db'] != db:
                raise ValueError('기존 묶음의 수신자·파일·문구·업무 구성이 달라요. 기존 발신 결과를 먼저 확인해 주세요.')
            if old.get('root_request_id',request_id)!=root_request_id:raise ValueError('전송 작업의 원래 요청이 달라요.')
            _authorize(db, request_id, old['instruction_signature'],root_request_id=root_request_id)
            return old
        _authorize(db, request_id, boundary,root_request_id=root_request_id)
        # Use the same per-item journal that single sends and reconciliation use.
        for job in manifest:
            for item in job['files']:
                sender.prepare(item['id'], job['room'], job['recipient'], item['path'], expected_sha256=item['sha256'])
            if job.get('text_id'):
                sender.prepare_text(job['text_id'], job['room'], job['recipient'], job['text'])
        _authorize(db, request_id, boundary,root_request_id=root_request_id)
        plan = dict(request_id=request_id,root_request_id=root_request_id, db=db, manifest=manifest, state='prepared', instruction_signature=boundary,
                    created=time.time(), receipts={}, model_calls=0, foreground_ui=False)
        sender._save(path, plan)
        return plan


@runtime.operation
def run(request_id, *, db, confirmation_seconds=12):
    """One worker/guest connection; stop at the first unconfirmed effect.

    Existing sent items are skipped. dispatching/unknown items are reconciled
    only, even on an explicit later invocation. Never replay a whole batch.
    """
    import office_fastlane
    import task_control
    import hanbiro_guest_send

    if not 0 <= confirmation_seconds <= 300:
        raise ValueError('발신 확인 대기 범위를 확인해 주세요.')
    db = str(Path(db).resolve())
    root_request_id=status(request_id).get('root_request_id',request_id)
    _authorize(db, request_id,root_request_id=root_request_id)
    with _locked(request_id):
        plan = status(request_id)
        if plan['db'] != db:
            raise ValueError('준비한 묶음의 업무 원장이 바뀌었어요.')
        path = _record(request_id)

        def authorize():
            _authorize(db, request_id, plan['instruction_signature'],root_request_id=root_request_id)

        def save():
            plan['timings'] = runtime.metrics()
            sender._save(path, plan)

        guest = None
        try:
            with office_fastlane.native_control(db, root_request_id), ExitStack() as stack:
                for job in plan['manifest']:
                    steps = [('file', item['id']) for item in job['files']]
                    if job.get('text_id'):
                        steps.append(('text', job['text_id']))
                    for kind, ident in steps:
                        authorize()
                        task_control.checkpoint()
                        confirm = sender.confirm if kind == 'file' else sender.confirm_text
                        dispatch = sender.dispatch if kind == 'file' else sender.dispatch_text
                        record = sender._record(ident)
                        if kind == 'text':
                            record = record.parent.parent / 'outgoing-text' / (ident + '.json')
                        current = json.loads(record.read_text('utf-8'))
                        if current['state'] == 'prepared':
                            if guest is None and not sender.direct_ready():
                                guest = stack.enter_context(hanbiro_guest_send.connected())
                            plan['state'] = 'running'
                            save()
                            current = dispatch(ident, authorize=authorize, guest=guest)
                        else:
                            current = confirm(ident)
                        # No-progress file selection cannot be repaired by waiting on PC cache.
                        failed_selection = current.get('transport') == 'android' and kind == 'file' and current.get('phase') in {
                            'picker_not_closed','native_upload_error','upload_not_observed'}
                        wait_seconds=confirmation_seconds
                        if current.get('phase')=='native_uploading':
                            wait_seconds=max(wait_seconds,min(300,20+current.get('size',0)/(1024*1024)))
                        deadline = time.monotonic() + (0 if failed_selection else wait_seconds)
                        while current['state'] in {'awaiting_confirmation', 'dispatching', 'unknown'}:
                            authorize()
                            current = confirm(ident)
                            if current['state'] == 'sent' or time.monotonic() >= deadline:
                                break
                            task_control.checkpoint()
                            time.sleep(0.75)
                        plan['receipts'][ident] = sender.public(current)
                        save()
                        if current['state'] != 'sent':
                            plan.update(state='awaiting_confirmation', blocked_item=ident)
                            save()
                            return plan
                plan.pop('blocked_item', None)
                plan.update(state='sent', confirmed=time.time())
                save()
                return plan
        except BaseException as error:
            # The per-item journal was saved before any external mutation.
            # Preserve it even if cancellation happens during confirmation.
            plan.update(state='stopped' if isinstance(error, task_control.Stopped) else 'interrupted')
            save()
            raise

"""One bounded, durable receive/organize/forward routine. No model calls."""
from pathlib import Path
import hashlib,json,re,subprocess,sys,time,uuid
import messenger_runtime as runtime

def match(text):
    # Full sentence only: a general repair request or quoted old instruction cannot send.
    text=text.strip().rstrip('.!')
    pattern=(r'(?:(?:지금|방금)\s*)?(?P<sender>[가-힣]{2,10}?)(?:에게서|한테서|에게|한테|이|가)\s+'
             r'(?P<query>[^\r\n.!?]{0,80}?)(?:작업\s*)?완료(?:된\s*거|된\s*파일|파일)?\s*'
             r'(?:(?:가|이)\s*)?(?:(?:왔거든|왔어|도착했어|받았어)\s*)?(?:그거\s*)?(?:파일\s*)?'
             r'정리(?:하고|해서|한\s*후(?:에)?)\s*(?:그리고\s*)?'
             r'(?P<target>한비로톡|한비로|네이트온)(?:으로|로)?\s+'
             r'(?:[“\"](?P<room>[^”\"\r\n]{1,160})[”\"]|(?P<person>[가-힣]{2,10}?))'
             r'\s*(?:님)?\s*(?:단체방|개인방)?\s*(?:에게|한테|에)\s*'
             r'(?:전달해|보내|넘겨|전송해)\s*(?:줘|주세요)?')
    m=re.fullmatch(pattern,text)
    if not m:return None
    a=m.groupdict();return dict(sender=a['sender'],query=a['query'].strip(),
        target='nateon' if a['target']=='네이트온' else 'hanbiro',recipient=a['room'] or a['person'])

def _path(rid):
    import messenger_send as sender
    return sender._record(rid).parent.parent/'workflows'/(rid+'.json')

def _select(sender_name,query):
    import messenger_send as sender
    reader=sender._attachment_reader();room=sender.private_room(sender_name)
    _,_,rows=reader._attachments()
    candidates=[r for r in rows.values() if r['room']==room and r['direction']=='in' and r['sender']==sender_name]
    if not candidates:raise ValueError('해당 발신자의 수신 첨부가 캐시에 없어요. 전체 서버 이력으로 추정하지 않습니다.')
    latest=max(float(r['posted']) for r in candidates)
    # "Just arrived" must not silently pick an old cached deliverable.
    if not -60 <= time.time()-latest/1000 <= 24*3600:
        raise ValueError('최근24시간의 새 첨부를 확인하지 못했어요. 오래된 완료파일을 대신 전달하지 않습니다.')
    selected=[r for r in candidates if float(r['posted'])==latest]
    if len(selected)>30:raise ValueError('최신 첨부 묶음이 너무 커서 파일 선택이 필요해요.')
    rooms=reader.chat_snapshot([], [room])['rooms']
    nearby=[m['text'] for r in rooms for m in r['messages'] if m['direction']=='in'
            and m['sender']==sender_name and abs(m['posted']-latest/1000)<600]
    evidence=' '.join([r['name'] for r in selected]+nearby).casefold()
    topic=re.sub(r'\s*(?:작업|파일)\s*$','',query).strip().casefold()
    terms=[t for t in topic.split() if t not in {'최신','최근','금방','작업'}]
    aliases={'이벤트':('이벤트','배너','행사'),'이미지':('이미지','시안','배너','image')}
    if any(not any(v in evidence for v in aliases.get(t,(t,))) for t in terms):
        raise ValueError('최신 첨부의 파일명·동시기 메시지와 요청한 작업 내용이 맞지 않아요. 후보를 추측해 보내지 않습니다.')
    return [{k:r[k] for k in ('ref','name','size','room','sender','posted')} for r in sorted(selected,key=lambda r:r['ref'])]

@runtime.operation
def run(db,rid,args):
    import messenger_send as sender,messenger_batch as batch
    import messenger_attachments as attachments,office_fastlane,file_operations as ops
    import office_current_task,brand_status,task_control
    from messenger_file_routines import _authorize_send
    def authorize():
        boundary=office_current_task.require_current(rid)
        _authorize_send(db,rid)
        if match(boundary['user_message'])!=args or boundary.get('followups'):
            raise ValueError('현재 원문·후속 지시와 자동 파일전달 계획이 일치하지 않아요.')
    authorize();path=_path(rid)
    signature=hashlib.sha256(json.dumps(args,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with batch._locked(batch._item_id(rid,'workflow','lock')),office_fastlane.native_control(db,rid):
        plan=json.loads(path.read_text('utf-8')) if path.exists() else dict(request_id=rid,signature=signature,state='selecting',items=[],timings={})
        if plan['signature']!=signature:raise ValueError('준비한 전달 내용이 바뀌었어요.')
        def save():
            plan['timings']=runtime.metrics();sender._save(path,plan)
        if plan['state']=='sent':return plan
        try:
            if not plan['items']:
                with runtime.stage('selection'):selected=_select(args['sender'],args['query'])
                root,_=brand_status._config()
                destination=ops._guard(root/args['sender']/'완료파일')
                if not destination.is_dir():raise ValueError('해당 담당자의 기존 완료파일 폴더가 없어 정리 위치 확인이 필요해요.')
                plan['items']=[dict(source=r) for r in selected]
                plan['destination']=str(destination);plan['state']='receiving';save()
            for item in plan['items']:
                authorize();task_control.checkpoint()
                if not item.get('download_id'):
                    with runtime.stage('receive_start'):
                        job=attachments.download(db,item['source']['ref'])
                    item['download_id']=job['id'];item['download_reused']=bool(job.get('reused'));save()
                if not item.get('received'):
                    with runtime.stage('receive'):
                        deadline=time.monotonic()+350
                        while True:
                            authorize();receipt=attachments.status(db,item['download_id'])
                            if receipt['state']=='downloaded':break
                            if receipt['state'] not in {'queued','downloading'}:raise ValueError('다운로드 중단 상태를 확인했어요. 같은 첨부를 자동으로 다시 받지 않습니다.')
                            if time.monotonic()>=deadline:raise ValueError('기존 다운로드가 아직 진행 중입니다.')
                            time.sleep(.5)
                    if receipt['ref']!=item['source']['ref']:raise ValueError('수신 원본 식별자가 달라요.')
                    item['received']=receipt;save()
                if not item.get('organized_path'):
                    with runtime.stage('organize'):
                        source=Path(item['received']['path']);destination=Path(plan['destination'])
                        if not item.get('organize_actions') and sender._file_digest(source)!=item['received']['sha256']:raise ValueError('받은 파일 내용이 바뀌었어요.')
                        target=destination/item['source']['name']
                        if not item.get('organize_actions') and target.is_file() and sender._file_digest(target)==item['received']['sha256']:
                            item['organized_path']=str(target)
                        else:
                            organize_id=uuid.uuid5(uuid.NAMESPACE_URL,rid+':organize:'+item['source']['ref']).hex
                            if not item.get('organize_actions'):
                                item['organize_actions']=[dict(op='move',source=ops.observe(source),parent=ops.observe(destination),name=source.name)];save()
                            result=office_fastlane.run_files(db,item['organize_actions'],
                                '메신저 완료파일 정리',organize_id,conflict='rename',root_request_id=rid)
                            item['organization']=result;save()
                            if result['state']!='completed':raise ValueError('파일 정리가 아직 완료되지 않았어요.')
                            actual=ops.load(db,result['job']['id'])
                            item['organized_path']=actual['actions'][0]['destination']
                        if sender._file_digest(Path(item['organized_path']))!=item['received']['sha256']:raise ValueError('정리 후 원본 내용이 달라요.')
                    plan['state']='organized';save()
            authorize();plan['state']='sending';save()
            if args['target']=='hanbiro':
                with runtime.stage('send'):
                    batch.prepare(rid,[dict(key='received-completion',recipient=args['recipient'],files=[dict(path=i['organized_path'],sha256=i['received']['sha256']) for i in plan['items']])],db=db)
                    result=batch.run(rid,db=db)
            else:
                import nateon_file_send
                receipts=[]
                for index,item in enumerate(plan['items']):
                    with runtime.stage('send'):
                        receipt=nateon_file_send.send_file(batch._item_id(rid,'received-completion',str(index)),args['recipient'],Path(item['organized_path']),
                            expected_sha256=item['received']['sha256'],authorize=authorize)
                    receipts.append(receipt);plan['delivery']=receipts;save()
                    if receipt.get('state')!='sent':break
                result=dict(state='sent' if len(receipts)==len(plan['items']) and all(r.get('state')=='sent' for r in receipts) else 'awaiting_confirmation',receipts=receipts)
            plan['delivery']=result;plan['state']=result['state'];save();return plan
        except BaseException as error:
            if isinstance(error,task_control.Stopped):
                for item in plan['items']:
                    if item.get('download_id') and not item.get('download_reused') and not item.get('received'):
                        attachments.cancel(db,item['download_id'])
            plan['state']='stopped' if isinstance(error,task_control.Stopped) else 'needs_reconciliation'
            plan['error']=str(error)[:400] if isinstance(error,ValueError) else type(error).__name__;save();raise

def registered(db,rid,args):
    from messenger_attachments import _runtime
    import task_control
    task_control.checkpoint()
    result=subprocess.run([str(_runtime()),'-X','utf8',str(Path(__file__).resolve())],
        input=json.dumps(dict(db=str(Path(db).resolve()),request_id=rid,args=args),ensure_ascii=False),
        text=True,encoding='utf-8',capture_output=True,timeout=1800,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('파일전달 작업이 중단됐어요. 기존 작업기록을 확인하고 재전송하지 마세요.')
    response=json.loads(result.stdout)
    if response.get('stopped'):raise task_control.Stopped()
    if response.get('error'):raise ValueError(response['error'])
    return response['data']

if __name__=='__main__':
    try:
        p=json.load(sys.stdin);response=dict(data=run(p['db'],p['request_id'],p['args']))
    except BaseException as error:
        import task_control
        if isinstance(error,task_control.Stopped):response=dict(stopped=True)
        elif not isinstance(error,Exception):raise
        else:response=dict(error=str(error) if isinstance(error,ValueError) else '파일 전달 실행이 중단됐어요. 기존 기록을 확인하세요.')
    print(json.dumps(response,ensure_ascii=False))

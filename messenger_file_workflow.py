"""One bounded, durable receive/organize/forward routine. No model calls."""
from pathlib import Path
import hashlib,json,re,subprocess,sys,time,uuid
import messenger_runtime as runtime

REGISTERED_GROUP='@product-group'


def match(text):
    if not isinstance(text,str) or re.search(r'예전|과거|인용|예시|테스트|취소|중지|보내지|전달하지|전송하지|하지\s*마',text):return None
    shorthand=re.fullmatch(r'(?P<sender>[가-힣]{2,10}?)(?:에게|한테)도\s*완료\s*파일\s*(?:왔어|도착했어)[.!]?\s*어떻게\s*해야\s*하는지\s*알지[?？]?',text.strip())
    if shorthand:return dict(sender=shorthand['sender'],query='',target='nateon',recipient=REGISTERED_GROUP,admin_update=True)
    text=text.strip().rstrip('.!').strip()
    # A bounded compound command; arbitrary trailing instructions never disappear.
    pattern=(r'(?:(?:지금|방금)\s*)?(?P<sender>[가-힣]{2,10}?)(?:에게서|한테서|에게|한테|이|가)\s+'
             r'(?P<query>[^\r\n.!?]{0,80}?)(?:작업\s*)?완료(?:된\s*(?:거|파일)|파일)?\s*'
             r'(?:(?:가|이)\s*)?(?:(?:왔거든|왔어|도착했어|받았어)[.!]?\s*)?'
             r'(?:(?:일단|먼저)\s*)?(?:그거\s*)?(?:파일\s*)?정리(?:하고|해서|한\s*후(?:에)?)\s*'
             r'(?:그리고\s*)?네이트온(?:으로|로)?\s*(?:상품팀\s*)?단체방(?:에|으로)?\s*'
             r'(?:전달하고|보내고|전송하고|넘기고)[,.]?\s*(?:그리고\s*)?'
             r'검은\s*관리자\s*(?:상태\s*)?(?:업데이트|갱신|반영)(?:까지)?\s*(?:해놔|해줘|해\s*줘|해둬|해두어|해주세요)')
    found=re.fullmatch(pattern,text)
    if found:return dict(sender=found['sender'],query=found['query'].strip(),target='nateon',recipient=REGISTERED_GROUP,admin_update=True)
    return _simple_match(text)


def _simple_match(text):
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


def canonical(args):
    result=dict(args)
    if not result.get('admin_update'):result.pop('admin_update',None)
    return result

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
    # Separate attachments from one submission can have slightly different
    # server timestamps (the observed HSY/GXP bundle differed by five ms).
    selected=[r for r in candidates if 0<=latest-float(r['posted'])<=2000]
    if len(selected)>30:raise ValueError('최신 첨부 묶음이 너무 커서 파일 선택이 필요해요.')
    rooms=reader.chat_snapshot([], [room])['rooms']
    nearby=[m['text'] for r in rooms for m in r['messages'] if m['direction']=='in'
            and m['sender']==sender_name and abs(m['posted']-latest/1000)<600]
    if len(selected)>1 and not any('완료' in text for text in nearby) and not all('완료' in r['name'] for r in selected):
        raise ValueError('동시기 첨부가 같은 완료 작업인지 확인되지 않아 발신하지 않았어요.')
    evidence=' '.join([r['name'] for r in selected]+nearby).casefold()
    topic=re.sub(r'\s*(?:작업|파일)\s*$','',query).strip().casefold()
    terms=[t for t in topic.split() if t not in {'최신','최근','금방','작업'}]
    aliases={'이벤트':('이벤트','배너','행사'),'이미지':('이미지','시안','배너','image')}
    if any(not any(v in evidence for v in aliases.get(t,(t,))) for t in terms):
        raise ValueError('최신 첨부의 파일명·동시기 메시지와 요청한 작업 내용이 맞지 않아요. 후보를 추측해 보내지 않습니다.')
    return [{k:r[k] for k in ('ref','name','size','room','sender','posted')} for r in sorted(selected,key=lambda r:r['ref'])]

@runtime.operation
def run(db,rid,args,*,defer_admin=False):
    import messenger_send as sender,messenger_batch as batch
    import messenger_attachments as attachments,office_fastlane,file_operations as ops
    import office_current_task,brand_status,task_control,messenger_work_scope
    from messenger_file_routines import _authorize_send
    scope=messenger_work_scope.current(rid,phase='completion')
    args=canonical(args)
    if match(scope['goal'])!=args:raise ValueError('현재 원문의 파일전달 계획과 일치하지 않아요.')
    operation_id=scope['operation_id']
    def authorize():
        messenger_work_scope.require(rid,operation_id,scope['signature'])
        _authorize_send(db,rid)
    authorize();path=_path(operation_id)
    signature=hashlib.sha256(json.dumps(args,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with batch._locked(batch._item_id(operation_id,'workflow','lock')),office_fastlane.native_control(db,rid):
        plan=json.loads(path.read_text('utf-8')) if path.exists() else dict(request_id=rid,operation_id=operation_id,signature=signature,state='selecting',items=[],timings={})
        if plan['signature']!=signature:raise ValueError('준비한 전달 내용이 바뀌었어요.')
        def save():
            plan['timings']=runtime.metrics();sender._save(path,plan)
        if plan['state']=='completed':
            if args.get('admin_update') and not plan.get('admin_finish') and not scope['phase']:
                import messenger_work_admin
                plan['admin_finish']=messenger_work_admin.finish(operation_id,plan['admin_space_id'],path.parent/(operation_id+'-admin'));save()
            return plan
        if plan['state']=='sent' and not args.get('admin_update'):return plan
        try:
            if not plan['items']:
                with runtime.stage('selection'):selected=_select(args['sender'],args['query'])
                root,_=brand_status._config()
                destination=ops._guard(root/args['sender']/'완료파일')
                if not destination.is_dir():raise ValueError('해당 담당자의 기존 완료파일 폴더가 없어 정리 위치 확인이 필요해요.')
                plan['items']=[dict(source=r) for r in selected]
                plan['destination']=str(destination);plan['state']='receiving';save()
            if not plan.get('recipient'):
                if args['recipient']==REGISTERED_GROUP:
                    import messenger_nateon_workflow
                    plan['recipient']=messenger_nateon_workflow.config()['room']
                else:plan['recipient']=args['recipient']
                save()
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
                            organize_id=uuid.uuid5(uuid.NAMESPACE_URL,operation_id+':organize:'+item['source']['ref']).hex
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
            manual=[i for i in plan['items'] if Path(i['organized_path']).suffix.casefold() in {'.zip','.rar','.7z','.mp4','.mov','.mxf','.jpg','.jpeg','.png','.webp','.gif','.bmp','.tif','.tiff','.psd','.ai'}]
            if manual:
                plan['original_paths']=[i['organized_path'] for i in manual];save()
            sending=[i for i in plan['items'] if i not in manual]
            if not sending:
                plan['state']='manual_delivery';save();return plan
            if isinstance(plan.get('delivery'),dict) and plan['delivery'].get('state')=='sent':
                result=plan['delivery']
            elif args['target']=='hanbiro':
                with runtime.stage('send'):
                    batch.prepare(operation_id,[dict(key='received-completion',recipient=plan['recipient'],files=[dict(path=i['organized_path'],sha256=i['received']['sha256']) for i in sending])],db=db,root_request_id=rid)
                    result=batch.run(operation_id,db=db)
            else:
                import nateon_file_send
                legacy=[batch._item_id(operation_id,'received-completion',str(plan['items'].index(item))) for item in sending]
                if any((nateon_file_send.nateon_guest.ROOT/'outgoing'/(ident+'.json')).exists() for ident in legacy) or len(sending)>10:
                    # Preserve prior per-file receipts; never switch a partial old
                    # run into a new group and repeat its successful deliveries.
                    receipts=[]
                    for ident,item in zip(legacy,sending):
                        with runtime.stage('send'):
                            receipt=nateon_file_send.send_file(ident,plan['recipient'],Path(item['organized_path']),
                                expected_sha256=item['received']['sha256'],authorize=authorize)
                        receipts.append(receipt);plan['delivery']=receipts;save()
                        if receipt.get('state')!='sent':break
                    result=dict(state='sent' if len(receipts)==len(sending) and all(r.get('state')=='sent' for r in receipts) else 'awaiting_confirmation',receipts=receipts)
                else:
                    with runtime.stage('send'):
                        result=nateon_file_send.send_files(batch._item_id(operation_id,'received-completion','group'),plan['recipient'],
                            [dict(path=i['organized_path'],sha256=i['received']['sha256']) for i in sending],authorize=authorize)
            plan['delivery']=result;plan['state']=result['state'];save()
            if result['state']=='sent' and args.get('admin_update'):
                import brand_admin_sync,messenger_work_admin
                authorize()
                if defer_admin:
                    plan['state']='awaiting_admin';save();return plan
                if not plan.get('admin_plans'):
                    with runtime.stage('admin_preflight'):
                        samples=messenger_work_admin.observe(rid,operation_id,plan,save)
                        plan['admin_plans']=messenger_work_admin.completion_plans(samples,plan['items'],args['sender'],operation_id)
                        save()
                plan['state']='updating_admin';save()
                with runtime.stage('admin_update'):
                    plan['admin_result']=brand_admin_sync.run(plan['admin_plans'],space_id=plan['admin_space_id'],finish=False,request_id=scope['admin_request_id'])
                expected={target['id'] for p in plan['admin_plans'] for target in p['targets']}
                actual={item.get('sample_id') for item in plan['admin_result']['items']}
                if actual!=expected or not all(i['state'] in {'verified','unchanged'} for i in plan['admin_result']['items']):
                    plan['state']='admin_needs_reconciliation';save();return plan
                plan['state']='completed';plan.pop('error',None);save()
                if not scope['phase']:
                    plan['admin_finish']=messenger_work_admin.finish(operation_id,plan['admin_space_id'],path.parent/(operation_id+'-admin'))
                save()
            return plan
        except BaseException as error:
            if isinstance(error,task_control.Stopped):
                for item in plan['items']:
                    if item.get('download_id') and not item.get('download_reused') and not item.get('received'):
                        attachments.cancel(db,item['download_id'])
            admin_result=getattr(error,'result',{})
            if admin_result.get('space_id'):plan['admin_space_id']=admin_result['space_id']
            plan['state']='stopped' if isinstance(error,task_control.Stopped) else 'needs_login' if admin_result.get('needs_login') else 'needs_reconciliation'
            plan['error']=str(error)[:400] if isinstance(error,ValueError) else type(error).__name__;save()
            if isinstance(error,task_control.Stopped):raise
            if not isinstance(error,Exception):raise
            return plan

def registered(db,rid,args,*,defer_admin=False):
    from messenger_attachments import _runtime
    import task_control
    task_control.checkpoint()
    result=subprocess.run([str(_runtime()),'-X','utf8',str(Path(__file__).resolve())],
        input=json.dumps(dict(db=str(Path(db).resolve()),request_id=rid,args=args,defer_admin=defer_admin),ensure_ascii=False),
        text=True,encoding='utf-8',capture_output=True,timeout=1800,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('파일전달 작업이 중단됐어요. 기존 작업기록을 확인하고 재전송하지 마세요.')
    response=json.loads(result.stdout)
    if response.get('stopped'):raise task_control.Stopped()
    if response.get('error'):raise ValueError(response['error'])
    return response['data']

if __name__=='__main__':
    try:
        p=json.load(sys.stdin);response=dict(data=run(p['db'],p['request_id'],p['args'],defer_admin=bool(p.get('defer_admin',False))))
    except BaseException as error:
        import task_control
        if isinstance(error,task_control.Stopped):response=dict(stopped=True)
        elif not isinstance(error,Exception):raise
        else:response=dict(error=str(error) if isinstance(error,ValueError) else '파일 전달 실행이 중단됐어요. 기존 기록을 확인하세요.')
    print(json.dumps(response,ensure_ascii=False))

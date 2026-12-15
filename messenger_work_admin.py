"""Sample-admin planning for one authorized messenger operation, via Ego only."""
import datetime as dt
import json
from pathlib import Path
import re
import subprocess

TZ=dt.timezone(dt.timedelta(hours=9))
FIELDS=('registration_status','worker','memo','start_date','end_date')


def normal(value):
    return re.sub(r'[^a-z0-9가-힣一-龥]','',str(value or '').casefold())


def observe(root_request_id,operation_id,plan,save):
    import brand_admin_sync
    import messenger_work_scope
    scope=messenger_work_scope.current(root_request_id)
    if operation_id not in scope['operation_ids']:raise ValueError('현재 관리자 작업 단계를 확인하세요.')
    try:
        result=brand_admin_sync.run([],space_id=plan.get('admin_space_id'),finish=False,
                                    observe=True,request_id=scope['admin_request_id'])
    except brand_admin_sync.AdminSyncError as error:
        if error.result.get('space_id'):plan['admin_space_id']=error.result['space_id']
        plan['admin_error']=error.result
        save()
        raise
    plan['admin_space_id']=result['space_id']
    plan['admin_observation']=result
    save()
    return result['samples']


def completion_plans(samples,items,person,operation_id):
    """Bind each received workbook to exactly one active arrival batch."""
    targets={}
    for item in items:
        name=normal(item['source']['name'])
        matches=[row for row in samples if row.get('sample_group')=='in_progress'
                 and row.get('registration_status')!='완료'
                 and len(normal(row.get('supplier_name')))>=2
                 and normal(row['supplier_name']) in name]
        if len(matches)!=1:
            raise ValueError('완료파일과 검은관리자 진행 차수 하나를 연결하지 못했어요: '+item['source']['name'])
        row=matches[0]
        worker=row.get('worker')
        if worker and worker!=person and not (len(worker)>=2 and person.endswith(worker)):
            raise ValueError('검은관리자에 다른 담당자가 있어 자동 완료 처리하지 않았어요.')
        targets[row['id']]=row
    day=dt.datetime.now(TZ).date().isoformat()
    return [dict(event_id=operation_id+':complete:'+str(row['id']),batch_id='sample-'+str(row['id']),
                 status='완료',worker=person,end_date=day,
                 remarks=day+' '+person+' 완료파일 수신·완료폴더 정리·단체방 전달 확인.',
                 targets=[dict(id=row['id'],tab=row['tab'],
                               identity={k:row[k] for k in ('supplier_name','warehouse_arrival_date','sample_group')},
                               expected={k:row.get(k) for k in FIELDS})]) for row in targets.values()]


def finish(operation_id,space_id,folder):
    """Close only this operation's confirmed Space, once, after its final receipt."""
    import ego_workspace
    folder=Path(folder).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    receipt=folder/'admin-finish.json'
    if receipt.exists():return json.loads(receipt.read_text(encoding='utf-8'))
    intent=folder/'admin-finish-intent.json'
    if intent.exists():return dict(finished=False,space_id=space_id,reason='Previous finish needs reconciliation; not repeated')
    import brand_status_registry as registry,task_control
    task_control.checkpoint()
    registry.atomic(intent,dict(space_id=space_id,operation_id=operation_id))
    entry=folder/'admin-finish.mjs'
    entry.write_text("const fs=await import('node:fs/promises');\n"
        +"const task=await taskSpace("+str(int(space_id))+");\n"
        +"const result=await task.finish({keep:[]});\n"
        +"await fs.writeFile("+json.dumps(receipt.as_posix())+",JSON.stringify({finished:true,result}));\n",
        encoding='utf-8')
    with (folder/'admin-finish.log').open('wb') as log:
        proc=subprocess.run([ego_workspace.executable(),'nodejs','-e',"await import('"+entry.as_uri()+"')"],
                            stdout=log,stderr=log,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode or not receipt.exists():
        return dict(finished=False,space_id=space_id,reason='Space completion needs reconciliation')
    result=json.loads(receipt.read_text(encoding='utf-8'))
    import brand_admin_sync
    transport=brand_admin_sync.PRIVATE/'sample-admin-sessions'/(operation_id+'.json')
    registry.atomic(transport,dict(space_id=space_id,page='p1',finished=True))
    return result

"""Execute one selected priority workbook assignment and its remaining steps.

The model selects a sample/file once. This executor binds it to the current
instruction, actual waiting row and original workbook before any delivery.
"""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import messenger_runtime as runtime


def authorized(goal,recipient):
    if recipient=='안용훈' and isinstance(goal,str) and re.fullmatch(r'(?:안용훈|용훈이|용훈)에게\s*검은관리자\s*우선순위\s*다음\s*것도\s*보내줘[.!]?',goal.strip()):return True
    pattern=(r'(?:그럼\s*)?(?:이제\s*)?검은\s*관리자에서\s*'
             r'(?:(?:다음\s*)?작업\s*)?우선순위\s*(?:목록|제품|리스트|브랜드)(?:을|를)?\s*찾아서\s*'
             +re.escape(recipient)+r'(?:님)?에게\s*(?:전달해야해|전달해야지|전달해|보내줘|작업지시해)(?:\s*줘)?[.!]?'
             r'(?:\s*이미지는\s*(?:일단\s*)?전달하지\s*마[.!]?)?')
    return isinstance(goal,str) and re.fullmatch(pattern,goal.strip()) is not None


def _path(operation_id):
    import messenger_send as sender
    return sender._record(operation_id).parent.parent/'assignments'/(operation_id+'.json')


@runtime.operation
def run(db,request_id,args):
    import brand_status,brand_admin_sync,office_fastlane,file_operations as ops
    import messenger_work_scope as scope,messenger_work_admin as admin
    import messenger_batch as batch,messenger_send as sender
    import messenger_nateon_workflow as nateon,task_control
    from messenger_file_routines import _authorize_send
    boundary=scope.current(request_id,phase='assignment');operation_id=boundary['operation_id']
    if not authorized(boundary['goal'],args['recipient']):
        raise ValueError('현재 원문의 우선 작업 배정 대상과 일치해야 해요.')
    if boundary['phase']:
        import messenger_file_workflow
        prior=messenger_file_workflow._path(boundary['phases']['completion'])
        if not prior.exists() or json.loads(prior.read_text('utf-8')).get('state')!='completed':
            raise ValueError('완료파일 전달과 관리자 완료 반영을 먼저 확인해야 해요.')
    if set(args)!={'recipient','sample_id','path','sha256'} or not isinstance(args['sample_id'],int) or isinstance(args['sample_id'],bool):
        raise ValueError('선택한 관리자 차수·수신자·엑셀 원본을 확인해 주세요.')
    def authorize():
        scope.require(request_id,operation_id,boundary['signature']);_authorize_send(db,request_id)
    authorize();path=_path(operation_id)
    signature=hashlib.sha256(json.dumps(args,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with batch._locked(batch._item_id(operation_id,'assignment','lock')),office_fastlane.native_control(db,request_id):
        plan=json.loads(path.read_text('utf-8')) if path.exists() else dict(request_id=request_id,operation_id=operation_id,
            signature=signature,state='preparing',selection=args)
        if plan['signature']!=signature:raise ValueError('이미 준비한 차수·원본·수신자를 바꿀 수 없어요.')
        def save():plan['timings']=runtime.metrics();sender._save(path,plan)
        if plan['state']=='completed':
            if not plan.get('admin_finish'):
                plan['admin_finish']=admin.finish(boundary['admin_request_id'],plan['admin_space_id'],path.parent/(operation_id+'-admin'));save()
            return plan
        try:
            if not plan.get('admin_plan'):
                root,_=brand_status._config();planned=ops._guard(root/'작업용파일_전달예정')
                original=ops._guard(Path(args['path']),source=True)
                if not original.is_relative_to(planned) or original.suffix.casefold() not in {'.xlsx','.xls','.csv'}:
                    raise ValueError('기존 전달예정 폴더의 원본 엑셀만 배정할 수 있어요. 이미지는 전달하지 않습니다.')
                if not re.fullmatch('[a-f0-9]{64}',args['sha256']) or sender._file_digest(original)!=args['sha256']:
                    raise ValueError('선택한 원본 내용이 달라요.')
                samples=admin.observe(request_id,operation_id,plan,save)
                matches=[row for row in samples if row['id']==args['sample_id']]
                if len(matches)!=1:raise ValueError('선택한 관리자 차수를 찾지 못했어요.')
                row=matches[0]
                if row.get('sample_group')!='in_progress' or row.get('registration_status') not in {None,'','대기중'} or any(row.get(k) for k in ('worker','start_date','end_date')):
                    raise ValueError('이미 시작했거나 담당자가 있는 차수는 배정하지 않습니다.')
                if len(admin.normal(row.get('supplier_name'))) < 2 or admin.normal(row['supplier_name']) not in admin.normal(original.name):
                    raise ValueError('선택한 차수의 브랜드와 엑셀 파일명이 일치하지 않아요.')
                day=dt.datetime.now(admin.TZ).date().isoformat()
                identity={k:row[k] for k in ('supplier_name','warehouse_arrival_date','sample_group')}
                label=str(row.get('memo') or '').strip()
                display=row['supplier_name']
                if label and '\n' not in label and len(label)<=40 and admin.normal(label) in admin.normal(original.name):
                    identity['memo_label']=label;display=label+'('+row['supplier_name']+')'
                prefix='추가 배정 작업은' if re.search(r'다음\s*것도',boundary['goal']) else '다음 작업은'
                plan['text']=f"{prefix} {display}입니다. 검은관리자 우선순위와 예정파일을 대조한 작업용 엑셀입니다. 해당 파일로 작업 진행 부탁드립니다. 이미지는 별도로 전달하지 않았습니다."
                plan['admin_plan']=dict(event_id=operation_id+':assigned',batch_id='sample-'+str(row['id']),status='진행중',
                    worker=args['recipient'],start_date=day,remarks=day+' '+args['recipient']+' 작업용 엑셀·작업지시 전달 확인.',
                    targets=[dict(id=row['id'],tab=row['tab'],identity=identity,
                                  expected={k:row.get(k) for k in admin.FIELDS})])
                delivered=ops._guard(Path(nateon.config()['delivered_root']))
                relative=original.relative_to(planned)
                parent=delivered
                actions=[];parent_action=None
                for part in relative.parts[:-1]:
                    child=parent/part
                    if parent_action is None and child.is_dir():parent=child;continue
                    ident='parent-'+str(len(actions))
                    actions.append(dict(op='mkdir',id=ident,name=ops._name(part),
                        **({'parent_action':parent_action} if parent_action else {'parent':ops.observe(parent)})))
                    parent_action=ident;parent=child
                actions.append(dict(op='move',source=ops.observe(original),
                    **({'parent_action':parent_action} if parent_action else {'parent':ops.observe(parent)})))
                plan['filing_actions']=actions;save()
            if plan.get('delivery',{}).get('state')!='sent':
                authorize()
                if not plan.get('batch_prepared'):
                    batch.prepare(operation_id,[dict(key='next-priority',recipient=args['recipient'],
                        files=[dict(path=args['path'],sha256=args['sha256'])],text=plan['text'])],db=db,root_request_id=request_id)
                    plan['batch_prepared']=True;save()
                plan['delivery']=batch.run(operation_id,db=db);save()
                if plan['delivery']['state']!='sent':plan['state']='awaiting_confirmation';save();return plan
            authorize()
            if not plan.get('filed_path'):
                filing_id=batch._item_id(operation_id,'assignment','filing')
                result=office_fastlane.run_files(db,plan['filing_actions'],'다음 작업 전달완료 정리',filing_id,root_request_id=request_id)
                plan['filing']=result;save()
                if result['state']!='completed':plan['state']='filing_pending';save();return plan
                job=ops.load(db,result['job_id'])
                actual=next(a['destination'] for a in job['actions'] if a['op']=='move')
                if sender._file_digest(Path(actual))!=args['sha256']:raise ValueError('전달완료 파일 내용이 달라요.')
                plan['filed_path']=actual;save()
            authorize()
            plan['admin_result']=brand_admin_sync.run([plan['admin_plan']],space_id=plan['admin_space_id'],finish=False,request_id=boundary['admin_request_id'])
            if {item.get('sample_id') for item in plan['admin_result']['items']}!={args['sample_id']} or not all(item['state'] in {'verified','unchanged'} for item in plan['admin_result']['items']):
                plan['state']='admin_needs_reconciliation';save();return plan
            plan['state']='completed';plan.pop('error',None);save()
            plan['admin_finish']=admin.finish(boundary['admin_request_id'],plan['admin_space_id'],path.parent/(operation_id+'-admin'));save()
            return plan
        except task_control.Stopped:plan['state']='stopped';save();raise
        except Exception as error:
            detail=getattr(error,'result',{})
            if detail.get('space_id'):plan['admin_space_id']=detail['space_id']
            plan['state']='needs_login' if detail.get('needs_login') else 'needs_reconciliation'
            plan['error']=str(error)[:400] if isinstance(error,ValueError) else type(error).__name__;save();return plan


def registered(db,request_id,args):
    from messenger_attachments import _runtime
    import task_control
    task_control.checkpoint()
    result=subprocess.run([str(_runtime()),'-X','utf8',str(Path(__file__).resolve())],
        input=json.dumps(dict(db=str(Path(db).resolve()),request_id=request_id,args=args),ensure_ascii=False),
        text=True,encoding='utf-8',capture_output=True,timeout=1800,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('배정 실행이 중단됐어요. 기존 발신 기록을 보존했습니다.')
    value=json.loads(result.stdout)
    if value.get('stopped'):raise task_control.Stopped()
    if value.get('error'):raise ValueError(value['error'])
    return value['data']


if __name__=='__main__':
    import task_control
    try:
        value=json.load(sys.stdin);response=dict(data=run(value['db'],value['request_id'],value['args']))
    except task_control.Stopped:response=dict(stopped=True)
    except Exception as error:response=dict(error=str(error) if isinstance(error,ValueError) else '배정 실행이 중단됐어요.')
    print(json.dumps(response,ensure_ascii=False))

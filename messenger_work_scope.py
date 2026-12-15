"""Bind one code operation to the actual root request and latest task message."""
import hashlib
import json
import re
import uuid


def _numbered(goal):
    # Explicit three-step completion -> next assignment -> manual images request.
    # Full matching retains every clause; arbitrary trailing directions stop it.
    pattern=(r'1\.\s*(?P<person>[가-힣]{2,10})에게\s*완료파일이\s*도착했으니\s*파일정리하고,\s*'
             r'단톡방에\s*올리고,\s*검은ㄹ?관리자\s*상태업데이트\s*'
             r'2\.\s*검은관리자에서\s*다음\s*우선순위\s*브랜드\s*목록\s*찾아서\s*예정폴더에\s*'
             r'엑셀파일,\s*이미지파일\s*있는지\s*확인\s*후에\s*엑셀파일\s*전달\.\s*'
             r'3\.\s*이미지\s*파일\s*있으면\s*폴더\s*경로\s*나한테\s*줘\.\s*'
             r'이미지\s*파일은\s*내가\s*직접\s*전달(?:할|핡)게')
    found=re.fullmatch(pattern,goal.strip())
    if not found:return None
    person=found['person']
    return dict(completion=f'{person}에게 작업완료파일 도착했어. 일단 그거 파일정리하고 네이트온 단체방에 전달하고 검은관리자 상태 업데이트까지 해놔',
                assignment=f'검은관리자에서 우선순위 브랜드 찾아서 {person}에게 전달해')


def current(request_id,*,phase=None):
    import office_current_task
    boundary=office_current_task.require_current(request_id)
    followups=boundary.get('followups') or []
    messages=[(index,row) for index,row in enumerate(followups) if row.get('kind')=='message']
    index=-1
    goal=boundary['user_message']
    operation_id=request_id
    if messages:
        index,latest=messages[-1]
        if latest.get('state')!='applied' or not re.fullmatch('[a-f0-9]{32}',latest.get('id','')):
            raise ValueError('현재 적용된 추가 지시를 확인해 주세요.')
        goal=latest['message']
        operation_id=uuid.uuid5(uuid.NAMESPACE_URL,request_id+':followup:'+latest['id']).hex
    # A login answer is not a new send authorization. Only keep the original
    # unchanged task when the answer unambiguously concerns signing in.
    for answer in followups[index+1:]:
        if answer.get('kind')!='question_answer':continue
        text=answer.get('message','')
        if (re.search(r'취소|중지|대신|말고|보내|전달|수신자|파일|변경|하지',text)
                or not re.search(r'로그인\s*(?:완료|했)|접속\s*완료|해놨|했어|했는데|^완료[.!\s]*$',text)):
            raise ValueError('추가 답변의 작업 변경 여부를 먼저 해석해야 해요.')
    value={key:boundary.get(key) for key in ('source','thread_id','user_message','followups','input_revision','followup_input_id')}
    signature=hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    admin_request_id=operation_id
    parts=_numbered(goal)
    phase_ids={key:uuid.uuid5(uuid.NAMESPACE_URL,operation_id+':phase:'+key).hex for key in parts} if parts else {}
    allowed=[operation_id,*phase_ids.values()]
    if parts and phase is not None:
        if phase not in parts:raise ValueError('현재 복합 지시의 단계를 확인해 주세요.')
        goal=parts[phase];operation_id=phase_ids[phase]
    return dict(request_id=request_id,operation_id=operation_id,goal=goal,signature=signature,boundary=boundary,
                operation_ids=allowed,admin_request_id=admin_request_id,phase=phase if parts else None,phases=phase_ids)


def require(request_id,operation_id,signature):
    value=current(request_id)
    if operation_id not in value['operation_ids'] or value['signature']!=signature:
        raise ValueError('현재 지시가 바뀌어 다음 단계를 중단했어요. 성공한 발신은 반복하지 않습니다.')
    return value

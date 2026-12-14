"""Bind one code operation to the actual root request and latest task message."""
import hashlib
import json
import re
import uuid


def current(request_id):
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
    return dict(request_id=request_id,operation_id=operation_id,goal=goal,signature=signature,boundary=boundary)


def require(request_id,operation_id,signature):
    value=current(request_id)
    if value['operation_id']!=operation_id or value['signature']!=signature:
        raise ValueError('현재 지시가 바뀌어 다음 단계를 중단했어요. 성공한 발신은 반복하지 않습니다.')
    return value

"""Read-only source collection for the local report writer. No messaging or model calls."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json
import math
import re
import sqlite3
import threading
from urllib.parse import urlsplit

import team_desk as desk
import team_reports
import design_team

DB = desk.STORE / 'sources.sqlite3'
PEOPLE = dict(design_team.MEMBERS)
LOCK = threading.Lock()


def office():
    return sqlite3.connect((desk.ROOT/'office.db').as_uri()+'?mode=ro', uri=True, timeout=3)


def dates(start, end):
    first, last = map(date.fromisoformat,(start,end))
    span = (last-first).days
    if not 0 <= span <= 365 or last > date.fromisoformat(desk.now()[:10]):
        raise ValueError('오늘까지 최대 366일 범위를 선택하세요.')
    return [(first+timedelta(days=i)).isoformat() for i in range(span+1)]


def cache():
    c = sqlite3.connect(DB,timeout=10)
    c.execute('CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, at TEXT, body TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS documents(task TEXT, source TEXT, locator TEXT, day TEXT, at TEXT, body TEXT, PRIMARY KEY(task,source,locator))')
    return c


def reduce_report(v):
    return {k:v.get(k) for k in ('members','memberTotals','kpis')}


def period(days):
    saved = {}
    with closing(cache()) as c:
        for day,at,body in c.execute('SELECT day,at,body FROM daily WHERE day BETWEEN ? AND ?',(days[0],days[-1])):
            saved[day]=(at,json.loads(body))
    with desk.connection() as c:
        for key,at,body in c.execute('SELECT key,at,body FROM snapshots WHERE key BETWEEN ? AND ?',('design:'+days[0],'design:'+days[-1])):
            day=key[7:]
            if at>saved.get(day,('',))[0]:
                saved[day]=(at,reduce_report(json.loads(body)))
    return saved


def collect(start,end,force=False):
    days=dates(start,end)
    if not LOCK.acquire(blocking=False):
        raise ValueError('다른 조회가 진행 중입니다. 저장된 자료를 먼저 확인하세요.')
    try:
        prev=period(days)
        todo=[day for day in days if force or day not in prev or prev[day][0][:10]<=day]
        def read(day):
            try:
                report=desk.design_read(day)
                if report and isinstance(report.get('memberTotals'),list):
                    return day,reduce_report(report)
            except Exception:
                pass
            return day,None
        failed=[]
        with ThreadPoolExecutor(4) as pool, closing(cache()) as c:
            for day,item in pool.map(read,todo):
                if item is None:
                    failed.append(day)
                else:
                    with c:
                        c.execute('INSERT OR REPLACE INTO daily VALUES(?,?,?)',(day,desk.now(),desk.dump(item)))
        return dict(fetched=len(todo)-len(failed),reused=len(days)-len(todo),failed=failed)
    finally:
        LOCK.release()

SOURCE_TYPES = ('주간회의록','Google Drive','Google Sheets','Gmail','업무 노트','검은관리자','업무 자료')
KINDS = ('실적','계산값','추정치','목표','지시','기보고','참고')


def attach(task, records):
    """Save selected, already-read excerpts, scoped to one case. Never fetch user URLs."""
    with desk.connection() as c:
        if not any(x['id']==task for x in team_reports.cases(c)):
            raise ValueError('보고서 ID를 확인하세요.')
    if not isinstance(records,list) or not 1 <= len(records) <= 150:
        raise ValueError('자료는 한 번에 1~150건까지 가능합니다.')
    count=0
    with closing(cache()) as c, c:
        for item in records:
            source=item['source']
            label=item['locator'].strip()
            day=date.fromisoformat(item['day']).isoformat()
            text=item['text'].strip()
            url=item.get('url','')
            kind=item.get('kind','참고')
            if (source not in SOURCE_TYPES or kind not in KINDS or not 1<=len(label)<=300
                    or not 1<=len(text)<=14000 or len(url)>1200 or (url and
                    (urlsplit(url).scheme!='https' or urlsplit(url).hostname not in
                     ('docs.google.com','drive.google.com','mail.google.com','product.bbnn.kr','song.bbnn.kr')))):
                raise ValueError('출처, 자료 위치, 구분, 원문 및 링크를 확인하세요.')
            body=desk.dump(dict(text=text,url=url,kind=kind))
            count+=c.execute("""INSERT INTO documents VALUES(?,?,?,?,?,?)
                ON CONFLICT(task,source,locator) DO UPDATE SET day=excluded.day, at=excluded.at, body=excluded.body
                WHERE documents.body!=excluded.body OR documents.day!=excluded.day""",
                (task,source,label,day,desk.now(),body)).rowcount
    return count


def config(task):
    today=date.fromisoformat(desk.now()[:10])
    params=dict(start=(today-timedelta(days=29)).isoformat(),end=today.isoformat(),person='',terms='',groups=[])
    with closing(cache()) as c:
        c.execute('CREATE TABLE IF NOT EXISTS filters(task TEXT PRIMARY KEY, body TEXT)')
        row=c.execute('SELECT body FROM filters WHERE task=?',(task,)).fetchone()
        if row:
            params.update(json.loads(row[0]))
    return params


def configure(task,params):
    dates(params['start'],params['end'])
    groups=params.get('groups',[])
    if params.get('person') not in ('',*PEOPLE.values()) or len(groups)>12 or len(desk.dump(params))>4000:
        raise ValueError('집계 대상을 확인하세요.')
    labels=set()
    for g in groups:
        if not g['name'] or not g['keywords'] or g['name'] in labels or not words(g['keywords']):
            raise ValueError('분류 이름과 검색어를 확인하세요. 같은 이름은 한 번만 사용하세요.')
        labels.add(g['name'])
    config(task)
    with closing(cache()) as c, c:
        c.execute('INSERT OR REPLACE INTO filters VALUES(?,?)',(task,desk.dump(params)))


def words(s):
    return list(dict.fromkeys(x.lower() for x in re.findall(r'[가-힣a-zA-Z0-9]{2,}',s)
                          if x not in ('관련','보고','작성','검토','보고서','실행계획','확인','업무','대한','사항','내용','진행','기준','추가','현재','기존','이번')))[:24]


def fact(source,loc,text,day,kind='참고',formula='',url='',**fields):
    f=dict(source=source,loc=loc,text=text,day=day,kind=kind,formula=formula,url=url,**fields)
    f['id']=hashlib.sha256(desk.dump(f).encode()).hexdigest()[:24]
    return f


def num(x):
    return f'{x:,.2f}'.rstrip('0').rstrip('.')


def aggregate(saved,params):
    start,end=params['start'],params['end']
    groups=[(g['name'],words(g['keywords'])) for g in params['groups']]
    person=params['person']
    team,people,details,errors=[],{},[],[]
    for day,(_,v) in sorted(saved.items()):
        totals={i['memberId']:i.get('count') for i in v['memberTotals']}
        def valid(x):
            return type(x) in (float,int) and math.isfinite(x) and x>=0
        count=(v.get('kpis') or {}).get('detailPages')
        if not valid(count) or not all(valid(x) for x in totals.values()) or abs(count-sum(totals.values()))>.001:
            errors.append(day+' 팀 합계 불일치 또는 누락')
            continue
        active=False
        for member in v['members']:
            mid=member['memberId']
            name=PEOPLE.get(mid,mid)
            lines=[z['text'].strip() for z in member['items'] if z.get('text','').strip()]
            value=totals.get(mid)
            if value is None:
                if lines: errors.append(day+' '+name+' 수량 없음')
                continue
            if not lines and not value:
                continue
            active=True
            if not value and all(re.match(r'^(휴가|연차|공휴일|휴무|병가)',l) for l in lines):
                continue
            people.setdefault(name,[]).append((day,value))
            if person and name!=person:
                continue
            parsed=0
            for line in lines:
                if not line.startswith('상세페이지'):
                    continue
                for raw,n in re.findall(r'(.+?)\((\d+(?:\.\d+)?)\)',line.partition(' - ')[2]):
                    brand=raw.strip(', ')
                    matched=[label for label,keys in groups if any(k in brand.lower() for k in keys)]
                    label=matched[0] if len(matched)==1 else ('중복 분류' if matched else '미분류')
                    parsed+=float(n)
                    details.append([day,name,brand,float(n),label])
            if abs(parsed-value)>.001:
                errors.append(f'{day} {name} 세부 {num(parsed)} / 합계 {num(value)}')
        if active:
            team.append((day,count))
        elif count:
            errors.append(day+' 개인 내역 없음')
    hits=[]
    span=start+' ~ '+end
    def metric(label,body,formula,kind='계산값'):
        hits.append(fact('일일업무보고서',label,body,span,kind,formula))
    if team:
        total=sum(x for _,x in team)
        n=len(team)
        metric('웹디자인팀 · 상세페이지',f'업무 기록 {n}일간 상세페이지 합계 {num(total)}개, 기록일 평균 {total/n:.1f}개입니다.',
               f'{num(total)}개 ÷ {n}일 = {total/n:.2f}개/일')
    for name,series in people.items():
        if person and person!=name:
            continue
        n=len(series)
        total=sum(v for _,v in series)
        metric(name+' · 상세페이지',f'{name} 업무 기록 {n}일간 전체 상세페이지 합계 {num(total)}개입니다.',
               f'{num(total)}개 ÷ {n}일 = {total/n:.2f}개/일')
    by=Counter()
    excluded=0
    for day,name,brand,n,label in details:
        by[label]+=n
    n=len(people.get(person,[]) if person else team)
    if n and groups:
        for label,keys in groups:
            if label in by:
                metric((person or '팀')+' · '+label, f'{label} 합계 {num(by[label])}개입니다.',
                       ' + '.join(f'{k} {num(v)}' for k,v in brand_sums(details,label).items()))
        if by.get('중복 분류'):
            errors.append('여러 그룹에 걸친 항목은 그룹별 합산에서 제외했습니다.')
        total=sum(by[g['name']] for g in params['groups'] if g.get('include',True))
        excluded=sum(by.values())-total
        if total:
            metric((person or '팀')+' · 선택 그룹',f'선택 그룹은 {num(total)}개입니다. 제외·미분류는 {num(excluded)}개입니다.',
                   ' + '.join(num(by[g['name']]) for g in params['groups'] if g.get('include',True))+' = '+num(total))
            metric((person or '팀')+' · 월 환산',f'선택 그룹의 20일 기준 예상 물량은 월 약 {total*20/n:.0f}개입니다.',
                   f'{num(total)}개 ÷ {n}일 × 20일 = {total*20/n:.2f}개','추정치')
    for f in hits:
        if '선택 그룹' in f['loc'] or '환산' in f['loc']:
            f['formula']+=' · 포함 '+', '.join(g['name'] for g in params['groups'] if g.get('include',True))
            if excluded:
                included={g['name'] for g in params['groups'] if g.get('include',True)}
                f['formula']+=' · 제외 '+', '.join(k+' '+num(v) for k,v in by.items() if k not in included)
            f['id']=hashlib.sha256(desk.dump([f,params['groups']]).encode()).hexdigest()[:24]
    return hits,errors,details,team,people


def brand_sums(details,group):
    out=Counter()
    for day,name,brand,v,k in details:
        if k==group:
            out[brand]+=v
    return out


def metrics(record):
    """Only derive the register ratio for explicitly labelled, same-cell counts."""
    text=record['text']
    made=re.search(r'만든 영상\s*(?:[\d,]+개\s*→\s*)?([\d,]+)개',text)
    registered=re.search(r'등록완료\s*(?:[\d,]+건\s*→\s*)?([\d,]+)건',text)
    if not made or not registered or len(re.findall(r'만든 영상\s*\d',text))!=1 or len(re.findall(r'등록완료\s*\d',text))!=1:
        return []
    total,used=[int(m[1].replace(',','')) for m in (made,registered)]
    if not 0<=used<=total or not total:
        return []
    return [fact(record['source'],record['loc'],
             f'영상 {total:,}개 생성 중 {used:,}건 등록으로 등록률은 {used/total:.1%}입니다. 생성과 등록의 차이는 {total-used:,}건입니다.',
             record['day'],'계산값',f'{used:,} ÷ {total:,} × 100 = {used/total:.1%} · {total:,} − {used:,} = {total-used:,}',
             record['url'],excerpt=text)]


def related(c,task):
    import report_writer
    seen=set()
    for item in team_reports.cases(c):
        if item['id']==task or not item.get('final'):
            continue
        t=desk.detail(c,item['id'])
        name,data=report_writer.source_file(c,t)
        sha=hashlib.sha256(data).hexdigest()
        if not data or sha in seen:
            continue
        seen.add(sha)
        refs,warning=report_writer.extracts(name,data)
        when=next((h['at'][:10] for h in t['history'] if h.get('author')==team_reports.FINAL and h.get('fileId')),'')
        yield name,when,refs,warning

def operational(start,end,rooms):
    from datetime import datetime
    first=datetime.fromisoformat(start).replace(tzinfo=desk.TZ).timestamp()
    last=datetime.fromisoformat(end).replace(tzinfo=desk.TZ).timestamp()+86400
    with closing(office()) as c:
        for app,title,body,stamp,ident,sender in c.execute("""
          SELECT r.source,r.title,m.body,m.posted,m.id,m.sender FROM notification_room_messages m
          JOIN notification_rooms r ON r.id=m.room_id
          WHERE r.source IN ('네이트온','Hanbiro Talk') AND m.posted>=? AND m.posted<?
          ORDER BY m.posted DESC""",(first,last)):
            if title not in rooms or not body or re.search(r'인증번호|비밀번호|로그인 코드|일회용|OTP',body,re.I):
                continue
            when=datetime.fromtimestamp(stamp,desk.TZ).strftime('%Y-%m-%d %H:%M')
            yield fact('한비로' if app=='Hanbiro Talk' else app,title+' · '+(sender or '대화')+' #'+str(ident)[-6:],
                       body,when,'참고')
        for day,name,person,kind,ident in c.execute("""SELECT day,title,person,kind,id FROM work_log_events
            WHERE day BETWEEN ? AND ? AND kind IN ('sent','received','move','folder')
            ORDER BY at DESC""",(start,end)):
            if name:
                label={'sent':'발송','received':'수신','move':'이동','folder':'폴더'}[kind]
                yield fact('작업 파일',label+' '+(person or '')+' #'+str(ident)[-8:],name,day)
    # Local read-back receipts only. Do not run the admin sync worker (it writes).
    root=desk.ROOT/'local_backups/brand-status'
    for path in sorted(root.glob('sample-admin-runs/*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True):
        stamp=path.stat().st_mtime
        if not first<=stamp<last:
            continue
        try:
            events=json.loads(path.read_text('utf-8-sig')).get('items',[])
        except (ValueError,OSError):
            continue
        for item in events:
            if item.get('state')!='verified' or not isinstance(item.get('values'),dict):
                continue
            value=item['values']
            body=' · '.join(str(value.get(k) or '') for k in ('registration_status','worker','start_date','end_date'))
            yield fact('검은관리자','확인 영수증 · 샘플 '+str(item.get('sample_id')),body,
                       datetime.fromtimestamp(stamp,desk.TZ).strftime('%Y-%m-%d %H:%M'),'실적')


def company(c,start,end):
    for key,at,body in c.execute("SELECT key,at,body FROM snapshots WHERE key IN ('orders','budget')"):
        data=json.loads(body)
        if key=='orders':
            for w in data['windows']:
                r,v=w['curRange'],w['current']
                if start<=r['to']<=end:
                    label=f"{r['from']} ~ {r['to']} {r.get('asOf','')}"
                    yield fact('전사 통계','업무총괄 매출 · '+label,
                               f"전사 매출 {v['sales']:,}원 · 주문 {v['orders']:,}건 · 가입 {v['signups']:,}건 · 방문 {v['visits']:,}건",at[:16],'실적')
        elif isinstance(data,list):
            for b in data:
                if start[:7]<=b['month']<=end[:7] and isinstance(b.get('total'),(float,int)):
                    yield fact('전사 통계','업무총괄 지출 · '+b['month'],f"전사 지출 합계 {b['total']:,}원",at[:16],'실적')
    for key,raw in c.execute("SELECT id,raw FROM tasks WHERE source='업무총괄' AND missing=0"):
        v=json.loads(raw)
        dt=(v.get('updated_at') or v.get('ordered_at') or '')[:10]
        if start<=dt<=end:
            info=v.get('info') or {}
            body=' '.join(str(x or '') for x in [v.get('title'),v.get('assignee_name'),info.get('summary'),info.get('detail'),info.get('plan')])
            yield fact('업무총괄',key,body,dt,'지시')


def research(task,options=None,refresh=False,remember=False):
    with desk.connection() as c:
        if not any(x['id']==task for x in team_reports.cases(c)):
            raise ValueError('등록된 보고서를 선택하세요.')
        t=desk.detail(c,task)
    params=config(task)
    if options:
        params.update({k:options[k] for k in params if k in options})
    start,end=params['start'],params['end']
    days=dates(start,end)
    if remember:
        configure(task,params)
    summary=collect(start,end,force=refresh=='all') if refresh else {}
    saved=period(days)
    missing=[d for d in days if d not in saved]
    hits,errors,items,team,people=aggregate(saved,params)
    if missing or errors or summary.get('failed'):
        for h in hits:
            h['partial']=True
    keys=words(params['terms'] or t['title'])
    matches={}
    counts=Counter()
    seen=set()
    def consider(f,always=False):
        raw=f['text']
        normalized=(raw if f['source'] in ('네이트온','한비로') else f['loc']+' '+raw).lower()
        matched=[k for k in keys if k in normalized]
        if not matched and not always:
            return
        if f['source'] in ('네이트온','한비로') and matched and all(k in PEOPLE.values() for k in matched):
            return
        # Preserve actual source, do not count repeated message captures as additional evidence.
        ident=(f['source'],f['day'][:10],raw) if f['source'] in ('한비로','네이트온') else f['id']
        if ident in seen:
            return
        seen.add(ident)
        if len(raw)>950:
            pos=min((raw.lower().find(k) for k in matched if k in raw.lower()),default=0)
            left=max(0,pos-160)
            f['text']=('…' if left else '')+raw[left:left+930]+('…' if left+930<len(raw) else '')
        counts[f['source']]+=1
        matches.setdefault(f['source'],[]).append((len(matched),f))
    with closing(cache()) as c:
        rows=c.execute('SELECT source,locator,day,body,at FROM documents WHERE task=? AND day BETWEEN ? AND ? ORDER BY day DESC',(task,start,end))
        for source,label,day,body,at in rows:
            v=json.loads(body)
            f=fact(source,label,v['text'],day,v['kind'],url=v.get('url',''))
            hits.extend(metrics(f))
            consider(f,True)
    rooms={'웹디자인팀','마케팅팀','상품관리팀'}
    info=t['raw'].get('info') or {}
    sender=re.fullmatch(r'(?:네이트온|한비로)\s*·\s*([가-힣]{2,5})',str(info.get('from','')))
    if sender:
        rooms.add(sender[1])
    for person in [*PEOPLE.values(),params['person']]:
        if person and (person in t['title'] or person in keys):
            rooms.add(person)
    try:
        for f in operational(start,end,rooms):
            consider(f)
    except (sqlite3.Error,OSError):
        errors.append('오피스 메신저·파일·검은관리자 이력 일부 조회 실패')
    with desk.connection() as c:
        for f in company(c,start,end):
            consider(f, f['source']=='전사 통계')
        for name,day,refs,warning in related(c,task):
            if re.search('퇴사|인사평가|연봉|급여',name) and not any(k in name.lower() for k in keys):
                continue
            for ref in refs:
                text=ref['text']
                if any(k in (name+' '+text).lower() for k in keys if len(k)>=3) or sum(k in text.lower() for k in keys)>=2:
                    consider(fact('과거 제출본',name+' · '+ref['loc'],text,day,'기보고'))
            if warning:
                errors.append('일부 과거 제출본의 전체 원문을 추출하지 못했습니다.')
    for day,(_,v) in saved.items():
        for m in v['members']:
            name=PEOPLE.get(m['memberId'],m['memberId'])
            if params['person'] and params['person']!=name:
                continue
            for entry in m['items']:
                if entry.get('text'):
                    consider(fact('일일 원문',name,entry['text'],day))
    for group in matches.values():
        group.sort(key=lambda x:(x[0],x[1]['day']),reverse=True)
        hits.extend(x[1] for x in group[:35])
    return dict(params=params,keys=keys,names=list(PEOPLE.values()),facts=hits,summary=summary,
                missing=missing,errors=list(dict.fromkeys(errors)),coverage=len(saved),days=len(days),
                counts=counts,details=items,dates=team,people=people,rooms=sorted(rooms),
                collected=desk.now(),latest=max((x[0] for x in saved.values()),default=''))


def citation(f):
    return ' · '.join(str(x) for x in [f['kind'],f['source'],f['day'],f['loc'],f.get('formula'),f.get('url')] if x)


def suggestions(case,result):
    """Rank numeric evidence for the request it answers. No automatic use of private text."""
    proposed={}
    for f in result['facts']:
        if f.get('partial') or not f.get('formula') or f['kind'] not in ('계산값','추정치'):
            continue
        best=(0,0)
        for i,row in enumerate(case['draft']['rows']):
            s=row['request']
            score=0
            if f['source']=='주간회의록':
                score=sum(2 for n in re.findall(r'\d{2,}',f['formula']) if n in s)
                if '등록률' in s or '등록 성공률' in s:
                    score+=2
                if '생성' in s and '등록' in s:
                    score+=2
            elif '웹디자인팀 · 상세페이지'==f['loc']:
                if '신상품' in s or '상세페이지' in s:
                    score=3+int('월' in s)+int('목표' in s)
            elif result['params']['person'] and result['params']['person'] in s:
                if re.search('상세|인계|업무량|물량|실적|분배',s):
                    score=4
            elif f['loc'].split(' · ')[0] in s and re.search('상세|실적|물량',s):
                score=3
            if score>best[0]:
                best=score,i
        if best[0]>=3:
            proposed.setdefault(best[1],[]).append(f['id'])
    return proposed


def apply_sources(case,indexes=None,*,result=None):
    """Apply explicitly selected facts to one draft. The caller owns revision-checked save."""
    result=result or research(case['id'])
    if indexes is None:
        indexes=suggestions(case,result)
    facts={x['id']:x for x in result['facts']}
    for i,ids in indexes.items():
        row=case['draft']['rows'][int(i)]
        bag=row.setdefault('evidence',[])
        for key in ids:
            f=facts[key]
            if f.get('partial'):
                raise ValueError('기간 누락 또는 합계 불일치를 먼저 확인하세요.')
            if not any(x.get('id')==key for x in bag):
                bag.append(f)
    return case


if __name__=='__main__':
    import argparse,sys,office_current_task
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['import','read','collect'])
    parser.add_argument('--id',required=True)
    parser.add_argument('--request-id',required=True)
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--terms')
    args=parser.parse_args()
    office_current_task.require_current(args.request_id)
    if args.action=='import':
        print(attach(args.id,json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))))
    else:
        result=research(args.id,{k:getattr(args,k) for k in ['start','end','terms'] if getattr(args,k)},args.action=='collect')
        print(desk.dump({k:v for k,v in result.items() if k not in ('details','people','dates','facts')}))
        for f in result['facts']:
            print(f['id'],citation(f),f['text'][:360])

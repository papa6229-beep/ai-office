"""Local report response desk. Only draft storage is writable here."""
import hashlib
import io
import json
import re
import secrets
import sqlite3
import threading
import zipfile
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import office_security
import team_desk as desk
import team_reports as reports
import report_evidence

PORT = 8776
TOKEN = secrets.token_hex(32)
DB = desk.STORE / 'writer.sqlite3'
KINDS = ('기보고', '보완', '신규', '확인 필요')
TOPICS = [
    ('실행 책임', '담당|책임|인력|주관', '실무자와 최종 책임자는 각각 누구입니까?'),
    ('일정', '일정|기한|완료일|주간|월간|예정일', '첫 적용일과 다음 보고 시점은 언제입니까?'),
    ('비용', '비용|단가|예산|원가|절감|구독료', '실제 지출과 계획 비용을 구분했습니까?'),
    ('비교 근거', '검증|비교|대비|효과|테스트', '비교 대상과 기간, 동일하게 유지할 조건은 무엇입니까?'),
    ('사업 성과', '매출|이익|전환|재구매|신규 고객', '성과에서 비용을 빼고 신규 고객 효과를 구분했습니까?'),
    ('실제 적용', '실제|등록률|활용률|실적|성공률', '목표와 실적의 기준일, 분모와 분자는 무엇입니까?'),
    ('후속 결정', '투자|확대|중단|협의|판단', '어떤 결과가 나오면 확대하거나 중단합니까?'),
]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def clean(s):
    return re.sub(r'[^가-힣a-z0-9]', '', s.lower())


def source_file(c, t):
    for h in t['history']:
        if h.get('author') == reports.FINAL and (h.get('sentName') or
                (h.get('link') and not h.get('fileId') and t['raw'].get('deliveryId'))):
            return '', b''
        if h.get('author') == reports.FINAL and h.get('fileId'):
            f = c.execute('SELECT name,data FROM files WHERE task=? AND id=?',
                          (t['id'], h['fileId'])).fetchone()
            if f:
                return f[0], bytes(f[1])
    return '', b''


def read_blocks(name, data):
    """Use verified pagination only. Without a page map cite the actual section."""
    page_file = desk.STORE / 'writer-index' / (digest(data) + '.json')
    if page_file.exists():
        pages = json.loads(page_file.read_text('utf-8-sig'))
        for i, page in enumerate(pages, 1):
            for s in re.split(r'\r\x07\r\x07|\r(?!\x07)', page):
                yield f'{i}쪽', s.replace('\r\x07', ' · ').replace('\x07', ' ')
    elif name.lower().endswith('.docx'):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.getinfo('word/document.xml').file_size > 16_000_000:
                raise ValueError
            root = ET.fromstring(z.read('word/document.xml'))
        section = ''
        for i, block in enumerate(root.find('{*}body'), 1):
            for row in block.findall('{*}tr') or [block]:
                s = ' · '.join(''.join(t.text or '' for t in p.findall('.//{*}t'))
                               for p in row.iter() if p.tag.endswith('}p'))
                if re.match(r'^\d+(?:-\d+)?\.\s', s) and len(s) < 90:
                    section = s[:45]
                yield (section + f' 문단 {i}').strip(), s
    elif name.lower().endswith('.pdf'):
        from pypdf import PdfReader
        for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
            for text in (page.extract_text() or '').splitlines():
                yield f'{i}쪽', text
    elif name.lower().endswith(('.md', '.txt')):
        for i, s in enumerate(data.decode('utf-8-sig').splitlines(), 1):
            yield f'{i}행', s


@lru_cache(maxsize=3)
def extracts(name, data):
    rows = []
    try:
        for location, s in read_blocks(name, data):
            s = ' '.join(s.split()).strip(' ·')
            if len(s) >= 5:
                for i in range(0, len(s), 560):
                    rows.append(dict(loc=location, text=s[i:i+560]))
                    if len(rows) >= 1800:
                        return rows, '앞부분 1,800개 발췌만 대조했습니다.'
    except Exception:
        return [], '최종본을 읽을 수 없습니다. 파일을 직접 확인하세요.'
    return rows, '' if rows else ('텍스트 추출이 지원되지 않는 파일입니다.' if name else '전달 최종본이 없습니다.')


def parts(text):
    group, pending = '요청 사항', False
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r'^\d{1,2}[.)]\s+', s) and len(s) <= 65 and not re.search(r'(세요|니다|해라|줘라|하라|바람)\.?$',s):
            if pending:
                yield group, group
            group, pending = s, True
        elif not re.fullmatch(r'(.{0,28}피드백입니다|감사합니다|안녕하세요)[.!]?',s):
            item = s.lstrip('-•·* ').strip()
            if item:
                yield group, item
                pending = False
    if pending:
        yield group, group


def grams(s):
    return {s[i:i+2] for i in range(len(s)-1)}


def route(s):
    for pattern, team in [
        ('매체|광고|랜딩|타겟|전환율|마케팅|유입|구매|노출량|매출', '마케팅팀'),
        ('자동화|서버|프로그램|장비|개발|시스템', '기술 지원'),
        ('상품|등록|판매|재고|입고|검수', '상품관리팀'),
        ('제작|영상|촬영|편집|디자인|이미지', '웹디자인팀')]:
        if re.search(pattern, s):
            return team
    return '담당 확인'


def match(text, sources):
    needle = clean(text)
    q = grams(needle)
    matches = []
    for i, (s, g) in enumerate(sources):
        common = len(q & g)
        if len(needle) >= 12 and needle in s:
            return i, '기보고'
        if common >= 4:
            matches.append((common / (len(q) + 0.3 * len(g)), i))
    score, i = max(matches, default=(0, -1))
    if score >= .19:
        return i, '보완'
    return -1, '신규' if sources else '확인 필요'


def response(line):
    rules = [
        ('비용|단가|원가|예산|절감', '견적과 실제 지출을 구분하고, 같은 범위의 수량과 비용을 기준으로 단가를 비교합니다.'),
        ('담당|책임자|일정|예정일|기한', '실무 담당자와 책임자를 구분하고, 확정 일정과 협의 중인 일정을 나눠 관리합니다.'),
        ('비교|성과|효과|전환율|매출', '비교 기간과 대상 범위를 맞추고, 기준값과 적용 후 실적의 차이를 산출합니다.'),
        ('수량|등록|실적|달성', '기준일을 통일하고 목표, 실제 완료량, 잔량을 각각 집계합니다.'),
        ('광고|매체', '매체별 회신을 근거로 집행 가능 여부와 조건, 미확정 사항을 구분합니다.'),
        ('개선|자동화|생산성', '기존 방식과 개선 방식의 처리 시간, 재작업과 최종 완료량을 같은 조건에서 비교합니다.'),
    ]
    proposal = next((v for p,v in rules if re.search(p,line)), '확인된 사실과 결정이 필요한 사항을 구분해 정리합니다.')
    subject = re.sub(r'(해\s*주세요|해주세요|해라|바랍니다|하세요|하도록 하라)[.!]?$','',line).strip()
    return f'검토 항목　{subject}\n검토안　{proposal}'


def analyze(title, text, refs):
    sources = [(s, grams(s)) for s in (clean(r['text']) for r in refs)]
    items = []
    for group, line in list(parts(text)) or [('요청 사항', text)]:
        i, kind = match(line, sources)
        team = route(line)
        if team == '담당 확인':
            team = route(group)
        answer = ''
        if i >= 0:
            r = refs[i]
            answer = f"기존 보고서 {r['loc']}에 다음과 같이 보고했습니다.\n{r['text']}"
        need = '' if kind == '기보고' else line
        if need:
            answer += ('\n' if answer else '') + response(line)
        items.append(dict(group=group, request=line, kind=kind, ref=i, team=team,
                          need=need, answer=answer, verified=False, track='종합보고'))
        if len(items) > 180:
            raise ValueError('요청을 180개 항목 이내로 나눠 주세요.')
    topics = [n for n,p,_ in TOPICS if re.search(p,text)]
    lead = ('요청하신 '+', '.join(topics[:4])+' 관련 검토안을 정리했습니다.' if topics else '요청하신 사항을 항목별로 정리했습니다.')
    return dict(title=title + ' 보완 보고', intro=lead,
                close='다음 보고에서는 확인된 실적과 변경 사항, 협의가 필요한 사안을 중심으로 보고드리겠습니다.',
                rows=items)


def storage():
    c = sqlite3.connect(DB, timeout=5)
    c.row_factory = sqlite3.Row
    c.execute('CREATE TABLE IF NOT EXISTS drafts (task TEXT, key TEXT, rev INTEGER, body TEXT, updated TEXT, PRIMARY KEY(task,key))')
    return c


def inputs(t):
    messages = (t['raw'].get('info') or {}).get('requests') or []
    seen, choices = set(), []
    for item in messages:
        if item.get('side') == 'send':
            continue
        body = (item.get('body') or '').strip()
        if body and body not in seen:
            choices.append(dict(label=item.get('when','')+' · '+body[:40], text=body))
            seen.add(body)
    for h in t['history']:
        if h['kind'] == '보완 요청' and h.get('text') and h['text'] not in seen:
            choices.append(dict(label=h['at']+' · 보완 메모',text=h['text']))
    if t.get('instruction') and t['instruction'] not in seen:
        choices.append(dict(label='업무실 요청',text=t['instruction']))
    return choices


def context(title, instruction):
    ov = desk.overview()
    m = ov['meta']
    facts = []
    for w in (m.get('orders',{}).get('data') or {}).get('windows',[])[:2]:
        r, v = w['curRange'], w['current']
        facts.append(f"전사 {w['label']} ({r['from']} ~ {r['to']} {r.get('asOf','')}) · 매출 {v['sales']:,}원 · 주문 {v['orders']:,}건")
    budget = m.get('budget',{}).get('data') or []
    if budget and isinstance(budget,list):
        b = budget[-1]
        if isinstance(b.get('total'),(float,int)):
            facts.append(f"전사 비용 ({b.get('month','')}) · 합계 {b['total']:,}원")
    keywords = set(re.findall('[가-힣a-zA-Z]{2,}', title+' '+instruction))
    candidates = [(len(keywords & set(re.findall('[가-힣a-zA-Z]{2,}', x['title']))), x)
                  for x in ov['tasks'] if x['priority'] != reports.MARK and not x.get('missing')]
    for n, x in sorted(candidates,key=lambda v:-v[0])[:6]:
        if n:
            facts.append(' · '.join(filter(None,[x['title'], x['team'], x['owner'], x['state'], x['due']])))
    return facts


def load_case(task, instruction='', key=''):
    with desk.connection() as c:
        cases = list(reports.cases(c))
        if not task and cases:
            task = cases[0]['id']
        if not any(x['id'] == task for x in cases):
            raise ValueError('보고서 관리에서 먼저 요청을 등록해 주세요.')
        t = desk.detail(c,task)
        name, data = source_file(c,t)
        if not instruction and not key and (t['raw'].get('reportSource') or
                any(h['kind']=='보완 요청' for h in t['history'])):
            import report_ai
            try:instruction=report_ai.material(c,t)[1]
            except ValueError:pass
    refs, warning = extracts(name,data)
    choices = inputs(t)
    default = next((x['text'] for x in choices if len(x['text'])>=55 or
                    re.search('보고해|보고서|제출|보완해|조사해|정리해', x['text'])), choices[0]['text'] if choices else t['title'])
    instruction = instruction.strip() or default
    if len(instruction)>30000:
        raise ValueError('요청 원문은 3만 자까지 가능합니다.')
    fingerprint = digest(data)
    active = digest((fingerprint+'\n'+instruction).encode())
    with closing(storage()) as db:
        versions = [dict(x) for x in db.execute('SELECT key,updated,rev FROM drafts WHERE task=? ORDER BY updated DESC',(task,))]
        saved = db.execute('SELECT * FROM drafts WHERE task=? AND key=?',(task,key or active)).fetchone()
    if key and not saved:
        raise ValueError('저장한 초안을 찾을 수 없습니다.')
    if saved:
        bundle = json.loads(saved['body'])
        instruction, draft = bundle['text'], bundle['draft']
        if bundle['source'] != fingerprint:
            refs, warning, name = bundle['refs'], '최종본 교체 전의 보관 초안입니다. 기존 근거를 표시합니다.', bundle['name']
            fingerprint = bundle['source']
    else:
        draft = analyze(t['title'],instruction,refs)
    previous = {x['text'] for x in choices if x['label']!='업무실 요청' and len(x['text'])>50} | {instruction}
    checks = [dict(name=n,pattern=p,question=q,count=sum(bool(re.search(p,s)) for s in previous))
              for n,p,q in TOPICS]
    return dict(id=task, title=t['title'],cases=[dict(id=x['id'],title=x['title']) for x in cases],
                versions=versions, key=key or active, rev=saved['rev'] if saved else 0,
                source=fingerprint, name=name, warning=warning, refs=refs, choices=choices, text=instruction,
                draft=draft, checks=sorted(checks,key=lambda x:-x['count']), facts=context(t['title'],instruction),
                plan=t['raw'].get('reportPlan',[]), messages=(t['raw'].get('info') or {}).get('requests',[])[:20])


def save(payload, *, receipt=None):
    task, key, rev, draft = (payload[k] for k in ('id','key','rev','draft'))
    source, text = payload['source'], payload['text']
    if key != digest((source+'\n'+text).encode()) or not text.strip():
        raise ValueError('원문을 다시 대조해 주세요.')
    rows = draft['rows']
    if not isinstance(rows,list) or not 1 <= len(rows) <= 180:
        raise ValueError('항목 수를 확인해 주세요.')
    for field in ('title','intro','close'):
        if not isinstance(draft[field],str):
            raise ValueError('본문 형식을 확인해 주세요.')
    with closing(storage()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT rev,body FROM drafts WHERE task=? AND key=?',(task,key)).fetchone()
        if (old['rev'] if old else 0) != rev:
            raise ValueError('다른 창에서 저장했습니다. 내용을 복사한 뒤 다시 열어 주세요.')
        if old:
            bundle = json.loads(old['body'])
        else:
            initial = load_case(task,text)
            if initial['source'] != source or initial['id'] != task:
                raise ValueError('최종본이 바뀌었습니다. 다시 대조해 주세요.')
            bundle = {k:initial[k] for k in ('text','name','refs','source')}
        for row in rows:
            evidence=row.get('evidence',[])
            if not isinstance(evidence,list) or len(evidence)>30 or any(
                not isinstance(f,dict) or not all(isinstance(f.get(k),str)
                for k in ('id','source','loc','text','kind','formula','day','url')) for f in evidence):
                raise ValueError('항목별 근거는 30건까지 저장할 수 있습니다.')
            if (row['kind'] not in KINDS or not isinstance(row['ref'],int)
                or not -1 <= row['ref'] < len(bundle['refs'])
                or not all(isinstance(row[k],str) for k in ('team','track','need','request','group','answer'))):
                raise ValueError('항목 형식을 확인해 주세요.')
        if old and receipt:
            db.execute('CREATE TABLE IF NOT EXISTS before_ai(task TEXT,key TEXT,rev INTEGER,body TEXT,PRIMARY KEY(task,key,rev))')
            db.execute('INSERT INTO before_ai VALUES (?,?,?,?)',(task,key,rev,old['body']))
        bundle['draft'] = draft
        db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,datetime('now','+9 hours'))",
                   (task,key,rev+1,desk.dump(bundle)))
        if receipt:receipt(db,rev+1)
    return dict(rev=rev+1)


def word(title, text):
    # Plain WordprocessingML with no embedded files, links or macros.
    paragraphs = []
    for line in (title+'\n'+text).splitlines():
        lead = not paragraphs
        heading = lead or line.startswith('■ ')
        size = 36 if lead else 26 if heading else 21
        color = '183F55' if heading else '222B3C'
        label = escape(re.sub(r'[\x00-\x08\x0b-\x1f]', '',line.removeprefix('■ ')))
        paragraphs.append('<w:p><w:pPr>'+('<w:keepNext/>' if heading else '')+
            '<w:spacing w:line="340" w:after="100"/></w:pPr><w:r><w:rPr>'
            '<w:rFonts w:ascii="Calibri" w:eastAsia="맑은 고딕"/>'+('<w:b/>' if heading else '')+
            f'<w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr><w:t xml:space="preserve">{label}</w:t></w:r></w:p>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join(paragraphs)+'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1280" w:bottom="1280" w:left="1280" w:right="1280"/></w:sectPr></w:body></w:document>')
    return buf.getvalue()


class Handler(desk.Handler):
    def do_GET(self):
        if not office_security.local_request(self,allow_home_navigation=True):
            return self.send({},403)
        if self.path == '/session':
            return self.send(dict(token=TOKEN))
        resources = {'/':('html','text/html'),'/writer.css':('css','text/css'),'/writer.js':('js','text/javascript')}
        if self.path not in resources:
            return self.send({},404)
        ext, mime = resources[self.path]
        self.send(Path(__file__).with_suffix('.'+ext).read_bytes(),mime=mime+'; charset=utf-8')

    def do_POST(self):
        if not office_security.local_request(self):
            return self.send({},403)
        try:
            data = json.loads(self.rfile.read(office_security.json_length(self.headers,3*1024**2)))
            if not office_security.action_authorized(data,TOKEN):
                return self.send(dict(error='세션이 변경됐습니다. 초안을 복사한 뒤 다시 열어 주세요.'),403)
            if self.path == '/open':
                return self.send(load_case(data['id'],data.get('text',''),data.get('key','')))
            if self.path == '/evidence':
                out=report_evidence.research(data['id'],data.get('params'),
                    data.get('refresh',False),data.get('remember',False))
                requests=[dict(request=s) for s in data.get('requests',[])[:180] if isinstance(s,str)]
                out['suggestions']=report_evidence.suggestions({'draft':{'rows':requests}},out)
                return self.send(out)
            if self.path == '/save':
                return self.send(save(data))
            if self.path == '/word':
                return self.send(word(data['title'],data['body']),mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document',filename='보고서 초안.docx')
            self.send({},404)
        except ValueError as e:
            self.send(dict(error=str(e)[:180]),400)
        except Exception:
            self.send(dict(error='보고서 처리 중 오류가 발생했습니다. 원문과 입력값을 확인해 주세요.'),500)


def start():
    try:
        srv = desk.DeskServer(('127.0.0.1',PORT),Handler)
    except OSError:
        return
    threading.Thread(target=srv.serve_forever,name='report-writer',daemon=True).start()


if __name__ == '__main__':
    desk.DeskServer(('127.0.0.1',PORT),Handler).serve_forever()

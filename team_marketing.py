"""Read-only Team Desk management review. Editorial notes stay on the local PC."""
import collections
import json
import re


TOPICS = [
    ('이익·수익성', '이익|수익성'),
    ('담당·일정', '담당자|책임자|일정'),
    ('광고비', '광고비'),
    ('신규·첫 구매', '신규|첫 구매|첫구매'),
    ('자동화·시스템', '자동화|시스템|전산'),
    ('대조군·미발송', '대조군|비교군|미발송|통제군'),
]


def review(store, connection, key='', ref=''):
    path = store/'core-review'/'review.json'
    content = json.loads(path.read_text('utf8')) if path.is_file() else {}
    saved = content.get('records', {})
    related = set(content.get('related', []))
    with connection() as c:
        live = {k[1:]: json.loads(raw) for k, raw in c.execute(
            "SELECT id,raw FROM tasks WHERE source='업무총괄' AND missing=0")}
    # Preserve the text used for a dated assessment. The ledger uses the newest
    # team data; reference links always return the exact reviewed round.
    if ref:
        m = re.fullmatch(r'(\d+)([rf])(\d+)', ref)
        if not m or m[1] not in saved:
            raise ValueError
        row = saved[m[1]]
        stage = next((s for s in row['info']['stages'] if s['kind'][0] == m[2]
                      and str(s['round']) == m[3]), None)
        if not stage:
            raise ValueError
        return dict(title=row['title'], stage=stage)
    catalog = {k: t for k, t in live.items() if t['team'] in ('마케팅', '웹디자인', '공동')}
    for k in related:
        if k not in catalog and k in saved:
            catalog[k] = saved[k]
    if key:
        t = catalog[key]
        info = t.get('info') or {}
        return dict(title=t['title'], info={f: info.get(f) for f in ('detail','summary','plan','stages')})
    rows, themes = [], []
    for k, t in catalog.items():
        info = t.get('info') or {}
        stages = info.get('stages') or []
        group = 'related' if k not in live else 'web' if t['team']=='웹디자인' else 'marketing'
        feedback = [s for s in stages if s['kind']=='feedback']
        count = collections.Counter(s['kind'] for s in stages)
        hits = [sum(bool(re.search(rx,s.get('content') or '')) for s in feedback) for _,rx in TOPICS]
        last = max(stages,key=lambda s:s.get('created_at') or '',default={})
        rows.append(dict(id=k,group=group,active=t.get('group')=='ongoing',title=t['title'],
            owner=t.get('assignee_name'),due=t.get('due_at'),reports=count['report'],
            feedback=count['feedback'],hits=hits,kind=last.get('kind'),round=last.get('round'),
            last=last.get('created_at'),preview=re.sub(r'\s+', ' ',last.get('content') or '')[:110],
            changed=k not in saved or t.get('stamp')!=saved[k].get('stamp')))
    rows.sort(key=lambda r:(not r['active'],r['due'] or '9999',r['title']))
    for i,(name,rx) in enumerate(TOPICS):
        matches=[r['hits'][i] for r in rows if r['group']=='marketing' and r['active'] and r['hits'][i]]
        themes.append(dict(name=name,terms=rx.replace('|',' · '),count=sum(matches),tasks=len(matches)))
    return dict(rows=rows,themes=themes,reviewed=content.get('reviewed'),
                marketing=content.get('marketing',[]),web=content.get('web',[]),
                titles={k:t['title'] for k,t in saved.items()})

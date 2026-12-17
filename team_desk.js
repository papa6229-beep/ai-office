'use strict';
const $=id=>document.getElementById(id), view=$('view'), panel=$('panel');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>n==null?'–':Number(n).toLocaleString('ko-KR',{maximumFractionDigits:1});
const stamp=s=>s?s.replace('T',' ').slice(5,16).replace('-','.'):'–';
const names={'jo-hyeonjin':'조현진','lee-seokhwan':'이석환','ahn-yonghoon':'안용훈','jo-hyeyeon':'조혜연'};
const menu=['업무 보드','보고·결과물','팀원별 현황','실적 분석','업데이트'];
const icons=['M3 3h7v8H3zM14 3h7v5h-7zM3 15h7v6H3zM14 12h7v9h-7z','M5 3h10l4 4v14H5zM9 11h6M9 15h6M9 7h2','M15 21v-2a6 5 0 0 0-12 0v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 4q6 4 0 7M17 14q5 1 4 7','M3 20h18M5 16v-5M12 16V4M19 16V8','M4 9a8 8 0 1 1 0 6M4 3v6h6M12 7v6l4 2'];
let B, section=0, team='전체',filter='진행 업무',query='',owner='',focusId='',reportDay='',period=0,metric='sales',timer,chatAnswer='',chatBusy=false,refreshing=false;
const src=k=>B.meta[k]?.data;
const btn=(action,label,id='',cls='')=>`<button type="button" class="${cls}" data-do="${action}" data-id="${esc(id)}">${esc(label)}</button>`;
const option=(items,value)=>items.map(k=>`<option ${k===value?'selected':''}>${esc(k)}</option>`).join('');
const tag=(v,c='')=>`<span class="tag ${c}">${esc(v)}</span>`;
const teamTag=t=>tag(t,t==='마케팅'?'mk':t==='웹디자인'?'wd':'ok');
const empty=s=>`<div class="empty">${esc(s)}</div>`;
const head=(s,t='')=>`<div class="boxhead"><h2>${esc(s)}</h2>${t}</div>`;
const box=(heading,body,action='')=>`<section class="box">${head(heading,action)}<div class="pad">${body}</div></section>`;
const table=(cols,rows)=>`<div class="tableWrap"><table><thead><tr>${cols.map(c=>'<th>'+esc(c)+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
const title=(s,sub,extra='')=>`<div class="title"><div><h1>${esc(s)}</h1><p>${esc(sub)}</p></div>${extra}</div>`;
function tell(msg){
 if(panel.open){panel.querySelector('.formError').textContent=msg;return}
 clearTimeout(timer);$('toast').hidden=false;$('toast').textContent=msg;timer=setTimeout(()=>$('toast').hidden=true,4800);
}
async function api(path,body){
 const res=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:B.token,request_id:crypto.randomUUID().replaceAll('-',''),...body})}:{cache:'no-store'});
 const result=await res.json();if(!res.ok)throw Error(result.error||'자료를 불러오지 못했습니다.');return result
}
async function load(){
 B=await api('/data');
 render();
 if(B.syncing&&!refreshing)setTimeout(()=>{if(!panel.open)load().catch(()=>tell('갱신 상태를 확인하세요.'))},3500);
}
window.addEventListener('focus',()=>{
 if(B&&!panel.open&&!refreshing&&!chatBusy&&document.activeElement?.id!=='search'){
  const scroll=$('list')?.scrollTop||0;
  load().then(()=>{if($('list'))$('list').scrollTop=scroll}).catch(()=>tell('자료를 새로 읽지 못했습니다.'));
 }
});
const find=id=>B.tasks.find(t=>t.id===id);
const people=t=>src('people:'+t)??(t==='웹디자인'?Object.values(names):[]);
const members=()=>[...new Set([...B.teams.slice(0,2).flatMap(people),...B.tasks.flatMap(t=>t.owner.split(',').map(x=>x.trim()))].filter(Boolean))];
const active=t=>!t.missing&&t.state!=='완료';
const waiting=t=>!t.assignedAt&&t.raw.phase==='report'&&t.state==='미배정';
const late=t=>active(t)&&!waiting(t)&&t.due&&t.due<B.today;
const today=t=>active(t)&&!waiting(t)&&t.due===B.today;
const inbox=t=>!t.seen&&t.source!=='직접 등록';
const teamTasks=()=>B.tasks.filter(t=>team==='전체'||t.team===team||t.team==='공동');
const switches=()=>`<div class="switch">${['전체','마케팅','웹디자인'].map(n=>btn('team',n,n,team===n?'on':'')).join('')}</div>`;
const policies={'진행 업무':active,'오늘 보고':today,'기한 지남':late,'미배정':t=>active(t)&&!t.owner,'결과 검토':t=>t.state==='검토 중','변경 미확인':inbox,'피드백 대기':waiting,'담당 진행':t=>t.state==='진행 중','보고 대기':t=>t.state==='보고 대기','보류':t=>t.state==='보류','완료':t=>t.state==='완료','전체 기록':()=>true};
function stage(t){
 const r=t.raw;if(t.missing)return '원본 목록 제외';
 if(t.source!=='업무총괄')return r.status||'자체 업무';
 return r.group==='done'?'원본 완료':r.phase==='report'?`${r.reportRound}차 피드백 대기`:r.phase==='feedback'?`${r.feedbackRound}차 피드백 도착`:r.status;
}
function render(){
 $('nav').innerHTML='<div class="navTitle">실장 업무</div>'+menu.map((s,i)=>`<button class="${section===i?'current':''}" data-do="nav" data-id="${i}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${icons[i]}"/></svg>${s}${i===4?'<b>'+B.tasks.filter(inbox).length+'</b>':''}</button>`).join('');
 $('clock').innerHTML=new Date(B.today+'T12:00:00').toLocaleDateString('ko-KR',{month:'long',day:'numeric',weekday:'long'})+'<small>업무총괄 '+stamp(B.meta.company?.at)+' 갱신</small>';
 $('sync').disabled=refreshing||B.syncing;$('sync').textContent=refreshing||B.syncing?'불러오는 중…':'↻　원본 갱신';
 const issues=Object.values(src('sync')||{}).map(v=>v.error).filter(Boolean);
 if(src('company')?.faults?.length)issues.push('세부 이력 갱신 실패 '+src('company').faults.length+'건');
 if(src('design')?.unavailable?.length)issues.push('보고서 미수신 '+src('design').unavailable.join(', '));
 $('notice').textContent=issues.join(' · ');
 [board,reports,roster,stats,updates][section]();
}
function board(){
 const list=teamTasks();
 const counts=[['오늘 보고','오늘까지 제출'],['기한 지남','피드백 대기 제외'],['미배정','실무 담당 미지정'],['결과 검토','받은 결과물']];
 view.innerHTML=title('업무 보드','업무총괄 지시와 타 부서 요청을 배정하고 결과까지 확인하세요.',switches())+
 `<div class="overview">${counts.map(([k,h],i)=>`<button data-do="filter" data-id="${k}" class="${filter===k?'active':''}"><span>${k}<small>${h}</small></span><strong class="${i===1?'red':i===0?'green':''}">${list.filter(policies[k]).length}</strong></button>`).join('')}</div>
 <div class="filters"><input id="search" type="search" placeholder="업무명, 담당자, 지시 검색" aria-label="업무 검색" value="${esc(query)}"><select aria-label="업무 상태" id="filter">${option(Object.keys(policies),filter)}</select><select id="owner" aria-label="담당자"><option value="">담당자 전체</option>${option(members(),owner)}</select>${btn('clear','초기화','','flat')}<small class="count" id="count"></small></div>
 <div class="split"><div class="box"><div class="listItem heading"><span>팀</span><span>업무명 · 원본 상황</span><span>배정 상태</span><span style="text-align:right">보고 기한</span></div><div class="scroll" id="list"></div></div><div id="spot" class="stack"></div></div>`;
 drawList()
}
function shown(){
 const q=query.trim().toLowerCase();
 const rank=t=>late(t)?0:today(t)?1:waiting(t)?4:t.state==='완료'?5:2;
 return teamTasks().filter(t=>policies[filter](t)&&(!owner||t.owner.split(',').map(s=>s.trim()).includes(owner))&&[t.title,t.owner,t.id,t.preview,t.instruction,t.raw.assignee_name,t.raw.requester].join(' ').toLowerCase().includes(q)).sort((a,b)=>rank(a)-rank(b)||(a.due||'9999').localeCompare(b.due||'9999')||(a.priority||9)-(b.priority||9))
}
function listRow(t){
 const label=today(t)?'오늘':t.due?String(t.due).slice(5).replace('-','.'):'미정';
 return `<button class="listItem ${t.id===focusId?'selected':''}" title="업무 미리보기 · 선택한 업무를 다시 누르면 상세 보기" data-do="focus" data-id="${esc(t.id)}"><span>${teamTag(t.team)}</span><span><b>${inbox(t)?'<i class="dot"></i>':''}${esc(t.title)}</b><small>${esc([t.raw.requester||t.raw.assignee_name||t.source,stage(t)].filter(Boolean).join(' · '))}</small></span><span class="status">${tag(t.state,t.state==='완료'?'ok':t.state==='검토 중'?'warn':'')}<small>${esc(t.owner)}</small></span><span class="end ${late(t)?'red':today(t)?'green':''}">${esc(label)}<small>${late(t)?'기한 지남':waiting(t)?'보고됨':t.priority?esc(t.priority)+'순위':''}</small></span></button>`
}
function drawList(){
 const list=shown();if(!list.some(t=>t.id===focusId))focusId=list[0]?.id||'';
 $('count').textContent=list.length+'건';
 const pos=$('list').scrollTop;
 $('list').innerHTML=list.map(listRow).join('')||empty('조건에 맞는 업무가 없습니다.');
 $('list').scrollTop=pos;
 const t=find(focusId);
 $('spot').innerHTML=(t?`<div class="box spot"><div class="between">${teamTag(t.team)}<small>${esc(t.source)} · ${esc(t.id.slice(0,8))}</small></div><h2>${esc(t.title)}</h2><p>${esc(t.owner||'담당자 미배정')} · ${esc(t.due||'기한 미정')}</p><hr class="rule"><div class="between"><h3>${t.instruction?'내 지시':t.lastKind==='feedback'?'최근 피드백':t.lastKind==='report'?'최근 보고':'요청 내용'}</h3><small>${stamp(t.raw.lastStageAt||t.raw.updated_at)}</small></div><p class="clip topspace">${esc(t.instruction||t.preview||'상세 화면에서 지시를 작성하세요.')}</p>${btn('detail','상세 보기 · 배정하기',t.id,'primary')}${btn('result','결과 등록',t.id,'flat')} ${btn('draft','지시문 작성',t.id,'flat')}</div>`:'')+
 box('팀별 배정 현황',B.teams.slice(0,2).map(k=>{const a=B.tasks.filter(x=>active(x)&&[k,'공동'].includes(x.team)),n=a.filter(t=>t.owner).length;return `<div class="tally"><div class="between"><b>${k}</b><small>배정 ${n} / ${a.length}건</small></div><div class="meter"><i style="width:${100*n/(a.length||1)}%"></i></div></div>`}).join(''),btn('nav','팀원 보기',2,'flat'))
}
function popup(heading,body){
 panel.innerHTML=`<header><h2>${esc(heading)}</h2>${btn('close','닫기','','flat')}</header><div class="body">${body}<p role="alert" class="formError"></p></div>`;
 if(!panel.open)panel.showModal();panel.scrollTop=0
}
function eventHtml(h){
 const diff=h.fields?Object.entries(h.fields).map(([k,v])=>[({owner:'담당',state:'상태',due:'기한',instruction:'지시',start:'시작일',title:'업무명',team:'팀',priority:'순위',assignedAt:'배정 시각'})[k]||k, v].join(' · ')).join('\n'):'';
 return `<article class="timeline"><div class="between"><b>${esc(h.kind)}　${esc(h.author)}</b><small>${stamp(h.at)}</small></div><div class="block">${esc(h.text||diff)}</div>${h.link?`<a href="${esc(h.link)}" rel="noopener noreferrer" target="_blank">결과 링크 ↗</a>　`:''}${h.fileId?`<a href="/file/${esc(h.fileId)}" download>↓ ${esc(h.fileName)}</a>`:''}</article>`
}
function stageHtml(s,i){
 return `<details class="timeline" ${i===0?'open':''}><summary>${esc(s.kind==='feedback'?'피드백':'보고')} ${esc(s.round)}차　${stamp(s.created_at)} · ${esc(s.created_by)}</summary><div class="block">${esc(s.content)}</div></details>`
}
const input=(name,v='',placeholder='',type='text',extra='')=>`<input name="${name}" type="${type}" value="${esc(v)}" placeholder="${esc(placeholder)}" ${extra}>`;
const field=(label,html,full=false)=>`<label class="${full?'full':''}">${label}${html}</label>`;
function form(t){
 return `<form id="assign" class="grid2" data-id="${esc(t.id)}" data-rev="${t.rev||0}">
 ${field('업무명',input('title',t.title,'업무명','text','required maxlength="240"'),true)}
 ${field('담당 팀','<select name="team">'+option(B.teams,t.team)+'</select>')}${field('담당자 · 여러 명은 쉼표로 구분',input('owner',t.owner,'이름을 입력하거나 선택','text','list="owners"')+'<datalist id="owners">'+option(members())+'</datalist>')}
 ${field('시작일',input('start',t.start,'','date'))}${field('보고 기한',input('due',t.due,'','date'))}
 ${field('진행 상태','<select name="state">'+option(B.states,t.state)+'</select>')}${field('우선순위',input('priority',t.priority,'1~5','number','min="1" max="5"'))}
 ${field('지시 내용',`<textarea name="instruction" maxlength="8000" placeholder="필요한 결과물과 보고 방법을 적어주세요.">${esc(t.instruction)}</textarea>`,true)}
 <footer class="full"><small>저장하면 업무실에만 반영됩니다.</small><button class="primary">${t.id?'배정·변경 저장':'업무 등록'}</button></footer></form>`
}
async function detail(id){
 const t=await api('/item?id='+encodeURIComponent(id)),r=t.raw,info=r.info||{}, stages=[...(info.stages||[])].reverse();
 const last=stages[0];
 const context=[info.detail,info.summary,info.plan].filter(Boolean).join('\n\n');
 popup(t.title,`<div class="source"><div class="between wrap"><b>${esc(t.source)} · ${esc(stage(t))}</b>${teamTag(r.team)}</div>
 <p>${esc([r.assignee_name||r.requester, r.ordered_at?'지시일 '+r.ordered_at:'',r.due_at?'원본 기한 '+r.due_at:'',r.basis?'분류 기준 '+r.basis:''].filter(Boolean).join('　'))}</p>
 ${t.title!==r.title?'<p>원본 업무명 · '+esc(r.title)+'</p>':''}
 ${context?'<p class="block">'+esc(context)+'</p>':''}
 ${last?'<hr class="rule"><b>최근 '+(last.kind==='feedback'?'피드백':'보고')+' · '+stamp(last.created_at)+'</b><p class="block">'+esc(last.content)+'</p>':''}
 ${(info.files||[]).map(f=>'<p>원본 첨부 · '+esc(f.original_name)+'</p>').join('')}
 <div class="row detailBtns">${t.source==='직접 등록'?'':`<a href="${t.source==='업무총괄'?'https://song.bbnn.kr/':'https://webdesign-daily-report.vercel.app/'}" target="_blank" rel="noreferrer">원본 열기 ↗</a>`}${t.seen?'':btn('seen','확인 처리',id,'small')}${btn('result','결과·검토 기록',id,'small')}${btn('draft','지시문 작성',id,'small')}</div></div>
 ${form(t)}
 <details ${t.history.length?'open':''}><summary><b>배정 및 결과 이력 · ${t.history.length}</b></summary><div class="history">${t.history.map(h=>h.kind==='원본 변경'?'<p class="timeline">'+stamp(h.at)+' · 원본 변경　'+esc((h.fields||[]).map(k=>({info:'세부 내용',due_at:'기한',assignee_name:'담당자',title:'업무명',status:'상태',phase:'단계',stageCount:'보고 수',lastStageAt:'보고 시각'})[k]).filter(Boolean).join(', '))+'</p>':eventHtml(h)).join('')}</div></details>
 ${stages.length?`<details><summary><b>원본 보고·피드백 전체 · ${stages.length}</b></summary><div class="history">${stages.map(stageHtml).join('')}</div></details>`:''}`);
}
async function result(id){
 const t=await api('/item?id='+encodeURIComponent(id));
 popup('결과·검토 기록',`<h3>${esc(t.title)}</h3><form id="report" data-id="${esc(id)}" data-rev="${t.rev}" class="grid2">
 ${field('기록 종류','<select name="op"><option value="report">결과 보고 → 검토 중</option><option value="revise">보완 요청 → 진행 중</option><option value="approve">검토 완료 → 완료</option><option value="note">메모 · 상태 유지</option></select>')}
 ${field('보고자 또는 검토자',input('author','','이름'))}
 ${field('보고 내용 또는 검토 의견','<textarea name="text" rows="5"></textarea>',true)}
 ${field('결과물 링크',input('link','','https://','url'),true)}
 ${field('파일 첨부 · 최대 25MB','<input name="file" type="file">',true)}
 <footer class="full"><small>팀원에게 자동 발송되지 않습니다.</small>${btn('detail','업무 보기',id)}<button class="primary">기록 저장</button></footer></form>
 <div>${t.history.filter(h=>h.text||h.link||h.fileId).map(eventHtml).join('')}</div>`)
}
function reports(){
 const days=Object.keys(B.meta).filter(k=>k.startsWith('design:')).sort().reverse().map(k=>k.slice(7));
 if(!days.includes(reportDay))reportDay=days.find(k=>src('design:'+k).members.some(m=>m.items.length))||days[0];
 const d=src('design:'+reportDay);
 view.innerHTML=title('보고·결과물','팀원별 일일보고와 업무별 결과물, 검토 이력을 모았습니다.',btn('pick','＋ 결과 등록','','primary'))+
 '<div class="stack">'+box('결과 기록',B.recent.length?B.recent.map(h=>'<div>'+btn('detail',find(h.id)?.title,h.id,'plain')+eventHtml(h)+'</div>').join(''):empty('업무를 선택해 받은 파일이나 링크, 검토 의견을 남기세요.'))+
 (d?box('웹디자인팀 일일보고',`<div class="grid2">${d.members.map(m=>`<section><div class="between"><h3>${esc(names[m.memberId]||m.memberId)}</h3>${tag(m.items.length+'건')}</div>${m.items.length?m.items.map(i=>'<div class="timeline block">'+esc(i.text)+'</div>').join(''):'<p class="sub">등록된 업무 없음</p>'}</section>`).join('')}</div>${d.leadNote?'<details class="topspace"><summary>팀장 보고</summary><div class="block">'+esc(d.leadNote)+'</div></details>':''}`,`<select aria-label="보고서 날짜" id="reportDay">${option(days,reportDay)}</select>`)+
 box('브랜드 진행 현황',table(['브랜드','담당','진행 상태','시작일','완료일'],d.brandTasks.map(r=>[esc(r.brand),esc(r.person),tag(r.status),esc(r.startDate),esc(r.completedDate)])),tag(reportDay+' 기준')):empty('원본 갱신으로 웹디자인 보고서를 불러오세요.'))+'</div>';
}
function roster(){
 view.innerHTML=title('팀원별 현황','담당자별 배정 업무와 기한을 확인하세요. 공동 업무는 담당자별로 집계합니다.')+'<div class="grid2">'+B.teams.slice(0,2).map(k=>{
 const list=[...new Set([...people(k),...B.tasks.filter(t=>t.team===k||t.team==='공동').flatMap(t=>t.owner.split(',').map(a=>a.trim())).filter(Boolean)])];
 return box(k,list.map(n=>{
 const jobs=B.tasks.filter(t=>(t.team===k||t.team==='공동')&&t.owner.split(',').map(a=>a.trim()).includes(n));
 return `<div class="tally"><div class="between"><h3>${esc(n)}</h3><span>${tag('진행 '+jobs.filter(active).length)} ${tag('검토 '+jobs.filter(t=>t.state==='검토 중').length,'warn')} ${tag('완료 '+jobs.filter(t=>t.state==='완료').length,'ok')}</span></div>
 ${jobs.length?jobs.map(t=>'<div class="between topspace">'+btn('detail',t.title,t.id,'plain')+'<small class="'+(late(t)?'red':'')+'">'+esc(t.due||'기한 미정')+'</small></div>').join(''):'<p class="sub">배정한 업무가 없습니다.</p>'}</div>`
 }).join('')||empty('팀원 이름을 등록하면 개인별 현황이 표시됩니다.'),btn('people','명단 편집',k,'small'))
 }).join('')+'</div><div class="topspace">'+box('미배정 업무',B.tasks.filter(policies['미배정']).map(t=>'<div class="between tally">'+btn('detail',t.title,t.id,'plain')+teamTag(t.team)+'</div>').join('')||empty('모든 업무가 배정됐습니다.'))+'</div>';
}
const metrics={visits:'유입',signups:'가입',orders:'주문',sales:'매출',aov:'객단가'};
const unit=k=>({visits:'명',signups:'명',orders:'건',sales:'원',aov:'원'})[k];
const amount=(v,k)=>v==null?'–':fmt(v)+unit(k);
function stats(){
 const data=src('orders'),w=data?.windows[period],y=src('yearly'),series=y?.metrics[metric];
 const change=(v,b)=>{if(v==null||!b)return '비교값 없음';const r=100*(v/b-1);return `<span class="${r<0?'red':'green'}">${r>0?'+':''}${r.toFixed(1)}%</span>`};
 let body='';
 if(w){
 const prev=w.comparisons.find(x=>x.yearsAgo===1);
 body=`<div class="box">${head('바나나몰 실적',`<select id="period" aria-label="비교 기간">${data.windows.map((x,i)=>'<option value="'+i+'" '+(period===i?'selected':'')+'>'+esc(x.label)+'</option>').join('')}</select>`)}
 <div class="statGrid">${Object.entries(metrics).map(([k,n])=>`<div><small>${n}</small><strong class="num">${amount(w.current[k],k)}</strong><small>전년 동기　${change(w.current[k],prev?.metrics[k])}</small></div>`).join('')}</div>
 <div class="pad"><p class="dim">${esc(w.curRange.from)} ~ ${esc(w.curRange.to)} · ${esc(data.asOf)} 기준</p><details class="topspace"><summary>연도별 같은 기간 비교</summary>${table(['비교',...Object.values(metrics)],w.comparisons.map(a=>[esc(a.label),...Object.keys(metrics).map(k=>amount(a.metrics[k],k))]))}</details></div></div>`;
 }
 if(series){
 const ys=series.years.slice(-2), max=Math.max(1,...ys.flatMap(k=>series.data[k]).filter(Number.isFinite));
 body+=box('월별 하루 평균',`<p class="dim">${ys.join('년 · ')}년 순서 · 당월은 전일까지 집계</p><div class="chart">${Array.from({length:12},(_,i)=>'<div>'+ys.map(k=>`<i title="${k}년 ${i+1}월 · ${amount(series.data[k][i],metric)}" style="height:${100*(series.data[k][i]||0)/max}%"></i>`).join('')+'<small>'+(i+1)+'월</small></div>').join('')}</div>`,
 '<select id="metric" aria-label="추이 지표">'+Object.keys(y.metrics).map(k=>'<option value="'+esc(k)+'" '+(k===metric?'selected':'')+'>'+esc(metrics[k])+'</option>').join('')+'</select>')
 }
 view.innerHTML=title('실적 분석','주문 통계는 회사 전체 기준이며, 업무 통계는 이 업무실에 등록된 내용입니다.')+'<div class="stack">'+body+
 box('업무 분포',table(['팀','전체','미배정','검토 중','기한 지남','완료','완료율'],B.teams.map(k=>{const a=B.tasks.filter(t=>t.team===k&&!t.missing), n=a.filter(t=>t.state==='완료').length;return [teamTag(k),a.length,a.filter(policies['미배정']).length,a.filter(policies['결과 검토']).length,a.filter(late).length,n,a.length?Math.round(n*100/a.length)+'%':'–']})))+
 box('웹디자인 최근 실적',table(['날짜','상세페이지','진행 브랜드','완료 브랜드','검수'],Object.keys(B.meta).filter(k=>k.startsWith('design:')).sort().reverse().map(k=>[k.slice(7),...['detailPages','activeBrands','completedBrands','inspections'].map(v=>fmt(src(k).kpis?.[v]))])))+'</div>';
}
function updates(){
 const a=B.tasks.filter(inbox);const c=src('company');
 view.innerHTML=title('업데이트','원본에서 새로 확인되거나 변경된 업무입니다. 확인 처리는 이 업무실에만 기록됩니다.')+
 '<div class="stack">'+box('원본 연결',`<p>업무총괄　${stamp(B.meta.company?.at)} · 전체 ${(c?.counts||[]).reduce((a,b)=>a+b,0)}건 중 관련 업무 ${c?.selected||0}건</p><p class="sub">비앤앤컴퍼니의 업무명과 원 담당자로 두 팀의 업무를 분류합니다. 직접 배정한 내용은 원본 갱신 후에도 유지됩니다.</p><hr class="rule"><p>웹디자인 보고서　${stamp(B.meta.design?.at)} · 최근 8일 조회</p><p class="sub">마케팅 전용 채널별 매출·재고는 별도 로그인 항목입니다. 실적 분석에는 업무총괄의 주문 통계가 표시됩니다.</p>`)+
 '<section class="box">'+head('미확인 '+a.length+'건')+(a.map(listRow).join('')||empty('모두 확인했습니다.'))+'</section></div>'
}
function chat(text=''){
 popup('에이메스에게 요청',`<p class="dim">아래 문장을 에이메스 오피스 채팅에 보냅니다. 발송을 요청하면 실제로 전달될 수 있습니다. 받는 사람과 내용을 확인하세요.</p>
 <form id="chat" class="stack"><textarea name="message" rows="6" required maxlength="6000" placeholder="팀 업무실에서 오늘 보고할 업무를 정리해줘">${esc(text)}</textarea><footer><button class="primary" ${chatBusy?'disabled':''}>에이메스에게 보내기</button></footer></form>
 <div class="chatText block" id="reply">${esc(chatBusy?'답변을 기다리는 중입니다.':chatAnswer||'예시  ·  팀 업무실에서 미배정 업무를 기한순으로 보여줘')}</div>`)
}
async function action(op,id){
 if(op==='close'){panel.close();return}
 if(op==='nav'){section=+id;focusId='';render();window.scrollTo(0,0);return}
 if(op==='team'){team=id;focusId='';render();return}
 if(op==='filter'){filter=filter===id?'진행 업무':id;query=owner=focusId='';render();return}
 if(op==='clear'){team='전체';filter='진행 업무';owner=query=focusId='';render();return}
 if(op==='focus'){if(section===4||id===focusId||innerWidth<=1030)return detail(id);focusId=id;drawList();return}
 if(op==='detail')return detail(id);
 if(op==='result'){if(panel.open&&$('assign')?.dataset.modified){tell('변경 내용을 먼저 저장하세요.');return}return result(id)}
 if(op==='create'){popup('새 업무 등록',form({team:team==='전체'?'마케팅':team,state:'미배정',start:B.today}));return}
 if(op==='seen'){if($('assign').dataset.modified){tell('변경 내용을 먼저 저장하세요.');return}const rev=Number($('assign').dataset.rev);await api('/action',{op,id,rev});await load();return detail(id)}
 if(op==='people'){popup(id+' 명단',`<form class="stack" id="people" data-id="${esc(id)}"><p>한 줄에 한 명씩 입력하세요. 기존 배정 이력은 유지됩니다.</p><textarea name="members" rows="8">${esc(people(id).join('\n'))}</textarea><footer><button class="primary">명단 저장</button></footer></form>`);return}
 if(op==='pick'){popup('결과를 등록할 업무',B.tasks.filter(active).map(t=>btn('result',t.title,t.id)).join('')||empty('진행 중인 업무가 없습니다.'));return}
 if(op==='chat')return chat();
 if(op==='draft'){
 if(panel.open&&$('assign')?.dataset.modified){tell('지시문에 반영하려면 먼저 변경 내용을 저장하세요.');return}
 const t=await api('/item?id='+encodeURIComponent(id));
 if(!t.owner){await detail(id);tell('먼저 담당자를 지정하고 저장하세요.');return}
 chat('팀 업무실 '+t.id+' 담당자 '+t.owner+'에게 한비로로 아래 지시를 전달해줘.\n\n'+t.title+'\n'+(t.instruction||'진행 부탁드립니다.')+(t.due?'\n보고 기한 '+t.due:''));return
 }
 if(op==='sync'){
 refreshing=true;render();try{
 const a=await api('/action',{op});tell(Object.values(a).some(x=>x.error)?'일부 원본을 갱신하지 못했습니다.':'갱신 완료 · 업무 변경 '+Object.values(a).reduce((n,r)=>n+r.changed,0)+'건')
 }finally{refreshing=false;await load()}
 }
}
document.addEventListener('click',e=>{const el=e.target.closest('[data-do]');if(el&&!el.disabled)action(el.dataset.do,el.dataset.id).catch(ex=>tell(ex.message))});
view.addEventListener('input',e=>{if(e.target.id==='search'){query=e.target.value;drawList()}});
view.addEventListener('change',e=>{const k=e.target.id,v=e.target.value;if(k==='filter')filter=v;else if(k==='owner')owner=v;else if(k==='period')period=+v;else if(k==='metric')metric=v;else if(k==='reportDay')reportDay=v;else return;render()});
panel.addEventListener('input',e=>{
 if(e.target.form?.id==='assign')e.target.form.dataset.modified='1';
});
panel.addEventListener('submit',async e=>{
 e.preventDefault();const f=e.target;const vals=Object.fromEntries(new FormData(f));const id=f.dataset.id;
 if(f.dataset.busy)return;
 f.dataset.busy='1';const submit=f.querySelector('button.primary');submit.disabled=true;
 try{
  if(f.id==='chat'){
   if(chatBusy)return;
   chatBusy=true;$('reply').textContent='에이메스가 확인 중입니다. 오피스에서도 진행 상황을 볼 수 있습니다.';
   try{const r=await api('/action',{op:'chat',message:vals.message});chatAnswer=r.answer;if($('reply'))$('reply').textContent=chatAnswer;await load()}
   finally{chatBusy=false;if($('chat'))$('chat').querySelector('button').disabled=false}
   return
  }
  if(f.id==='people'){await api('/action',{op:'people',team:id,members:vals.members.split(/[\n,]+/).map(s=>s.trim()).filter(Boolean)})}
  else{
   if(f.id==='assign'){
    vals.op=id?'assign':'create';
    if(vals.owner.trim()&&vals.state==='미배정')vals.state='진행 중';
   }
   if(vals.file?.size){
    if(vals.file.size>25*1024*1024)throw Error('25MB보다 큰 파일은 결과물 링크로 남겨주세요.');
    const file=vals.file;vals.file={name:file.name,data:await new Promise((resolve,reject)=>{let r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(file)})}
   }else delete vals.file;
   const r=await api('/action',{...vals,id,rev:+f.dataset.rev});focusId=r.id;
   if(!id){section=0;filter='전체 기록';team='전체';owner=query=''}
  }
  panel.close();await load();tell('업무실에 저장했습니다.')
 }catch(ex){tell(ex.message)}
 finally{submit.disabled=false;delete f.dataset.busy}
});
load().catch(()=>view.innerHTML=empty('업무 자료를 열 수 없습니다. 오피스 연결을 확인하고 새로고침하세요.'));

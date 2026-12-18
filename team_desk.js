'use strict';
const $=id=>document.getElementById(id), view=$('view'), panel=$('panel');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>n==null?'–':Number(n).toLocaleString('ko-KR',{maximumFractionDigits:1});
const stamp=s=>s?s.replace('T',' ').slice(5,16).replace('-','.'):'–';
const names={'jo-hyeonjin':'조현진','lee-seokhwan':'이석환','ahn-yonghoon':'안용훈','jo-hyeyeon':'조혜연'};
const menu=['업무 보드','보고·결과물','팀원별 현황','실적 분석','업데이트'];
const icons=['M3 3h7v8H3zM14 3h7v5h-7zM3 15h7v6H3zM14 12h7v9h-7z','M5 3h10l4 4v14H5zM9 11h6M9 15h6M9 7h2','M15 21v-2a6 5 0 0 0-12 0v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 4q6 4 0 7M17 14q5 1 4 7','M3 20h18M5 16v-5M12 16V4M19 16V8','M4 9a8 8 0 1 1 0 6M4 3v6h6M12 7v6l4 2'];
let B, section=5, team='전체',filter='진행 업무',query='',owner='',focusId='',reportDay='',period=0,metric='sales',timer,chatAnswer='',chatBusy=false,refreshing=false;
const src=k=>B.meta[k]?.data;
if(location.hash==='#reports')section=7;
if(location.hash==='#core')section=8;
window.addEventListener('hashchange',()=>{
 if(['#reports','#core'].includes(location.hash)&&B){section=location.hash==='#core'?8:7;render();window.scrollTo(0,0)}
});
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
function revision(data){
 return JSON.stringify([data.token,data.today,data.syncing,data.tasks.map(x=>[x.id,x.rev,x.seen]),
  Object.entries(data.meta).map(([k,m])=>[k,m.at]),data.meta.scheduled?.data.running]);
}
let lastRevision='';
async function load(data){
 B=data||await api('/data');
 lastRevision=revision(B);
 if(src('orders')?.budget&&B.meta.orders.at>(B.meta.budget?.at||'')){
  B.meta.budget={at:B.meta.orders.at,data:src('orders').budget};
 }
 B.documents=B.tasks.filter(t=>t.source==='직접 등록'&&t.priority==='보고관리');
 B.leaves=B.tasks.filter(leaveKind);
 const absences=new Set([...B.leaves,...B.documents].map(t=>t.id));
 B.tasks=B.tasks.filter(t=>!absences.has(t.id));
 B.recent=B.recent.filter(e=>!absences.has(e.id));
 render();
 if(B.syncing&&!refreshing)setTimeout(()=>{if(!panel.open)load().catch(()=>tell('갱신 상태를 확인하세요.'))},3500);
}
window.addEventListener('focus',()=>readChanges(false));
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

// Dates on the board are Korean civil dates. Do calendar arithmetic without
// converting local midnight through the browser's time zone.
const calPage=5, dayNames='일월화수목금토', leaveTypes=['연차','오전 반차','오후 반차'];
let selectedDay='', monthKey='', calFilter='전체';
const isoDate=d=>d.toISOString().slice(0,10);
const shiftDate=(day,n)=>isoDate(new Date(Date.parse(day+'T00:00:00Z')+n*86400000));
const dayOf=day=>new Date(day+'T00:00:00Z').getUTCDay();
const mmdd=day=>day?day.slice(5,10).replace('-','.'):'미정';
const dateCaption=day=>Number(day.slice(5,7))+'월 '+Number(day.slice(8))+'일 ('+dayNames[dayOf(day)]+')';
const onTeam=t=>team==='전체'||t.team===team||t.team==='공동';
const leaveKind=t=>t.source==='직접 등록'&&leaveTypes.find(k=>t.title==='['+k+'] '+t.owner);
const calIcons={
 calendar:'M4 5h16v16H4z M8 3v4m8-4v4M4 10h16M8 14h2m4 0h2m-8 3h2',
 design:'M3 4h18v13H3z M8 21h8m-4-4v4M7 13l4-5 3 3 2-2 2 3',
 marketing:'M3 10h5l12-5v14L8 14H3z M8 10v4l2 6H6l-2-6'
};
function navigation(){
 const link=(name,op,id,path,chosen,count='')=>`<button class="${chosen?'current':''}" ${chosen?'aria-current="page"':''} data-do="${op}" data-id="${id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${path}"/></svg>${name}${count!==''?'<b>'+count+'</b>':''}</button>`;
 const tab=i=>link(menu[i],'nav',i,icons[i],section===i,i===4?B.tasks.filter(inbox).length:'');
 return '<div class="navTitle">업무 관리</div>'+link('일정표','schedule','전체',calIcons.calendar,section===calPage&&team==='전체')+tab(0)+
 '<div class="navTitle groupTitle">팀별 일정</div>'+['웹디자인','마케팅'].map((k,i)=>link(k+'팀','schedule',k,i?calIcons.marketing:calIcons.design,section===calPage&&team===k,B.tasks.filter(t=>active(t)&&(t.team===k||t.team==='공동')).length)).join('')+
 '<div class="navTitle groupTitle">보고 및 분석</div>'+link('핵심업무관리','nav',8,'M4 4h16v16H4zM4 10h16M10 10v10',section===8)+link('보고서 관리','nav',7,'M5 3h10l4 4v14H5zM14 3v5h5M8 12h8M8 16h6',section===7)+link('매출·비용','nav',6,'M3 5h18v14H3zM3 9h18M7 15h4M16 15h1',section===6)+[1,2,3,4].map(tab).join('');
}
function chooseDay(day){
 selectedDay=day;monthKey=day.slice(0,7);
}
function monthMove(n){
 const [y,m]=monthKey.split('-').map(Number);
 const last=new Date(Date.UTC(y,m+n,0)).getUTCDate();
 chooseDay(isoDate(new Date(Date.UTC(y,m-1+n,Math.min(+selectedDay.slice(8),last)))));
}
function taskEvent(t,day){
 const r=t.raw, start=t.start||r.ordered_at?.slice(0,10), end=t.due;
 const closed=t.state==='완료', finish=closed?(t.closedAt||r.completed_at||end||'').slice(0,10):'';
 const update=r.lastStageAt?.slice(0,10);
 let kind='',label='';
 if(finish===day){kind='done';label='완료'}
 else if(end===day&&(!finish||finish>=day)){kind=closed?'done':'due';label='마감'}
 else if(update===day){kind='report';label=r.phase==='feedback'?'피드백':'보고'}
 else if(start===day){kind='start';label=t.start?'시작':t.source==='업무총괄'?'지시':'접수'}
 else if(start&&start<day&&(!finish||day<finish)&&(!end||day<end)&&(!closed||finish)){
  kind='span';label=t.state==='보류'?'보류':day>B.today?'예정':waiting(t)?'검토':t.state==='미배정'?'진행 기간':'진행'
 }else return null;
 const who=t.owner||r.assignee_name||r.requester||'미배정';
 return {t,kind,label,title:t.title,op:'detail',id:t.id,sub:[t.team,who,t.owner?t.state:stage(t),end?'기한 '+mmdd(end):''].filter(Boolean).join(' · ')};
}
function scheduleFor(day){
 const rows=[];
 if(team==='전체')for(const doc of B.documents){
  for(const e of doc.raw.reportPlan||[]){
   if(e.date===day)rows.push({kind:e.kind==='별도 보고'?'due':'report',label:e.kind,
     title:e.title,sub:doc.title+' · '+e.detail,op:'docCalendar',id:doc.id});
  }
 }
 for(const t of B.leaves){
  if(!onTeam(t)||t.state==='보류'||day<t.start||day>t.due)continue;
  rows.push({kind:'leave',label:leaveKind(t),title:t.owner,op:'leave',id:t.id,sub:t.team+' · '+mmdd(t.start)+(t.start!==t.due?' – '+mmdd(t.due):'')});
 }
 for(const t of teamTasks()){
  if(t.missing)continue;
  const event=taskEvent(t,day);if(event)rows.push(event);
 }
 if(team!=='마케팅'){
  const report=src('design:'+day);
  const n=report?.members?.reduce((a,m)=>a+m.items.length,0);
  if(n)rows.push({kind:'report',label:'보고',title:'웹디자인 '+n+'건',op:'daily',id:day,sub:'팀원별 일일보고 보기'});
 }
 const rank=['leave','due','start','report','done','span'];
 return rows.filter(x=>calFilter==='전체'||(calFilter==='업무'?x.kind!=='leave':calFilter==='연차'?x.kind==='leave':x.kind==='due'||(x.kind==='done'&&x.t?.due===day)))
  .sort((a,b)=>rank.indexOf(a.kind)-rank.indexOf(b.kind)||(+a.t?.priority||9)-(+b.t?.priority||9));
}
function eventButton(x,compact){
 const name=x.label+' · '+x.title+' · '+x.sub;
 return `<button type="button" class="${compact?'calChip':'agendaRow'} ${x.kind}" data-do="${x.op}" data-id="${esc(x.id)}" title="${esc(name)}" aria-label="${esc(name)}"><span>${esc(x.label)}</span><b>${esc(x.title)}</b>${compact?'':'<small>'+esc(x.sub)+'</small>'}</button>`;
}
function calCell(day){
 const rows=scheduleFor(day),events=rows.filter(x=>x.kind!=='span'),shown=events.slice(0,3);
 const rest=events.length-shown.length, spanning=rows.length-events.length;
 const flags=[day===selectedDay?'picked':'',day===B.today?'now':'',day.slice(0,7)!==monthKey?'outside':''].join(' ');
 return `<div class="calDay ${flags}" data-do="day" data-id="${day}">
 <button class="dateNum" data-do="day" data-id="${day}" aria-label="${dateCaption(day)} 일정 ${rows.length}건" aria-pressed="${day===selectedDay}"><span>${+day.slice(8)}</span>${day===B.today?'<em>오늘</em>':''}${spanning?'<small title="이 날짜가 업무 기간에 포함된 건수">기간 중 '+spanning+'</small>':''}</button>
 <div class="calItems">${shown.map(x=>eventButton(x,true)).join('')}${rest?btn('agenda','+'+rest+'건 더보기',day,'calMore'):''}</div>
 <div class="calDots">${[...new Set(events.map(x=>x.kind))].map(k=>'<i class="'+k+'"></i>').join('')}</div></div>`;
}
function agendaRows(day){
 const rows=scheduleFor(day),exact=rows.filter(x=>x.kind!=='span'),spans=rows.filter(x=>x.kind==='span');
 const list=a=>a.map(x=>eventButton(x,false)).join('');
 return (exact.length?list(exact):'<p class="calNone">이 날에 등록된 일정이 없습니다.</p>')+
 (spans.length?'<h3 class="continuing">기간 중인 업무 · '+spans.length+'</h3>'+list(spans):'');
}
// The overview preview can contain the latest feedback instead of the order.
// Read the original only for visible rows, once per task revision.
const orderText=new Map();
let orderObserver;
function showDirectives(){
 orderObserver?.disconnect();
 const root=view.querySelector('.ordersScroll');
 orderObserver=new IntersectionObserver((entries,observer)=>{
  for(const entry of entries){
   if(!entry.isIntersecting)continue;
   const el=entry.target;
   observer.unobserve(el);
   const t=find(el.dataset.id);
   if(!t)continue;
   const key=t.id+'-'+t.rev;
   if(!orderText.has(key)){
    orderText.set(key,api('/item?id='+encodeURIComponent(t.id)).then(item=>{
     const info=item.raw.info||{};
     return (info.summary||info.detail||info.plan||'').trim().slice(0,180);
    }).catch(()=>{orderText.delete(key);return ''}));
   }
   orderText.get(key).then(text=>{
    if(!text||!el.isConnected)return;
    const summary=document.createElement('p');summary.textContent=text;el.append(summary);
   });
  }
 },{root,rootMargin:'40px'});
 root.querySelectorAll('.directive').forEach(el=>orderObserver.observe(el));
}
function instructions(){
 const tasks=teamTasks().filter(t=>t.source==='업무총괄'&&active(t));
 const rank=t=>today(t)?0:late(t)?1:waiting(t)?3:2;
 tasks.sort((a,b)=>rank(a)-rank(b)||(+a.priority||9)-(+b.priority||9)||(a.due||'9999').localeCompare(b.due||'9999'));
 return `<section class="calCard ordersPanel"><div class="calHead"><h2>업무총괄 주요 지시</h2><strong>${tasks.length}</strong></div>
 <div class="ordersScroll">${tasks.map(t=>`<button class="directive" data-do="detail" data-id="${esc(t.id)}"><span>${teamTag(t.team)}<small class="${late(t)||today(t)?'red':''}">${today(t)?'오늘 마감':late(t)?'기한 지남':t.due?mmdd(t.due)+' 마감':'기한 미정'}</small></span><b>${esc(t.raw.title||t.title)}</b>
 <small>${esc([t.owner||t.raw.assignee_name,stage(t)].filter(Boolean).join(' · '))}</small></button>`).join('')||'<p class="calNone">진행 중인 지시가 없습니다.</p>'}</div></section>`;
}
function calendar(){
 if(!selectedDay)chooseDay(B.today);
 const first=monthKey+'-01',from=shiftDate(first,-dayOf(first));
 const [y,m]=monthKey.split('-').map(Number);
 const weeks=Math.ceil((dayOf(first)+new Date(Date.UTC(y,m,0)).getUTCDate())/7);
 const count=scheduleFor(selectedDay).length;
 const choices=['전체','업무','마감','연차'].map(k=>btn('calFilter',k,k,calFilter===k?'on':'')).join('');
 const heading=team==='전체'?'일정표':team+'팀 일정표';
 $('clock').innerHTML='<h1>'+heading+'</h1><small>'+syncCaption()+'</small>';
 view.innerHTML=moneyStrip()+`<div class="calendarLayout">
 <section class="calCard monthCard" aria-label="월간 일정표">
  <div class="monthTools"><div class="monthArrows"><button data-do="month" data-id="-1" aria-label="이전 달">‹</button><h2 aria-live="polite">${y}년 ${m}월</h2><button data-do="month" data-id="1" aria-label="다음 달">›</button>${btn('today','오늘','','goToday')}</div>
  <div class="switch calSwitch">${choices}</div></div>
  <div class="weekDays">${[...dayNames].map(s=>'<b>'+s+'</b>').join('')}</div>
  <div class="monthGrid" style="--weeks:${weeks}">${Array.from({length:weeks*7},(_,i)=>calCell(shiftDate(from,i))).join('')}</div>
  <div class="calLegend">${[['start','지시·시작'],['due','마감'],['report','보고·피드백'],['leave','연차·반차'],['done','완료']].map(([k,v])=>'<span><i class="'+k+'"></i>'+v+'</span>').join('')}</div>
 </section>
 <div class="calAside">
  <section class="calCard agendaPanel"><div class="calHead"><h2>${dateCaption(selectedDay)}</h2>${btn('agenda','전체 '+count+'건',selectedDay,'agendaAll')}</div>
  <div class="agendaScroll">${agendaRows(selectedDay)}</div>
  <div class="calAdd">${btn('create','＋ 업무',selectedDay)}${btn('leave','＋ 연차·반차')}</div></section>
  ${instructions()}
 </div></div>`;
 showDirectives();
}
function leaveForm(id){
 const t=B.leaves.find(x=>x.id===id);
 if(id&&!t)throw Error('연차 기록을 다시 확인해 주세요.');
 const who=t?.team||(team==='전체'?'웹디자인':team);
 popup(t?'연차·반차 수정':'연차·반차 등록',`<form class="grid2" id="leaveForm" data-id="${esc(id)}" data-rev="${t?.rev||0}">
 ${field('소속 팀','<select name="team">'+option(B.teams.slice(0,2),who)+'</select>')}
 ${field('이름',input('owner',t?.owner,'팀원 선택 또는 입력','text','list="staff" required maxlength="32"')+'<datalist id="staff">'+option(members())+'</datalist>')}
 ${field('구분','<select name="kind">'+option(leaveTypes,t?leaveKind(t):'연차')+'</select>',true)}
 ${field('시작일',input('start',t?.start||selectedDay,'','date','required'))}
 ${field('종료일',input('due',t?.due||selectedDay,'','date','required'))}
 ${field('메모',input('instruction',t?.instruction,'인수인계 사항 등'),true)}
 <footer class="full">${t?'<label><input name="cancel" type="checkbox"> 일정 취소</label>':'<small>팀 업무실에만 기록됩니다.</small>'}<button class="primary">저장</button></footer></form>`);
}

panel.addEventListener('change',e=>{
 const f=e.target.form;
 if(f?.id==='leaveForm'&&(e.target.name==='start'||e.target.name==='kind')){
  if(f.elements.kind.value!=='연차'||f.elements.start.value>f.elements.due.value)f.elements.due.value=f.elements.start.value;
 }
});
function render(){
 if(section===8&&location.hash!=='#core')history.replaceState(null,'','#core');
 if(section===7&&location.hash!=='#reports')history.replaceState(null,'','#reports');
 if(![7,8].includes(section)&&['#reports','#core'].includes(location.hash))history.replaceState(null,'',location.pathname+location.search);
 orderObserver?.disconnect();
 $('nav').innerHTML=navigation();
 document.body.classList.toggle('calendarMode',section===calPage);
 $('clock').innerHTML=new Date(B.today+'T12:00:00').toLocaleDateString('ko-KR',{month:'long',day:'numeric',weekday:'long'})+'<small>'+syncCaption()+'</small>';
 $('sync').disabled=refreshing||B.syncing;$('sync').textContent=refreshing||B.syncing?'불러오는 중…':'↻　원본 갱신';
 const issues=[src('sync')?.design?.error].filter(Boolean);
 const attempt=[B.meta.scheduled,B.meta.sync].filter(Boolean).sort((a,b)=>b.at.localeCompare(a.at))[0];
 if(attempt&&attempt.at>=(B.meta.company?.at||'')){
  const error=attempt.data.error||attempt.data.company?.error;
  if(error)issues.push(stamp(attempt.at)+' · '+error);
  if(attempt.data.running&&Date.now()-Date.parse(attempt.at)>360000)issues.push('자동 확인 중단 · 직전 자료 표시');
 }
 const expected=latestSlot();
 if(expected&&Date.now()-Date.parse(expected+':00+09:00')>600000&&
    (B.meta.company?.at||'')<expected&&(!attempt||attempt.at<expected))issues.push('예약 확인 누락 · 직전 자료 표시');
 if(src('company')?.unavailable?.length)issues.push(src('company').unavailable.join(' · ')+' 갱신 실패 · 마지막 자료 표시');
 if(src('orders')?.budget===null)issues.push('지출 갱신 실패 · 마지막 자료 표시');
 if(src('company')?.faults?.length)issues.push('세부 이력 갱신 실패 '+src('company').faults.length+'건');
 if(src('design')?.unavailable?.length)issues.push('보고서 미수신 '+src('design').unavailable.join(', '));
 $('notice').textContent=issues.join(' · ');
 [board,reports,roster,stats,updates,calendar,finance,reportDesk,coreDesk][section]();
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
const docStates={'미배정':'요청 확인','진행 중':'작성·보완','검토 중':'최종본 등록','보고 대기':'제출 기록','완료':'보고 완료','보류':'지난 기록'};
let docKey='',docFilter='전체',docTerm='',docItem,docSeq=0;
const docGroup=t=>t.state==='보류'?'보관':t.state==='완료'?'완료':'진행';
const docTabs=['전체','진행','완료','보관'];
const docFiles=t=>t.history.filter(h=>h.fileId&&h.author==='전달 최종본').slice(0,1);
const docDate=s=>esc((s||'').slice(0,10).replaceAll('-','.'));
function planDone(t,i){
 return t.history.find(h=>h.author==='보고 일정'&&h.text?.startsWith('#'+(i+1)+' '))?.text.includes(' 확인 완료 · ')||false;
}
function reportPlan(t){
 const events=t.raw.reportPlan||[];
 if(!events.length)return '';
 return '<div class="reportPlan">'+events.map((e,i)=>{
  const done=planDone(t,i);
  return `<button class="reportStep ${done?'checked':''}" aria-pressed="${done}" data-do="docStep" data-id="${i}">
    <b>${esc(mmdd(e.date))}<small>${esc(e.kind)}</small></b><span>${esc(e.title)}<small>${esc(e.detail)}</small></span>
    <i>${done?'✓ 확인':'□ 확인'}</i></button>`;
 }).join('')+'</div>';
}
let reportTeam='전체',aiTimer,aiJob='',aiSending=false;
const reportTeams=['전체','웹디자인','마케팅','공동'];
function teamMatch(t){return reportTeam==='전체'||t.team===reportTeam||(reportTeam!=='공동'&&t.team==='공동')}
function reportInboxBar(){
 const items=(src('reportInbox')?.items||[]).filter(teamMatch);
 return '<div class="aiBar"><div class="switch">'+reportTeams.map(k=>btn('docTeam',k,k,reportTeam===k?'on':'')).join('')+'</div>'+
 '<div class="row reportLinks">'+sentReportList(true)+btn('docInbox','업무총괄 피드백 '+items.length)+'</div></div>';
}
function aiOpen(t,key=''){
 location.assign('http://127.0.0.1:8776/#'+encodeURIComponent(t.id)+(key?'/'+encodeURIComponent(key):''));
}
async function aiPanel(t){
 clearTimeout(aiTimer);
 const el=$('aiPanel');
 if(!el||docKey!==t.id)return;
 try{
  const a=await api('/report-ai?id='+encodeURIComponent(t.id));
  if($('aiPanel')!==el||docKey!==t.id)return;
  const j=a.job, busy=a.busy||aiSending;
  aiJob=j?.id||'';
  const source=a.source?'업무총괄 '+a.source.round+'차 피드백 · '+a.source.date.slice(0,10):'보고 요청 · 대화';
  const some=!!a.latest;
  const main=busy?'<strong role="status">'+esc(j?.state||'접수 중')+'</strong>':
   a.ready?btn('docAI','✦ AI 보고서 작성','draft','primary'):btn('docSource','원문 연결',t.id);
  const tools=(some&&a.ready&&!busy?btn('docAI','자료 반영·보완','revise')+btn('docAI','회장 관점 검토','review'):'')+
   btn('docWrite','직접 작성 · 요청 대조',t.id)+btn('docSource','원문 연결',t.id);
  const open=el.querySelector('details[open]')?' open':'';
  el.innerHTML='<div class="compactActions">'+main+
   (some?btn('docPreview',a.previousDraft?'이전 초안':'초안 열기',a.latest):'')+
   '<details class="writeOptions"'+open+'><summary>작성 옵션</summary><div class="docActs">'+tools+'</div>'+
   '<small>'+esc(source)+' · '+fmt(a.count)+'개 항목 · 초안만 저장합니다.</small>'+
   (a.full?'<details class="docSources"><summary>작성 기준 원문</summary><p class="block">'+esc(a.full)+'</p></details>':'')+
   (j?'<p>'+esc(j.state)+' · '+stamp(j.updated)+(j.saved?' · 근거 '+fmt(j.cited)+' · 확인 대기 '+fmt(j.pending):'')+'</p>':'')+
   '</details></div>'+
   (a.changed?'<small class="aiAlert">작성 요청 후 보고 정보가 변경되었습니다.</small>':'')+
   (j?.review?'<details class="docSources"><summary>검토 의견 보기</summary><p class="block">'+esc(j.review)+'</p></details>':'')+
   (['처리 확인 필요','저장 미확인'].includes(j?.state)?'<p>저장 여부를 오피스 대화에서 확인하세요. 자동 재전송하지 않습니다.</p>':'');
  if(a.busy)aiTimer=setTimeout(()=>aiPanel(t),5000);
 }catch(err){if(el===$('aiPanel'))el.innerHTML='<p>'+esc(err.message)+'</p>'+btn('docWrite','직접 작성 · 요청 대조',t.id)}
}
async function sendAI(t,mode){
 if(aiSending)return;
 aiSending=true;
 clearTimeout(aiTimer);
 const el=$('aiPanel');
 if(el)el.innerHTML='<strong role="status">오피스에 작성 요청을 접수하고 있습니다.</strong>';
 try{await api('/action',{op:'reportAI',id:t.id,rev:t.rev,mode,previous:aiJob})}
 catch(e){tell(e.message)}
 finally{aiSending=false;if(docItem)aiPanel(docItem)}
}
let showSentHistory=false;
function sentReportList(buttonOnly=false){
 const topics=new Map(B.documents.filter(teamMatch).map(t=>[t.id,t]));
 const all=(B.sentReports||[]).filter(s=>topics.has(s.id));
 if(!all.length)return '';
 const monday=new Date(B.today+'T00:00:00Z');
 monday.setUTCDate(monday.getUTCDate()-(monday.getUTCDay()+6)%7);
 const start=monday.toISOString().slice(0,10);
 const week=all.filter(s=>s.day>=start&&s.day<=B.today&&s.dated);
 if(buttonOnly)return btn('docSentOpen',week.length?'이번 주 보낸 보고서 '+week.length+'건':'보낸 보고서 '+all.length+'건','','sentShortcut');
 const expanded=showSentHistory||!week.length;
 const rows=expanded?all:week;
 const toggle=week.length&&all.length>week.length?btn('docSent',expanded?'이번 주만 보기':'전체 '+all.length+'건 보기','','flat'):'';
 return '<section class="sentList calCard">'+head((expanded?'보낸 보고서':'이번 주 보낸 보고서')+' '+rows.length+'건',toggle)+
  '<div class="sentGrid">'+rows.map(s=>{
   const t=topics.get(s.id);
   const format=s.link?'웹':s.name.split('.').pop().toUpperCase();
   const action=s.link?'<a href="'+esc(s.link)+'" target="_blank" rel="noopener noreferrer">웹 열기 ↗</a>':
    s.fileId?'<a href="/file/'+esc(s.fileId)+'" download title="'+esc(s.name)+'">'+esc(format)+' ↓</a>':tag('원본 확인','mk');
   return '<article><button type="button" data-do="docCalendar" data-id="'+esc(s.id)+'"><small>'+
    (s.dated?'':'등록 ')+docDate(s.day)+' '+esc(s.clock)+'　'+(t.state==='진행 중'?'보고 완료 · 보완 진행 중':'보고 완료')+
    '</small><b>'+esc(t.title)+'</b></button>'+action+'</article>';
  }).join('')+'</div></section>';
}
function reportDesk(){
 clearTimeout(aiTimer);
 const check=B.meta.reportCheck;
 const status=check?'네이트온 · '+stamp(check.at)+' '+check.data.state+(check.data.changed?' · 대화 '+check.data.changed+'건 반영':''):'요청과 보완사항을 주제별로 확인합니다.';
 const han=src('reportHanbiro');
 const deliveries=src('reportDelivery')?.items||[];
 const pending=deliveries.filter(x=>x.state!=='보관 완료');
 const receipt=deliveries.length?'<details class="docSources"><summary>네이트온 자동 정리 · '+(pending.length?'확인 필요 '+pending.length+'건':'최근 전달 내역')+'</summary>'+
  deliveries.map(x=>'<div class="aiLine"><span>'+esc(x.day)+' '+esc(x.clock)+'　'+esc(x.title)+'</span>'+tag(x.state,x.state==='보관 완료'?'ok':'mk')+(x.task?btn('docCalendar','보고서 열기',x.task):'')+'</div>').join('')+'</details>':'';
 const auto=src('reportWatch')?.enabled&&src('reportDelivery')?.enabled?'　·　파일·웹 링크 자동 정리 켜짐':'';
 view.innerHTML=title('보고서 관리',status+auto+(han?'　·　한비로 '+han.state:''),btn('docNew','＋ 보고 요청 추가','','primary'))+receipt+reportInboxBar()+
 `<div class="docLayout"><div class="docIndex calCard"><div class="docTools"><input type="search" id="docSearch" placeholder="제목 · 요청 내용 검색" aria-label="보고서 검색" value="${esc(docTerm)}"><div id="docTabs" class="switch" aria-label="보고서 상태"></div></div><div id="docRows"></div></div><div id="docBody" class="stack"></div></div>`;
 docRows();
}
function docRows(){
 const needle=docTerm.trim().toLowerCase();
 const sent=new Map();
 for(const h of B.sentReports||[])if(!sent.has(h.id))sent.set(h.id,h);
 const list=B.documents.filter(teamMatch).filter(t=>[t.title,t.instruction,t.raw.reportPreview,sent.get(t.id)?.name].join(' ').toLowerCase().includes(needle));
 const inTab=k=>list.filter(t=>k==='전체'||docGroup(t)===k);
 $('docTabs').innerHTML=docTabs.map(k=>btn('docFilter',k+' '+inTab(k).length,k,k===docFilter?'on':'')).join('');
 const date=t=>docGroup(t)==='보관'?(t.start||t.raw.ordered_at||t.changed):
  (docGroup(t)==='완료'&&sent.get(t.id)?.day||t.raw.reportChanged||t.changed||t.start);
 const rows=inTab(docFilter).sort((a,b)=>docTabs.indexOf(docGroup(a))-docTabs.indexOf(docGroup(b))||date(b).localeCompare(date(a)));
 if(!rows.some(t=>t.id===docKey))docKey=rows[0]?.id||'';
 $('docRows').innerHTML=rows.map(t=>{
  const group=docGroup(t),selected=docKey===t.id;
  const label=group==='진행'?(sent.has(t.id)&&t.state==='진행 중'?'보완 중':docStates[t.state]):group;
  return '<button data-do="docOpen" data-id="'+esc(t.id)+'" aria-pressed="'+selected+'" class="docRow '+(selected?'chosen':'')+'">'+
   tag(label,group==='진행'?'wd':group==='완료'?'ok':'')+'<b>'+esc(t.title)+'</b><small>'+mmdd(date(t))+'</small></button>';
 }).join('')||empty('해당하는 보고서가 없습니다.');
 const seq=++docSeq;
 docItem=null;
 if(!docKey){$('docBody').innerHTML=empty('보고서를 선택하거나 새 요청을 추가하세요.');return}
 $('docBody').innerHTML=empty('요청과 최종본을 불러오는 중입니다.');
 const linked=rows.find(t=>t.id===docKey)?.raw.reportSource;
 const fetchItem=id=>api('/item?id='+encodeURIComponent(id));
 Promise.all([fetchItem(docKey),linked?fetchItem(linked).catch(()=>null):null]).then(([t,source])=>{
  if(seq!==docSeq||section!==7||t.id!==docKey)return;
  docItem=t;docBody(t,source?.id===t.raw.reportSource?source:null);
 }).catch(()=>{if(seq===docSeq&&$('docBody'))$('docBody').innerHTML=empty('상세 내용을 읽지 못했습니다.')});
}
function reportFold(label,preview,html,kind='',time=''){
 return '<details class="roundRow '+kind+'"><summary><strong>'+esc(label)+'</strong><span>'+esc((preview||'').replace(/\s+/g,' ').trim())+'</span>'+
  (time?'<time>'+stamp(time)+'</time>':'')+'</summary><div class="roundText">'+html+'</div></details>';
}
function reportRounds(t,source){
 const info=source?.raw.info||{},local=t.raw.info||{};
 const stages=[...(info.stages||[])].sort((a,b)=>(a.created_at||'').localeCompare(b.created_at||'')||Number(a.id)-Number(b.id));
 const body=text=>'<p class="block">'+esc(text)+'</p>';
 const request=t.instruction||info.detail;
 const plan=[info.summary,info.plan,local.brief,...(local.points||[])].filter(Boolean).join('\n\n');
 const rows=stages.map(s=>reportFold((s.kind==='feedback'?'피드백 ':'보고 ')+s.round+'차',s.content,
  '<small>'+esc(s.created_at)+'　'+esc(s.created_by)+'</small>'+body(s.content),s.kind==='feedback'?'reply':'submitted',s.created_at));
 const earlier=rows.length>8?rows.splice(0,rows.length-6):[];
 return (request?reportFold('지시사항',request,body(request)+(info.detail&&t.instruction&&info.detail!==t.instruction?'<small>업무총괄 최초 지시</small>'+body(info.detail):'')):'')+
  (plan?reportFold('업무 요약',plan,body(plan),'plan'):'')+
  (earlier.length?'<details class="priorRounds"><summary>이전 보고·피드백 '+earlier.length+'건 보기</summary>'+earlier.join('')+'</details>':'')+rows.join('');
}
function docBody(t,source){
 const info=t.raw.info||{},requests=info.requests||[],files=docFiles(t);
 const sent=t.history.find(h=>h.kind==='결과 보고'&&h.author==='전달 최종본'&&(h.fileId||h.link||h.sentName));
 const web=sent&&!sent.fileId&&/^https?:\/\//i.test(sent.link);
 const closed=docGroup(t)!=='진행';
 const download=sent?.sentName?tag('원본 확인','mk'):web?'<a href="'+esc(sent.link)+'" target="_blank" rel="noopener noreferrer">웹 보고서 ↗</a>':
  files.length?'<a href="/file/'+esc(files[0].fileId)+'" download title="'+esc(files[0].fileName)+'">제출본 ↓</a>':'';
 const logs=t.history.filter(h=>h.kind!=='업무 등록'&&h.author!=='보고 일정');
 const manage=btn('docFile',files.length?'최종본 교체':'최종본 등록')+btn('docNote','보완 요청·메모')+btn('docEdit','담당 팀·상태·기한')+
  (closed?btn('docSource','원문 연결',t.id):'')+btn('docAsk','에이메스에게 요청');
 const events=t.raw.reportPlan||[];
 const label=source?stage(source):docStates[t.state];
 const metadata=[source?.raw.assignee_name||t.owner||info.from,t.due?'기한 '+t.due:''].filter(Boolean).join(' · ');
 const extra=t.state==='진행 중'&&logs.find(h=>h.kind==='보완 요청');
 $('docBody').innerHTML=box(t.title,
  '<div class="docMeta">'+teamTag(t.team)+tag(label,'wd')+'<small>'+esc(metadata)+'</small></div>'+
  (t.raw.reportSource&&!source?'<small class="aiAlert">업무총괄 원문을 불러오지 못했습니다.</small>':'')+
  (sent?.sentName?'<p class="dim">'+esc(sent.text)+'</p>':'')+
  (closed?'':'<div id="aiPanel" aria-live="polite">작성 상태 확인 중</div>')+
  '<div class="roundStack">'+(extra?reportFold('보완 요청',extra.text,eventHtml(extra),'reply',extra.at):'')+reportRounds(t,source)+'</div>'+
  '<div class="reportExtras">'+
  (events.length?reportFold('일정 '+events.length+'건',events.find((e,i)=>!planDone(t,i))?.title||'확인 완료',reportPlan(t)):'')+
  (requests.length?reportFold('대화 '+requests.length+'건',requests[0].body,requests.map(r=>'<article><small>'+esc(r.label)+'　'+esc(r.when)+'</small><p class="block">'+esc(r.body)+'</p></article>').join('')):'')+
  (logs.length?reportFold('진행 이력',logs.length+'건',logs.map(eventHtml).join('')):'')+
  '<details class="manageReport"><summary>보고서 관리 옵션</summary><div class="docActs">'+manage+'</div></details></div>',download);
 aiPanel(t);
}
async function docAction(op,id){
 if(op==='docSentOpen'||op==='docSent'){
  showSentHistory=op==='docSent'&&!showSentHistory;
  return popup('제출 이력',sentReportList())
 }
 if(op==='docTeam'){reportTeam=id;reportDesk();return}
 if(op==='docInbox'){
  const list=(src('reportInbox')?.items||[]).filter(teamMatch);
  return popup('업무총괄 피드백', '<p class="dim">아직 연결되지 않은 진행 업무입니다. 같은 주제의 보고서가 있다면 해당 건에서 원문 연결을 사용하세요.</p>'+
   (list.map(s=>'<div class="aiLine"><span>'+teamTag(s.team)+' '+esc(s.title)+'<small>'+esc(s.date.slice(0,10))+' · '+fmt(s.round)+'차</small></span>'+btn('docImport','보고 요청으로 추가',s.id)+'</div>').join('')||empty('새로 연결할 피드백이 없습니다.')));
 }
 if(op==='docImport'){
  const r=await api('/action',{op:'reportImport',sourceId:id});
  docKey=r.id;reportTeam=docFilter='전체';docTerm='';panel.close();await load();return
 }
 if(op==='docCalendar'){if(panel.open)panel.close();reportTeam=docFilter='전체';docTerm='';docKey=id;section=7;render();window.scrollTo(0,0);return}
 if(op==='docFilter'){docFilter=id;reportDesk();return}
 if(op==='docOpen'){docKey=id;docRows();if(innerWidth<=760)$('docBody').scrollIntoView({block:'start'});return}
 const t=docItem;
 if(op==='docNew')return popup('보고 요청 추가',`<form class="stack" id="docCreate"><label>담당 팀<select name="team">${option(B.teams,reportTeam==='전체'?'공동':reportTeam)}</select></label><label>보고서 제목${input('title','','','text','required maxlength="240"')}</label><label>요청 내용<textarea required name="instruction" maxlength="8000"></textarea></label><label>확정 기한 (선택)${input('due','','','date')}</label><button class="primary">추가</button></form>`);
 if(!t||t.id!==docKey)return;
 if(op==='docAI')return sendAI(t,id);
 if(op==='docPreview')return aiOpen(t,id);
 if(op==='docSource'){
  const sources=B.tasks.filter(s=>s.source==='업무총괄'&&!s.missing&&s.stageCount);
  return popup('업무총괄 원문 연결',`<form class="stack" id="docLink" data-id="${esc(t.id)}" data-rev="${t.rev}"><label>최신 피드백을 반영할 업무<select name="sourceId"><option value="">연결 해제 · 대화와 메모 사용</option>${sources.map(s=>'<option value="'+esc(s.id)+'" '+(t.raw.reportSource===s.id?'selected':'')+'>'+esc(s.title)+'</option>').join('')}</select></label><button class="primary">저장</button></form>`)
 }
 if(op==='docWrite'&&id===t.id){location.assign('http://127.0.0.1:8776/#'+encodeURIComponent(t.id));return}
 if(op==='docStep'){
  const event=t.raw.reportPlan[+id],done=planDone(t,+id);
  await api('/action',{op:'note',id:t.id,rev:t.rev,author:'보고 일정',text:'#'+(+id+1)+' '+(done?'확인 취소':'확인 완료')+' · '+event.date+' '+event.title});
  await load();return
 }
 if(op==='docAsk')return chat('팀 업무실 보고서 관리 '+t.id+' 「'+t.title+'」의 요청을 확인하고 '+(docFiles(t).length?'전달한 최종본과 대조해 기보고·보완·신규를 구분해 줘.':'제출할 항목별로 필요한 자료를 정리해 줘.')+' report_evidence.research로 원자료를 확인하고 필요한 일일보고서와 주간회의록, Google Drive·Gmail 및 업무 기록을 대조해 줘. 확인한 근거는 해당 보고서에만 연결하고 기준일·출처·계산식·누락 범위를 알려줘. 발송이나 최종본 교체는 하지 마.');
 let body='';
 if(op==='docFile')body='<label>실제 전달한 최종본 (최대 25MB)<input type="file" name="file" required></label><label>전달 메모<textarea name="text" placeholder="받는 사람, 전달일 등"></textarea></label><small>이미 전달한 파일만 등록하세요. 검토용 파일은 제외합니다. 여기서 발송되지는 않습니다.</small>';
 if(op==='docNote')body='<select name="op" aria-label="기록 종류"><option value="revise">보완 요청</option><option value="note">메모</option></select><textarea name="text" required placeholder="추가 요청이나 결정 사항을 기록하세요."></textarea>';
 if(op==='docEdit')body=`<label>담당 팀<select name="team">${option(B.teams,t.team)}</select></label><label>진행 상태<select name="state">${Object.entries(docStates).map(([k,v])=>'<option value="'+k+'" '+(k===t.state?'selected':'')+'>'+v+'</option>').join('')}</select></label><label>확정 기한${input('due',t.due,'','date')}</label><label>핵심 요청 · 다음 할 일<textarea name="instruction" maxlength="8000">${esc(t.instruction)}</textarea></label><small>제출 여부만 기록합니다. 파일을 발송하지 않습니다.</small>`;
 popup(t.title,`<form class="stack" id="${op}" data-id="${t.id}" data-rev="${t.rev}">${body}<button class="primary">저장</button></form>`);
}
async function saveDoc(f,vals){
 const data={id:f.dataset.id,rev:+f.dataset.rev,...vals};
 if(f.id==='docCreate')Object.assign(data,{op:'create',priority:'보고관리',start:B.today});
 if(f.id==='docLink')data.op='reportLink';
 if(f.id==='docEdit')data.op='assign';
 if(f.id==='docFile'){
  const file=vals.file;
  if(!file?.size||file.size>25*1024**2)throw Error('25MB 이하의 파일을 선택하세요.');
  const sha=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),v=>v.toString(16).padStart(2,'0')).join('');
  const hash=await sha(await file.arrayBuffer());
  data.request_id=(await sha(new TextEncoder().encode(data.id+':delivered:'+hash))).slice(0,32);
  data.op='report';data.author='전달 최종본';
  data.file={name:file.name,data:await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(file)})};
 }
 const r=await api('/action',data);
 docKey=r.id;reportTeam=docFilter='전체';docTerm='';panel.close();await load();
 tell(f.id==='docFile'&&r.rev<=data.rev?'같은 파일이 이미 등록되어 있습니다.':'보고서 관리에 저장했습니다.');
}
view.addEventListener('input',e=>{if(e.target.id==='docSearch'){docTerm=e.target.value;docRows()}});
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
const expenseLabels={vendor:'대금결제',opex:'운영비',labor:'인건비',ship:'운송비',mkt:'마케팅비',tax:'세금',refund:'환불'};
let costMonth='';
function syncCaption(){
 const last='업무총괄 확인 '+esc(stamp(B.meta.company?.at));
 const hours=src('schedule')?.hours;
 if(!hours?.length)return last;
 const korea=new Date(Date.now()+9*3600000),day=korea.getUTCDay();
 const next=day>=1&&day<=5?hours.find(n=>n>korea.getUTCHours()):null;
 if(src('scheduled')?.running&&Date.now()-Date.parse(B.meta.scheduled.at)<360000)return last+' · 자동 확인 중';
 return last+' · 다음 '+(next?'':day===0||day>=5?'월요일 ':'내일 ')+String(next||hours[0]).padStart(2,'0')+':00';
}
function moneyData(){
 const windows=src('orders')?.windows||[];
 return {day:windows.find(w=>w.label==='오늘 실적'),month:windows.find(w=>w.label==='이번달 실적'),budget:src('budget')?.at(-1)};
}
const won=value=>Number.isFinite(value)?fmt(value)+'원':'–';
const prior=value=>typeof value==='object'?value?.prior:value;
function moneyStrip(){
 const {day,month,budget}=moneyData();
 if(!day&&!month&&!budget)return btn('nav','매출·비용 보기  ›',6,'flat');
 const monthName=m=>m?Number(m.slice(5,7))+'월':'월간';
 const items=[
  [day?stamp(day.curRange.to).slice(0,5)+' 매출 · '+(day.curRange.asOf||''):'일 매출',day?.current.sales],
  [monthName(month?.curRange.to)+' 누적 매출',month?.current.sales],
  [monthName(budget?.month)+' 총지출',budget?.total],
  ['지출 중 마케팅비',budget?.items.mkt]];
 return `<button class="moneyStrip" data-do="nav" data-id="6" aria-label="매출·비용 상세 보기">${items.map(([label,value])=>`<span><small>${esc(label)}</small><b>${won(value)}</b></span>`).join('')}<i>상세 보기　›</i></button>`;
}
function finance(updateCost=false){
 const {day,month,budget}=moneyData(),history=src('budget')||[];
 const cost=history.find(r=>r.month===costMonth)||budget;
 const sale=(label,w)=>{
  if(!w)return empty('매출 자료 없음');
  const v=w.current.sales,base=prior(w.comparisons.find(c=>c.yearsAgo===1)?.metrics.sales);
  const pct=base>0&&Number.isFinite(v)?(v/base-1)*100:null;
  return `<div class="salesLine"><small>${label} · ${esc(w.curRange.from.slice(5))} ~ ${esc(w.curRange.to.slice(5))}</small><b>${won(v)}</b>
   <span>전년 동기 ${pct==null?'비교 불가':`<strong class="${pct<0?'red':'green'}">${pct>0?'+':''}${pct.toFixed(1)}%</strong>`}</span>
   <p>주문 ${fmt(w.current.orders)}건　·　객단가 ${won(w.current.aov)}</p></div>`;
 };
 const chooser=cost?'<select id="costMonth" aria-label="지출 월">'+option(history.map(x=>x.month).reverse(),cost.month)+'</select>':'';
 const spending=cost?`<div class="expenseHead"><small>${esc(cost.month)} 총지출</small><b>${won(cost.total)}</b></div>`+
  Object.entries(cost.items).sort((a,b)=>b[1]-a[1]).map(([key,v])=>{
   const pct=cost.total>0?Math.max(0,Math.min(100,v/cost.total*100)):0;
   return `<div class="expenseRow ${key==='mkt'?'marketing':''}"><span>${expenseLabels[key]}</span><i><em style="width:${pct}%"></em></i><small>${pct.toFixed(1)}%</small><b>${won(v)}</b></div>`;
  }).join('')+`<p class="dim">예산운영 · KCP, 주계좌, 오프라인 합산　${stamp(B.meta.budget.at)} 조회</p>`:empty('지출 자료 없음');
 if(updateCost&&$('costDetail')){$('costDetail').innerHTML=spending;return}
 view.innerHTML=title('매출·비용','바나나몰 주문 매출과 비앤앤컴퍼니 지출입니다. 집계 범위가 달라 차액은 이익으로 계산하지 않습니다.')+
 '<div class="moneyGrid">'+box('바나나몰 매출',sale('하루',day)+sale('월 누적',month)+`<p class="dim">주문 통계 · ${esc(src('orders')?.asOf||'기준일 미확인')} 기준</p>`,btn('nav','실적 분석  ›',3,'flat'))+
 box('비앤앤컴퍼니 지출','<div id="costDetail">'+spending+'</div>',chooser)+'</div>'+
 '<div class="moneyLinks"><a href="https://song.bbnn.kr/orders" target="_blank" rel="noreferrer">주문 통계 ↗</a><a href="https://song.bbnn.kr/budget" target="_blank" rel="noreferrer">예산운영 ↗</a></div>';
}
view.addEventListener('change',e=>{if(e.target.id==='costMonth'){costMonth=e.target.value;finance(true)}});
// Only read local data after a scheduled slot. No browser-side upstream calls.
let checking=false;
let checkedSlot='';
function latestSlot(){
 const korea=new Date(Date.now()+9*3600000);
 if(korea.getUTCDay()===0||korea.getUTCDay()===6)return '';
 const local=korea.toISOString(),hour=korea.getUTCHours();
 const due=src('schedule')?.hours?.filter(n=>n<=hour).at(-1);
 return due?local.slice(0,11)+String(due).padStart(2,'0')+':00':'';
}
function canUpdate(){
 return B&&!document.hidden&&!panel.open&&!refreshing&&!chatBusy&&!document.activeElement?.matches('input,textarea,select,[contenteditable]');
}
async function readChanges(timed){
 if(checking||!canUpdate())return;
 const slot=latestSlot();
 const companyDue=slot&&checkedSlot!==slot&&!(src('scheduled')?.slot===slot&&!src('scheduled').running);
 if(timed&&!companyDue&&(!src('reportWatch')?.enabled||![7,8,calPage].includes(section)))return;
 checking=true;
 const before=B;
 try{
  const data=await api('/data');
  if(!canUpdate()||before!==B)return;
  const overdue=companyDue&&Date.now()-Date.parse(slot+':00+09:00')>600000;
  if(overdue)checkedSlot=slot;
  if(revision(data)!==lastRevision||(timed&&overdue&&(B.meta.company?.at||'')<slot)){
   const pos=['list','monthGrid','ordersScroll','agendaScroll','docRows'].map(k=>[k,document.querySelector('#'+k+',.'+k)?.scrollTop]);
   const expanded=view.querySelector('details[open]');
   if(expanded&&[7,8].includes(section))return;
   await load(data);
   for(const [k,y] of pos){const el=document.querySelector('#'+k+',.'+k);if(el&&y)el.scrollTop=y}
  }
 }catch{tell('업무실 연결을 확인하세요. 직전 자료를 표시합니다.')}finally{checking=false}
}
setInterval(()=>readChanges(true),60000);
let coreData,coreTeam='marketing',coreTab=0,coreWindow='이번달 실적',coreFind='',coreScope='active',coreTheme=-1,coreSeq=0;
const coreSummary=(s,n)=>'<span>'+esc(s)+' <b>'+fmt(n)+'</b></span>';
const coreActive=()=>coreData.rows.filter(t=>t.active&&t.group===coreTeam);
const coreTotal=(rows,k)=>rows.reduce((n,t)=>n+t[k],0);
const coreDiff=(v,b)=>Number.isFinite(v)&&b>0?((v/b-1)*100).toFixed(1)+'%':'–';
const coreUnit=(v,k)=>Number.isFinite(v)?fmt(v)+({sales:'원',visits:'회',signups:'명',orders:'건',aov:'원'}[k]||''):'–';
const coreLabels={sales:'주문 매출',orders:'주문 건수',aov:'주문당 평균 금액',visits:'쇼핑몰 방문',signups:'신규 가입'};
const coreAlert=t=>t.changed?tag('새 기록','mk'):'';
async function coreDesk(){
 const seq=++coreSeq;
 if(!coreData)view.innerHTML=empty('업무총괄 기록을 대조하고 있습니다.');
 try{
  const data=await api('/core');
  if(seq!==coreSeq||section!==8)return;
  coreData=data;drawCore();
 }catch(e){if(seq===coreSeq&&section===8)view.innerHTML=empty(e.message)}
}
function coreNumbers(){
 const windows=src('orders')?.windows||[],w=windows.find(x=>x.label===coreWindow)||windows[0];
 if(!w)return empty('조회된 주문 자료가 없습니다.');
 const comp=w.comparisons.find(x=>x.yearsAgo===1),value=k=>w.current[k],base=k=>prior(comp?.metrics?.[k]);
 const range=r=>r?[r.from,r.to].join(' ~ ')+(r.asOf?' '+r.asOf:''):'자료 없음';
 const ratio=(orders,visits)=>visits>0&&Number.isFinite(orders)?(orders/visits*100).toFixed(2):'–';
 const cards=Object.entries(coreLabels).map(([k,l])=>{
  const v=value(k),b=base(k),change=coreDiff(v,b);
  return '<div><small>'+l+'</small><strong>'+coreUnit(v,k)+'</strong><span class="'+(change.startsWith('-')?'fall':'')+'">'+(change!=='–'&&v>b?'+':'')+change+'</span> <small>전년 '+coreUnit(b,k)+'</small></div>'
 }).join('');
 const costs=src('budget')||[],last=costs.at(-1);
 const changes=['sales','orders','aov'].map(k=>{
  const v=value(k),b=base(k);
  if(!Number.isFinite(v)||!(b>0))return '';
  const change=Math.abs((v/b-1)*100).toFixed(1);
  return coreLabels[k]+' '+(v===b?'동일':(change==='0.0'?'0.1% 미만':change+'%')+(v>b?' 증가':' 감소'));
 }).filter(Boolean);
 return '<section class="coreNumbers calCard"><div class="between"><b>바나나몰 주문 실적</b><select aria-label="실적 기간" id="coreWindow">'+option(windows.map(x=>x.label),w.label)+'</select></div>'+
  '<div class="coreHeadline">'+(changes.length?'전년 대비 '+changes.join(', '):'전년 비교 자료가 없습니다.')+'</div>'+
  '<div class="coreBase">'+esc(range(w.curRange))+' 기준　·　기간을 바꾸면 주문 실적만 달라집니다.</div>'+
  '<details><summary>방문·가입·주문 수치와 전년 비교 보기</summary>'+
  '<div class="coreMetrics">'+cards+'</div><div class="coreBase">'+esc(range(w.curRange))+'　/　비교 '+esc(range(comp?.range))+
  '　·　방문 100회당 주문 '+ratio(base('orders'),base('visits'))+' → '+ratio(value('orders'),value('visits'))+'건</div>'+
  '<p>한 사람이 여러 번 방문할 수 있어 방문 100회당 주문 수와 고객 구매율은 다릅니다. 증감률은 (현재 값 ÷ 전년 값 − 1) × 100으로 계산합니다. 비교 기간은 업무총괄 기준이며 자료가 없으면 –로 표시합니다.</p>'+
  btn('nav','장기 추이 보기',3,'flat')+'</details>'+
  '<details><summary>회사 전체 마케팅비　'+esc(last?.month||'')+'　'+won(last?.items?.mkt)+'　·　월별 지출 보기</summary>'+
  '<p>비앤앤컴퍼니의 KCP·주계좌·오프라인 지출을 합친 금액입니다. 이번 달은 조회 시점까지 집계했습니다. 회사 전체 비용에는 다른 사업 비용도 포함될 수 있어 바나나몰 매출에서 이 금액을 빼면 쇼핑몰 이익을 알 수 없습니다.</p>'+
  table(['월','마케팅비','전체 지출','지출 중 비중'],costs.map(x=>[esc(x.month),won(x.items.mkt),won(x.total),x.total>0&&Number.isFinite(x.items.mkt)?(100*x.items.mkt/x.total).toFixed(1)+'%':'–']))+
  btn('nav','매출·비용 상세',6,'flat')+'</details></section>';
}
function coreReference(r){
 const [,id,kind,no]=r.match(/^(\d+)([rf])(\d+)$/);
 return btn('coreRef',(coreData.titles[id]||id).split(' (')[0]+' · '+(kind==='r'?'보고 ':'피드백 ')+no+'차',r,'coreRef '+(kind==='f'?'fb':''));
}
function coreGroup(group){
 if(!group)return empty('검토 자료가 없습니다.');
 return '<div class="reviewHead"><h2>'+esc(group.name)+'</h2><span>'+esc(group.description)+'</span></div>'+
 group.items.map(([title,fact,opinion,refs,type])=>{
  const brief=group.briefs?.[title];
  const links=refs.split(/\s+/).filter(Boolean);
  return '<article class="coreNote"><h3>'+esc(brief?.title||title)+'</h3>'+
   '<p>'+esc(brief?.fact||fact)+'</p>'+
   '<div class="coreAdvice"><b>에이메스 의견</b><span>'+esc(brief?.idea||opinion)+'</span></div>'+
   '<details><summary>상세 근거와 보고·피드백 '+links.length+'건 보기</summary>'+
   (brief?'<p>'+tag(type)+' '+esc(fact)+'</p><p><b>검토 의견</b> '+esc(opinion)+'</p>':'')+
   '<div class="coreRefs">'+links.map(coreReference).join('')+'</div></details></article>';
 }).join('');
}
function corePatterns(){
 const list=coreActive(),n=coreTotal(list,'feedback'),counts={};
 for(const t of list)counts[t.owner||'미지정']=(counts[t.owner||'미지정']||0)+1;
 return '<section class="corePatterns"><h3>회장 피드백에서 반복된 질문</h3><p>진행 업무의 피드백 '+n+'건을 주제별로 집계했습니다. 막대를 누르면 관련 업무와 원문을 확인할 수 있습니다.</p>'+
 coreData.themes.map((x,i)=>'<button data-do="coreTheme" data-id="'+i+'" title="'+esc(x.terms)+'"><span>'+esc(x.name)+'</span><i><u style="width:'+(n?100*x.count/n:0)+'%"></u></i><b>'+x.count+'건 · '+x.tasks+'개 업무</b></button>').join('')+
 '<p>같은 글에서 한 주제는 한 번만 세며 주제 간 중복은 허용합니다. 반복 언급 횟수로 미수행 여부를 판단하지 않습니다.</p><p>등록 담당　'+Object.entries(counts).sort((a,b)=>b[1]-a[1]).map(([k,v])=>esc(k)+' '+v+'건').join('　')+'</p></section>';
}
function coreLedger(){
 const filters=coreTeam==='web'?{active:'진행',done:'종료',all:'전체'}:{active:'진행',done:'종료',all:'전체',related:'연관 업무'};
 const theme=coreData.themes[coreTheme];
 return '<div class="reviewHead"><h2>전체 업무와 보고 이력</h2><span>등록된 기한이 빠른 순서입니다. 기한이 지나도 이미 처리한 업무가 있을 수 있습니다.</span></div>'+
 '<div class="coreFilters"><div class="switch">'+Object.entries(filters).map(([k,v])=>btn('coreScope',v,k,coreScope===k?'on':'')).join('')+'</div><input id="coreFind" type="search" aria-label="업무 검색" placeholder="업무명 · 담당자 검색" value="'+esc(coreFind)+'"></div>'+
 (theme?'<div class="coreHint">'+esc(theme.terms)+' '+btn('coreScope','필터 해제 ×','active','flat')+'</div>':'')+
 '<div id="coreRows"></div>';
}
function coreRows(){
 const node=$('coreRows');if(!node)return;
 const list=coreData.rows.filter(t=>coreScope==='related'?t.group==='related':t.group===coreTeam&&(coreScope==='all'||t.active===(coreScope==='active')))
  .filter(t=>coreTheme<0||t.hits[coreTheme]).filter(t=>(t.title+' '+t.owner).toLowerCase().includes(coreFind.trim().toLowerCase()));
 const stat=coreTheme>=0?'해당 피드백 '+list.reduce((n,t)=>n+t.hits[coreTheme],0)+'건 · 원문에서 ●로 표시':'보고 '+coreTotal(list,'reports')+'건　·　피드백 '+coreTotal(list,'feedback')+'건';
 node.innerHTML='<p class="coreHint">'+list.length+'개 업무　·　'+stat+(coreScope==='related'?'　·　검토일에 별도 확인한 유관 부서 자료':'')+'</p>'+
  (list.map(t=>'<button class="coreTask" data-do="coreItem" data-id="'+esc(t.id)+'"><span class="'+(t.active&&t.due&&t.due<B.today?'red':'')+'">'+esc(t.due||'기한 미정')+'</span><div><b>'+esc(t.title)+'</b> '+coreAlert(t)+'<small>'+esc(t.owner||'미지정')+'　보고 '+t.reports+' · 피드백 '+t.feedback+(coreTheme>=0?' · 해당 '+t.hits[coreTheme]+'건':'')+'</small></div>'+
  tag(!t.last?'회차 없음':(t.kind==='feedback'?'피드백 ':'보고 ')+t.round+'차',t.kind==='feedback'?'wd':'ok')+'</button>').join('')||empty('조건에 맞는 업무가 없습니다.'));
}
function drawCore(){
 const web=coreTeam==='web',groups=coreData[coreTeam],all=coreData.rows.filter(t=>t.group===coreTeam),active=coreActive();
 const changed=all.filter(t=>t.changed);
 const nav=groups.map(g=>g.name).concat('전체 업무와 보고 이력');
 const total=coreTotal(all,'reports')+coreTotal(all,'feedback');
 const note='업무총괄 확인 '+stamp(B.meta.company?.at)+'　·　업무별 검토 기준 '+stamp(coreData.reviewed);
 const top=title('핵심업무관리',note,'<div class="switch">'+btn('coreTeam','마케팅팀','marketing',web?'':'on')+btn('coreTeam','웹디자인팀','web',web?'on':'')+'</div>');
 view.innerHTML='<div class="coreDesk">'+top+(web?'':coreNumbers())+
 '<div class="coreLayout"><div class="coreSide calCard"><div class="coreCount"><b>'+all.length+'개 업무</b><small>진행 '+active.length+' · 종료 '+(all.length-active.length)+'</small>'+
 '<div>'+coreSummary('보고',coreTotal(all,'reports'))+coreSummary('피드백',coreTotal(all,'feedback'))+'</div></div>'+
 nav.map((l,i)=>btn('coreNav',l,i,i===coreTab?'picked':'')).join('')+
 '<details><summary>집계 범위</summary><p>업무총괄에서 팀 업무실이 업무명·담당자로 분류한 기록 '+total+'건입니다. 회차 없는 업무도 목록에 포함합니다. '+(web?'제출 보고에 근거한 요약입니다.':'마케팅 협업 건이 포함됩니다. 별도 연관 업무와 웹팀 자료는 이 수치에서 제외합니다.')+' 첨부 원본과 매체 계정의 원장까지 검증한 수치는 아닙니다.</p></details></div>'+
 '<section class="coreMain calCard">'+(changed.length?'<details class="coreUpdate"><summary>검토 후 업무총괄에서 변경된 업무 '+changed.length+'건 보기</summary>'+changed.map(t=>btn('coreItem',t.title,t.id,'flat')).join('')+'</details>':'')+
 (coreTab===groups.length?coreLedger():coreGroup(groups[coreTab])+
 (!web&&coreTab===groups.length-1?corePatterns():'')+
 (!web&&coreTab===0?'<div class="coreUpcoming"><h3>피드백 후 확인할 업무</h3>'+active.filter(t=>t.kind==='feedback').slice(0,5).map(t=>btn('coreItem',(t.due?mmdd(t.due):'기한 미정')+'　'+t.title,t.id,'flat')).join('')+'</div>':''))+
 '</section></div></div>';
 coreRows();
}
async function coreAction(op,id){
 if(op==='coreRef'){
  const x=await api('/core?ref='+encodeURIComponent(id)),s=x.stage;
  return popup(x.title,'<p class="dim">'+(s.kind==='report'?'보고 ':'피드백 ')+esc(s.round)+'차　'+esc(s.created_at)+' · 검토 당시 원문</p><article class="block coreOriginal">'+esc(s.content)+'</article>');
 }
 if(op==='coreItem'){
  const x=await api('/core?id='+encodeURIComponent(id)),info=x.info;
  const terms=coreData.themes[coreTheme]?.terms.split(' · ')||[];
  const stages=[...(info.stages||[])].sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));
  const summary=[info.detail,info.summary,info.plan].filter(Boolean).join('\n\n');
  return popup(x.title,'<div class="roundStack">'+(summary?reportFold('지시·계획',summary,'<div class="block">'+esc(summary)+'</div>'):'')+
   (stages.map(s=>reportFold((s.kind==='feedback'?'피드백 ':'보고 ')+s.round+'차',
    (s.kind==='feedback'&&terms.some(v=>s.content?.includes(v))?'● ':'')+(s.content||'내용 없음'),
    '<small>'+esc(s.created_at)+'</small><div class="block">'+esc(s.content)+'</div>',s.kind==='feedback'?'reply':'submitted',s.created_at)).join('')||empty('등록된 보고·피드백 회차가 없습니다.'))+'</div>');
 }
 if(op==='coreTeam'){coreTeam=id;coreTab=0}
 if(op==='coreNav')coreTab=Number(id);
 coreFind='';coreTheme=-1;coreScope=op==='coreScope'?id:'active';
 if(op==='coreTheme'){coreTab=coreData[coreTeam].length;coreTheme=Number(id)}
 drawCore();
 if(op!=='coreScope')window.scrollTo(0,0);
}
view.addEventListener('input',e=>{if(e.target.id==='coreFind'){coreFind=e.target.value;coreRows()}});
view.addEventListener('change',e=>{if(e.target.id==='coreWindow'){coreWindow=e.target.value;drawCore()}});

function stats(){
 const data=src('orders'),w=data?.windows[period],y=src('yearly'),series=y?.metrics[metric];
 const change=(v,b)=>{if(v==null||!b)return '비교값 없음';const r=100*(v/b-1);return `<span class="${r<0?'red':'green'}">${r>0?'+':''}${r.toFixed(1)}%</span>`};
 let body='';
 if(w){
 const prev=w.comparisons.find(x=>x.yearsAgo===1);
 body=`<div class="box">${head('바나나몰 실적',`<select id="period" aria-label="비교 기간">${data.windows.map((x,i)=>'<option value="'+i+'" '+(period===i?'selected':'')+'>'+esc(x.label)+'</option>').join('')}</select>`)}
 <div class="statGrid">${Object.entries(metrics).map(([k,n])=>`<div><small>${n}</small><strong class="num">${amount(w.current[k],k)}</strong><small>전년 동기　${change(w.current[k],prior(prev?.metrics[k]))}</small></div>`).join('')}</div>
 <div class="pad"><p class="dim">${esc(w.curRange.from)} ~ ${esc(w.curRange.to)} · ${esc(data.asOf)} 기준</p><details class="topspace"><summary>연도별 같은 기간 비교</summary>${table(['비교',...Object.values(metrics)],w.comparisons.map(a=>[esc(a.label),...Object.keys(metrics).map(k=>amount(prior(a.metrics[k]),k))]))}</details></div></div>`;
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
 const run=src('scheduled');
 const history=src('scheduledHistory')||[];
 const outcome=r=>r.error?esc(r.error):r.running?(Date.now()-Date.parse(r.at)>360000?'완료 미확인':'확인 중'):
  '업무 변경 '+fmt(r.changed)+'건'+(r.unavailable?.length?' · '+esc(r.unavailable.join(', '))+' 갱신 실패':'')+(r.faults?' · 세부 이력 누락 '+fmt(r.faults)+'건':'');
 const log=history.length?'<details><summary>최근 예약 확인 기록 · '+history.length+'회</summary>'+
  history.map(r=>'<p class="sub">'+esc(stamp(r.slot))+'　'+outcome(r)+'</p>').join('')+'</details>':'';
 const schedule=src('schedule')?box('업무총괄 자동 확인',
  '<p>평일 (월~금)　'+src('schedule').hours.map(h=>String(h).padStart(2,'0')+':00').join(' · ')+'</p>'+
  '<p class="sub">'+(run?stamp(B.meta.scheduled.at)+'　'+outcome({...run,at:B.meta.scheduled.at}):'첫 예약 확인 대기 중')+'</p>'+log):'';
 view.innerHTML=title('업데이트','원본에서 새로 확인되거나 변경된 업무입니다. 확인 처리는 이 업무실에만 기록됩니다.')+
 schedule+
 '<div class="stack">'+box('원본 연결',`<p>업무총괄　${stamp(B.meta.company?.at)} · 전체 ${(c?.counts||[]).reduce((a,b)=>a+b,0)}건 중 관련 업무 ${c?.selected||0}건</p><p class="sub">비앤앤컴퍼니의 업무명과 원 담당자로 두 팀의 업무를 분류합니다. 직접 배정한 내용은 원본 갱신 후에도 유지됩니다.</p><hr class="rule"><p>웹디자인 보고서　${stamp(B.meta.design?.at)} · 최근 8일 조회</p><p class="sub">마케팅 전용 채널별 매출·재고는 별도 로그인 항목입니다. 실적 분석에는 업무총괄의 주문 통계가 표시됩니다.</p>`)+
 '<section class="box">'+head('미확인 '+a.length+'건')+(a.map(listRow).join('')||empty('모두 확인했습니다.'))+'</section></div>'
}
function chat(text=''){
 popup('에이메스에게 요청',`<p class="dim">아래 문장을 에이메스 오피스 채팅에 보냅니다. 발송을 요청하면 실제로 전달될 수 있습니다. 받는 사람과 내용을 확인하세요.</p>
 <form id="chat" class="stack"><textarea name="message" rows="6" required maxlength="6000" placeholder="팀 업무실에서 오늘 보고할 업무를 정리해줘">${esc(text)}</textarea><footer><button class="primary" ${chatBusy?'disabled':''}>에이메스에게 보내기</button></footer></form>
 <div class="chatText block" id="reply">${esc(chatBusy?'답변을 기다리는 중입니다.':chatAnswer||'예시  ·  팀 업무실에서 미배정 업무를 기한순으로 보여줘')}</div>`)
}
async function action(op,id){
 if(op.startsWith('core'))return coreAction(op,id);
 if(op.startsWith('doc'))return docAction(op,id);
 if(op==='close'){panel.close();return}
 if(op==='schedule'){team=id;section=calPage;calFilter='전체';owner=query='';filter='진행 업무';render();window.scrollTo(0,0);return}
 if(op==='month'){monthMove(+id);calendar();return}
 if(op==='today'){chooseDay(B.today);calendar();return}
 if(op==='calFilter'){calFilter=id;calendar();return}
 if(op==='day'||op==='agenda'){
  chooseDay(id);calendar();
  if(op==='agenda')popup(dateCaption(id)+' 일정',agendaRows(id)+'<div class="calAdd">'+btn('create','＋ 업무',id)+btn('leave','＋ 연차·반차')+'</div>');
  return
 }
 if(op==='daily'){if(panel.open)panel.close();reportDay=id;section=1;render();window.scrollTo(0,0);return}
 if(op==='leave')return leaveForm(id);
 if(op==='nav'){if(+id===7&&section!==7){docFilter=reportTeam='전체';docTerm=''}section=+id;focusId='';render();window.scrollTo(0,0);return}
 if(op==='team'){team=id;focusId='';render();return}
 if(op==='filter'){filter=filter===id?'진행 업무':id;query=owner=focusId='';render();return}
 if(op==='clear'){team='전체';filter='진행 업무';owner=query=focusId='';render();return}
 if(op==='focus'){if(section===4||id===focusId||innerWidth<=1030)return detail(id);focusId=id;drawList();return}
 if(op==='detail')return detail(id);
 if(op==='result'){if(panel.open&&$('assign')?.dataset.modified){tell('변경 내용을 먼저 저장하세요.');return}return result(id)}
 if(op==='create'){popup('새 업무 등록',form({team:team==='전체'?'마케팅':team,state:'미배정',start:section===calPage?selectedDay:B.today}));return}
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
  if(f.id.startsWith('doc'))return await saveDoc(f,vals);
  if(f.id==='chat'){
   if(chatBusy)return;
   chatBusy=true;$('reply').textContent='에이메스가 확인 중입니다. 오피스에서도 진행 상황을 볼 수 있습니다.';
   try{const r=await api('/action',{op:'chat',message:vals.message});chatAnswer=r.answer;if($('reply'))$('reply').textContent=chatAnswer;await load()}
   finally{chatBusy=false;if($('chat'))$('chat').querySelector('button').disabled=false}
   return
  }
  if(f.id==='leaveForm'){
   const name=vals.owner.trim();
   if(!name||name.includes(','))throw Error('팀원 한 명의 이름을 입력하세요.');
   if(vals.start>vals.due)throw Error('종료일을 시작일 이후로 지정하세요.');
   if(vals.kind!=='연차'&&vals.start!==vals.due)throw Error('반차는 하루 단위로 등록하세요.');
   if(!vals.cancel&&B.leaves.some(t=>t.id!==id&&t.state!=='보류'&&t.team===vals.team&&t.owner===name&&t.start<=vals.due&&t.due>=vals.start&&
     (vals.kind==='연차'||leaveKind(t)==='연차'||leaveKind(t)===vals.kind)))throw Error('같은 기간에 등록된 연차·반차를 확인하세요.');
   await api('/action',{op:id?'assign':'create',id,rev:+f.dataset.rev,team:vals.team,owner:name,
    title:'['+vals.kind+'] '+name,start:vals.start,due:vals.due,instruction:vals.instruction,state:vals.cancel?'보류':'진행 중'});
   chooseDay(vals.start);calFilter='전체';if(team!=='전체')team=vals.team;
  }
  else if(f.id==='people'){await api('/action',{op:'people',team:id,members:vals.members.split(/[\n,]+/).map(s=>s.trim()).filter(Boolean)})}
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
   if(!id&&section===calPage){chooseDay(vals.start||vals.due||B.today);calFilter='전체';if(team!=='전체'&&vals.team!=='공동')team=vals.team}
   else if(!id){section=0;filter='전체 기록';team='전체';owner=query=''}
  }
  panel.close();await load();tell('업무실에 저장했습니다.')
 }catch(ex){tell(ex.message)}
 finally{submit.disabled=false;delete f.dataset.busy}
});
load().catch(()=>view.innerHTML=empty('업무 자료를 열 수 없습니다. 오피스 연결을 확인하고 새로고침하세요.'));

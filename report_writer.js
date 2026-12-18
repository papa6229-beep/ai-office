'use strict';
const $=id=>document.getElementById(id);
const e=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const unique=a=>[...new Set(a)];
const options=(a,v)=>a.map(x=>`<option ${x===v?'selected':''} value="${e(x)}">${e(x)}</option>`).join('');
const button=(action,label,cls='')=>`<button data-act="${action}" class="${cls}">${e(label)}</button>`;
const field=(key,v,n=3)=>`<textarea rows="${n}" data-key="${key}">${e(v)}</textarea>`;
let data,token,d,idx=0,tab=0,dirty=false,track='',filter='전체',timer,busy=false;
const kinds=['기보고','보완','신규','확인 필요'];
const rows=()=>d.rows;
const scope=()=>rows().filter(r=>!track||r.track===track);
const openRow=r=>r.need.trim()&&!r.verified;
const ref=r=>data.refs[r.ref];
const mark=()=>{dirty=true;$('status').textContent='저장 전';$('save').disabled=false};
function notify(s){
 clearTimeout(timer);$('toast').textContent=s;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,4000);
}
async function post(url,params){
 const res=await fetch('/'+url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...params,token})});
 if(res.ok&&url==='word')return res.blob();
 const a=await res.json();if(!res.ok)throw Error(a.error||'다시 열어 주세요.');return a;
}
async function load(id,text='',key=''){
 if(busy)return;
 if(dirty&&!confirm('저장하지 않은 수정을 버리고 이동할까요?')){$('cases').value=data.id;return}
 busy=true;$('app').inert=true;$('cases').disabled=true;$('save').disabled=true;
 try{
  data=await post('open',{id,text,key});d=data.draft;dirty=false;idx=tab=0;track='';filter='전체';
  if(key)tab=2;
  history.replaceState(null,'','#'+encodeURIComponent(data.id)+(key?'/'+data.key:''));
  $('cases').innerHTML=data.cases.map(c=>`<option value="${e(c.id)}" ${c.id===data.id?'selected':''}>${e(c.title)}</option>`).join('');
  $('status').textContent=data.rev?'저장본 · '+data.rev+'차':'자동 작성 · 저장 전';
  $('source').close();$('app').hidden=false;evData=null;draw();readEvidence();
 }catch(err){notify(err.message);if(!data)$('status').textContent=err.message;else $('cases').value=data.id}
 finally{busy=false;$('app').inert=false;$('cases').disabled=false;$('save').disabled=!data}
}
async function save(){
 if(busy)return;
 busy=true;$('app').inert=true;$('save').disabled=true;$('cases').disabled=true;
 try{
  const {id,key,rev,source,text}=data;
  const saved=await post('save',{id,key,rev,source,text,draft:d});
  data.rev=saved.rev;dirty=false;$('status').textContent='저장본 · '+data.rev+'차';
  data.versions=[{key,rev:data.rev,updated:'방금'},...data.versions.filter(x=>x.key!==key)];
  notify('초안을 저장했습니다. 최종본은 그대로 유지됩니다.');
 }catch(err){notify(err.message)}
 finally{busy=false;$('app').inert=false;$('cases').disabled=false;$('save').disabled=false}
}
function source(){
 $('history').innerHTML=`<label>수신 메시지 또는 업무실 요청<select id="choice"><option value="">현재 대조 중인 원문</option>${data.choices.map((x,i)=>`<option value="${i}">${e(x.label)}</option>`).join('')}</select></label>
 <label>추가 지시를 붙여 넣거나 위에서 선택하세요<textarea rows="10" id="raw" maxlength="30000">${e(data.text)}</textarea></label>
 ${button('analyze','최종본과 대조하기','primary')} ${button('latest','최신 요청 열기')}
 <h3>저장한 요청별 초안</h3>${data.versions.map((x,i)=>button('v'+i,x.updated+' · '+x.rev+'차'+(x.key===data.key?' · 현재':''))).join(' ')||'아직 저장된 초안이 없습니다.'}
 <h3>요청과 답변</h3>${data.messages.map(x=>`<details><summary>${e(x.when)} · ${e(x.label)}　${e(x.body.slice(0,32))}</summary><p>${e(x.body)}</p></details>`).join('')}`;
 $('source').showModal();
}
function draw(){
 const count=scope().filter(openRow).length;
 const tracks=unique(rows().map(x=>x.track));
 $('top').innerHTML=`<div class="heading"><div><small>보고서 관리　 /　 보완 요청</small><h1>${e(data.title)}</h1>
 <div class="muted">${e(data.warning||'전달 최종본　'+data.name)}</div></div><div>${button('source','원문 · 이력')} ${button('new','＋ 새 지시 대조','primary')}</div></div>
 <div class="bar"><strong>요청 ${scope().length}건</strong>${kinds.map(k=>`<span>${k} <b>${scope().filter(r=>r.kind===k).length}</b></span>`).join('')}<span class="pending">자료 대기 <b>${count}</b></span>
 <select id="track" aria-label="보고 범위"><option value="">전체 일정</option>${options(tracks,track)}</select></div>
 ${data.plan.length?`<details><summary>약속한 일정　${e(data.plan.filter(p=>p.kind.includes('보고')).map(p=>p.date.slice(5)+' '+p.kind).join('　 /　 '))}</summary>${data.plan.map(p=>`<p>${e([p.date,p.title,p.detail].join(' · '))}</p>`).join('')}</details>`:''}`;
 $('tabs').innerHTML=['요청 대조','부서별 자료 요청','보고서 초안','제출 전 검토','원자료 · 통계'].map((v,i)=>button('tab'+i,'0'+(i+1)+'　'+v,tab===i?'current':'')).join('');
 $('panel').innerHTML=[compare,letters,preview,review,evidence][tab]();
 const sel=$('list')?.querySelector('.selected');
 if(sel)$('list').scrollTop=sel.offsetTop-60;
}
function compare(){
 const visible=scope().filter(r=>filter==='전체'||r.kind===filter||(filter==='자료 대기'&&openRow(r)));
 if(!visible.includes(rows()[idx]))idx=rows().indexOf(visible[0]);
 const r=rows()[idx],a=r&&ref(r);
 let previous='';
 const list=visible.map(x=>{
  const num=rows().indexOf(x),title=previous===x.group?'':`<h4>${e(x.group)}</h4>`;
  previous=x.group;
  return title+`<button data-act="item${num}" class="row ${num===idx?'selected':''}"><span><i class="k${kinds.indexOf(x.kind)}">${e(x.kind)}</i> ${e(ref(x)?.loc||'근거 미지정')}　${openRow(x)?'• 자료 대기':''}</span><b>${e(x.request.split('\n')[0])}</b></button>`;
 }).join('');
 return `<div class="split"><aside><div class="line"><b>요청 항목 · ${visible.length}</b><select id="filter">${options(['전체',...kinds,'자료 대기'],filter)}</select></div>
 <div id="list">${list||'이 조건의 요청이 없습니다.'}</div></aside>
 <article>${!r?'다른 필터를 선택하세요.':`<div class="line"><small>${e(r.group)}</small>${button('next','다음 항목 →')}</div>
 <p class="request">${e(r.request)}</p>
 <div class="fields"><label>판정<select data-key="kind">${options(kinds,r.kind)}</select></label><label>자료 담당 후보<input data-key="team" value="${e(r.team)}"></label><label>보고 구분<input data-key="track" value="${e(r.track)}"></label></div>
 <div class="proof"><strong>기존 제출 근거　${e(a?.loc||'미지정')}</strong>
 <p>${e(a?.text||'일치하는 근거가 확인되지 않았습니다.')}</p>
 <details><summary>근거 선택 · 원문 검색</summary><input id="search" placeholder="검색어 입력"><div id="refs">${refs('')}</div></details></div>
 <div class="line"><b>연결 근거 ${r.evidence?.length||0}건</b>${button('tab4','원자료 · 통계에서 인용')}</div>${attached(r)}
 <label>보고서에 들어갈 답변${field('answer',r.answer,5)}</label>
 <label>부서에 확인할 자료${field('need',r.need,2)}</label>
 <label class="check"><input type="checkbox" data-key="verified" ${r.verified?'checked':''}> 자료 확인 및 답변 반영 완료</label>
 <details><summary>업무실 참고 자료 · 전사 수치는 개별 업무 성과와 구분</summary>${data.facts.map((v,i)=>`<p>${e(v)} ${button('fact'+i,'답변에 추가')}</p>`).join('')||'관련 자료가 없습니다.'}</details>`}</article></div>`;
}
function refs(term){
 return button('ref-1','근거 해제')+data.refs.map((a,i)=>a.text.includes(term)?button('ref'+i,a.loc+'　'+a.text,'excerpt'):'').join('');
}
function requests(){
 const teams=new Map();
 for(const r of scope().filter(openRow)){
  const key=r.team||'담당 확인';if(!teams.has(key))teams.set(key,[]);
  teams.get(key).push('['+r.track+'] '+r.need);
 }
 return [...teams].map(([team,list])=>({team,body:'안녕하세요. '+data.title+' 관련 자료 확인을 부탁드립니다.\n\n'+unique(list).map((s,i)=>(i+1)+'. '+s).join('\n\n')+'\n\n회신 시 기준일과 근거 자료를 함께 부탁드립니다. 미확정 항목은 확인 가능한 시점을 알려주세요. 감사합니다.'}));
}
function letters(){
 const items=requests();
 return `<article><h2>자료 요청문 · ${items.length}개 그룹</h2><p>담당자는 제안입니다. 필요한 문안만 복사해 사용하세요. 자동 발송하지 않습니다.</p>${items.map((x,i)=>`<div class="letter"><div class="line"><b>${e(x.team)}</b>${button('letter'+i,'문안 복사')}</div><p>${e(x.body)}</p></div>`).join('')||'대기 중인 자료가 없습니다.'}</article>`;
}
function report(){
 const list=scope(),brief=track&&track.includes('별도');
 let body=[brief?d.brief:d.intro],prev='';
 for(const x of list){
  if(x.group!==prev)body.push('■ '+x.group);
  prev=x.group;
  if(x.request.trim()!==x.group.trim())body.push('요청　'+x.request);
  body.push(x.answer.trim()||'[답변 미작성] '+x.request);
  if(ref(x))body.push('근거　기존 제출본 '+ref(x).loc);
  for(const f of x.evidence||[]){
   const figures=f.text.match(/\d[\d,]*(?:\.\d+)?%?/g)||[];
   const existing=new Set(x.answer.match(/\d[\d,]*(?:\.\d+)?%?/g)||[]);
   const covered=f.kind==='계산값'&&figures.length>=3&&figures.every(v=>existing.has(v));
   if(!covered&&!x.answer.includes(f.text))body.push(f.text);
   body.push('근거　'+cite(f));
  }
  if(openRow(x))body.push('확인 대기　'+(x.team||'담당 미정')+' · '+x.need);
 }
 body.push(d.close);
 return {title:d.title+(track?' · '+track:''),body:body.filter(Boolean).join('\n\n')};
}
function preview(){
 const intro=track&&track.includes('별도')?'brief':'intro';
 return `<div class="split"><aside><h3>초안 편집</h3><label>보고 제목<input data-main="title" value="${e(d.title)}"></label><label>보고 요지<textarea rows="6" data-main="${intro}">${e(d[intro])}</textarea></label><label>마무리<textarea rows="4" data-main="close">${e(d.close)}</textarea></label>
 <p>항목별 답변은 요청 대조에서 수정합니다. 자료 대기 표시는 Word 파일에도 남습니다.</p>${button('tab0','항목 수정')} ${button('tab3','제출 전 검토')}</aside>
 <article><div class="line"><b>미리보기 · ${scope().length}건</b><div>${button('copy','전체 복사')} ${button('html','웹 초안 받기')} ${button('word','Word 초안 받기','primary')}</div></div><div id="paper">${paper()}</div></article></div>`;
}
function paper(){
 const a=report();
 return '<h2>'+e(a.title)+'</h2>'+a.body.split('\n\n').map(s=>s.startsWith('■ ')?'<h3>'+e(s.slice(2))+'</h3>':'<p class="'+(s.startsWith('확인 대기')?'wait':s.startsWith('근거　')?'cite':'')+'">'+e(s)+'</p>').join('');
}
function review(){
 const issues=[];
 for(const r of scope()){
  const why=[];
  if(evData&&r.evidence?.some(f=>f.source==='일일업무보고서'&&!evData.facts.some(v=>v.id===f.id)))why.push('저장한 근거와 현재 집계 비교 필요');
  if(!r.evidence?.length&&/\d[\d,.]*\s*(건|명|편|개|원|분|%)/.test(r.answer)&&!ref(r))why.push('수치 근거 없음');
  if(r.evidence?.some(f=>f.source==='전사 통계'))why.push('전사 수치 적용 범위');
  if(!r.answer.trim())why.push('답변 누락');
  if(r.kind==='기보고'&&!ref(r))why.push('기보고 근거 누락');
  if(r.kind==='확인 필요')why.push('판정 필요');
  if(openRow(r))why.push('자료 대기');
  if(r.need&&(!r.team||r.team==='담당 확인'))why.push('담당 미정');
  if(/추가 확인이 필요합니다|미확정|확인 전|미작성/.test(r.answer))why.push('잠정 문구');
  if(why.length)issues.push(button('fix'+rows().indexOf(r),why.join(' · ')+'　'+r.request.slice(0,60),'excerpt'));
 }
 const answers=scope().map(x=>x.answer).join('\n');
 return `<div class="split"><aside><h2>점검할 항목 ${issues.length}건</h2><p>선택하면 해당 답변으로 이동합니다.</p>${issues.join('')||'자동 점검에서 누락을 찾지 못했습니다.'}</aside>
 <article><h2>예상 후속 질문</h2>${report().body.includes('[확인 필요]')?'<p class="wait">보고 요지에 미해결 질문이 남아 있습니다.</p>':''}<p>이 건에 누적된 요청에서 주제별 언급 횟수를 집계했습니다. 키워드 일치는 검토 단서이며 사실 검증은 별도로 필요합니다.</p>
 ${data.checks.map((x,i)=>`<div class="question"><small>${e(x.name)} · 요청 ${x.count}건</small><p>${e(x.question)}</p><b>${new RegExp(x.pattern).test(answers)?'관련 표현 있음 · 근거 확인':'답변에 관련 표현 없음'}</b>　${button('addcheck'+i,'초안에 표시')}</div>`).join('')}
 ${button('tab2','초안으로 이동','primary')}</article></div>`;
}
document.addEventListener('input',ev=>{
 const el=ev.target,k=el.dataset.key,m=el.dataset.main;
 if(el.id==='search')$('refs').innerHTML=refs(el.value);
 if(m){d[m]=el.value;mark();$('paper').innerHTML=paper()}
 if(k){
  const r=rows()[idx];
  r[k]=el.type==='checkbox'?el.checked:el.value;
  if(k==='need'){r.verified=false;document.querySelector('[data-key=verified]').checked=false}
  mark();
 }
});
document.addEventListener('change',ev=>{
 const el=ev.target,v=el.value;
 if(el.id==='choice')$('raw').value=v===''?data.text:data.choices[+v].text;
 if(el.id==='filter'){filter=v;draw()}
 if(el.id==='track'){track=v;filter='전체';draw()}
 if(el.id==='cases')load(v);
 if(el.id==='evTarget'){idx=Number(v);draw()}
 if(el.dataset.key==='track'&&track)track=v;
 if(['verified','kind'].includes(el.dataset.key))draw();
 if(['track','need'].includes(el.dataset.key)){
  const top=$('top');top.querySelector('.pending b').textContent=scope().filter(openRow).length;
  const tracks=unique(rows().map(x=>x.track).filter(Boolean));
  $('track').innerHTML='<option value="">전체 일정</option>'+options(tracks,track);
 }
});
document.addEventListener('click',async ev=>{
 const act=ev.target.closest('[data-act]')?.dataset.act;
 if(!act||busy)return;
 const n=Number(act.match(/-?\d+$/)?.[0]),r=rows()[idx];
 try{
  if(evidenceAction(act,n))return;
  if(act==='source')return source();
  if(act==='new'){source();$('raw').value='';$('raw').focus();return}
  if(act==='latest')return load(data.id);
  if(act==='analyze'){
   if(!$('raw').value.trim()){$('raw').focus();$('raw').placeholder='새로 받은 지시를 입력해 주세요.';return}
   const value=$('raw').value;$('source').close();return load(data.id,value)
  }
  if(act.startsWith('v'))return load(data.id,'',data.versions[n].key);
  if(act.startsWith('letter')||act==='copy'){
   const a=report();await navigator.clipboard.writeText(act==='copy'?a.title+'\n\n'+a.body:requests()[n].body);return notify('복사했습니다.');
  }
  if(act==='html'){
   const html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+e(d.title)+'</title><style>body{max-width:850px;margin:auto;padding:4vw;font:17px/1.8 system-ui;color:#19324b;overflow-wrap:anywhere}h3{border-top:2px solid #177463;padding-top:1em;margin-top:2em}p{white-space:pre-wrap}.cite{color:#426080;font-size:14px}.wait{background:#fff3dc;padding:1em}</style><body>'+paper()+'</body></html>';
   const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([html],{type:'text/html;charset=utf-8'}));a.download='초안_'+d.title.replace(/[\\/:*?"<>|]/g,'_').slice(0,90)+'.html';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);return;
  }
  if(act==='word'){
   const a=report(),url=URL.createObjectURL(await post('word',a)),link=document.createElement('a');
   link.href=url;link.download='초안_'+a.title.replace(/[\\/:*?"<>|]/g,'_').slice(0,90)+'.docx';link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);return;
  }
  if(act.startsWith('tab'))tab=n;
  if(act.startsWith('item'))idx=n;
  if(act.startsWith('fix')){idx=n;tab=0;filter='전체'}
  if(act.startsWith('addcheck')){
   const x=data.checks[n],a=track&&track.includes('별도')?'brief':'intro';
   const note='[확인 필요] '+x.question;
   if(!(d[a]||'').includes(note)){d[a]=((d[a]||'')+'\n'+note).trim();mark()}
   notify('보고 요지에 확인할 질문을 표시했습니다.');
  }
  if(act.startsWith('ref')){
   const old=ref(r),line=old&&'기존 보고서 '+old.loc+'에 다음과 같이 보고했습니다.\n'+old.text;
   r.ref=n;
   if(old&&r.answer.startsWith(line)){
    r.answer=((ref(r)?'기존 보고서 '+ref(r).loc+'에 다음과 같이 보고했습니다.\n'+ref(r).text:'')+r.answer.slice(line.length)).trim();
   }
   r.verified=false;mark()
  }
  if(act.startsWith('fact')){r.answer+='\n'+data.facts[n];mark()}
  if(act==='next'){
   const ids=[...$('list').querySelectorAll('.row')].map(el=>+el.dataset.act.slice(4));
   idx=ids[(ids.indexOf(idx)+1)%ids.length];
  }
  draw();if(act.startsWith('tab')||act.startsWith('fix')||act.startsWith('item')||act==='next')window.scrollTo(0,0);
 }catch(err){notify(err.message)}
});
$('save').onclick=save;
window.addEventListener('beforeunload',ev=>{if(dirty){ev.preventDefault();ev.returnValue=''}});
fetch('/session').then(r=>r.json()).then(x=>{token=x.token;const [id,key]=location.hash.slice(1).split('/');load(decodeURIComponent(id),'',key||'')}).catch(()=>{$('status').textContent='연결을 확인해 주세요.'});

// Each citation freezes its source, period, formula and value for the saved draft.
let evData=null,evLoading=false,evSource='',evError='',evSeq=0;
function cite(f){
 return [f.kind,f.source,f.day,f.loc,f.formula,f.url].filter(Boolean).join(' · ');
}
function attached(r){
 return (r.evidence||[]).map((f,i)=>`<div class="evnote"><b>${e(f.kind)} · ${e(f.loc)}</b><p>${e(f.text)}</p><small>${e(cite(f))}</small> ${button('detach'+i,'제외')}</div>`).join('');
}
function groupsInput(){
 return $('buckets').value.split('\n').map(x=>x.trim()).filter(Boolean).map(x=>{
  const [name,...keys]=x.split('=');
  return {include:!name.startsWith('-'),name:name.replace(/^-/,'').trim(),keywords:keys.join('=').trim()};
 });
}
async function readEvidence(mode=''){
 const id=data.id,seq=++evSeq;
 let params;
 if(mode&&$('dateStart'))params={start:$('dateStart').value,end:$('dateEnd').value,
  terms:$('keywords').value.trim(),person:$('ePerson').value,groups:groupsInput()};
 evLoading=true;evError='';
 if(tab===4)draw();
 try{
  const result=await post('evidence',{id,params,requests:rows().map(x=>x.request),remember:!!mode,refresh:mode==='all'?'all':mode==='refresh'});
  if(seq!==evSeq||id!==data.id)return;
  evData=result;evSource='';
 }catch(err){if(seq===evSeq)evError=err.message}
 finally{if(seq===evSeq){evLoading=false;if(tab===4)draw()}}
}
function proofCard(f,i,r){
 const used=r.evidence?.some(x=>x.id===f.id);
 const link=/^https:\/\/(docs|drive|mail)\.google\.com\//.test(f.url)?`<a href="${e(f.url)}" target="_blank" rel="noopener noreferrer">원문 열기 ↗</a>`:'';
 return `<section class="sourceRow"><div class="line"><small>${e(f.source)}　${e(f.day)}</small><strong>${e(f.kind)}</strong></div>
 <b>${e(f.loc)}</b><p>${e(f.text)}</p>${f.formula?`<div class="formula">${e(f.formula)}</div>`:''}
 ${f.excerpt?`<details><summary>계산에 사용한 원문</summary><p>${e(f.excerpt)}</p></details>`:''}
 <div class="line">${link}${f.partial?'기간·집계 확인 필요':used?'<b>초안에 반영됨</b>':button('attach'+i,'＋ 선택 항목에 인용')}</div></section>`;
}
function evidence(){
 if(evLoading)return '<article aria-live="polite">근거를 모으고 있습니다. 기존 초안은 그대로 유지됩니다.</article>';
 const a=evData;
 if(!a)return '<article>'+e(evError||'자료를 불러오지 못했습니다.')+button('reloadEvidence','다시 읽기')+'</article>';
 const r=scope().includes(rows()[idx])?rows()[idx]:scope()[0];
 if(!r)return '<article>전체 일정에서 항목을 선택하세요.</article>';
 idx=rows().indexOf(r);
 const p=a.params,groups=p.groups.map(g=>(g.include?'':'-')+g.name+' = '+g.keywords).join('\n');
 const sources=unique(a.facts.map(f=>f.source));
 const suggested=Object.entries(a.suggestions||{}).filter(([i,ids])=>scope().includes(rows()[i])&&ids.some(id=>!rows()[i].evidence?.some(x=>x.id===id)));
 const selected=evSource||'주요 수치';
 const matches=a.facts.map((f,i)=>({f,i})).filter(({f})=>selected==='주요 수치'?f.formula: f.source===selected);
 const absent=['주간회의록','Google Drive','Google Sheets','Gmail','업무 노트'].filter(k=>!sources.includes(k));
 const failed=a.summary.failed||[];
 return `<div class="split"><aside class="limits"><h2>조회 범위</h2>
 ${evError?`<p class="wait">${e(evError)}</p>`:''}
 <div class="datepair"><label>시작일<input id="dateStart" type="date" value="${e(p.start)}"></label><label>종료일<input id="dateEnd" type="date" value="${e(p.end)}"></label></div>
 <label>검색어<input id="keywords" value="${e(p.terms)}" placeholder="비우면 보고서 제목 사용"></label>
 <label>상세페이지 집계 대상<select id="ePerson"><option value="">팀 전체</option>${options(a.names,p.person)}</select></label>
 <details ${p.groups.length?'open':''}><summary>거래처별 분류 · 제외 기준</summary>
 <p>한 줄에 한 그룹씩 작성하세요. 제외할 그룹은 앞에 - 를 붙입니다.</p>
 <textarea id="buckets" rows="6" aria-label="거래처 분류" placeholder="담당 A = 브랜드명1 브랜드명2&#10;-임시 작업 = 브랜드명3">${e(groups)}</textarea></details>
 <div class="tools">${button('cached','저장 자료 조회')}${button('refresh','누락일 수집','primary')}${button('refreshAll','기간 전체 갱신')}</div>
 <p>조회 기준은 이 보고서에 저장됩니다. 누락일 수집은 빠진 날과 당일 저장본만 다시 읽습니다.</p>
 <h3>일일보고서 ${a.coverage} / ${a.days}일</h3>
 <p>업무 기록 ${a.dates.length}일 · 기록 없는 날짜는 평균에서 제외합니다. 개인은 전일 휴가만 있는 날도 제외합니다.</p>
 ${a.summary.fetched!=null?`<p>수집 ${a.summary.fetched}일 · 재사용 ${a.summary.reused}일 · 실패 ${failed.length}일</p>`:''}
 ${a.missing.length||a.errors.length||failed.length?`<details open><summary>확인할 사항</summary><p class="wait">${e([...a.errors,...a.missing.map(x=>x+' 미수집'),...failed.map(x=>x+' 갱신 실패')].join('\n'))}</p></details>`:''}
 <details><summary>일자별 팀·개인 실적</summary><div class="daylist">${a.dates.map(([day,v])=>`<p><b>${e(day)} · 팀 ${v}개</b><br>${Object.entries(a.people).map(([name,series])=>e(name)+' '+(series.find(x=>x[0]===day)?.[1]??'—')).join(' · ')}</p>`).join('')}</div></details>
 <details><summary>브랜드별 원자료 ${a.details.length}줄</summary><div class="daylist">${a.details.map(row=>'<p>'+e(row.join(' · '))+'</p>').join('')}</div></details>
 <details><summary>출처별 조회 한계</summary><p>검색어 중 하나가 맞는 저장 기록을 찾습니다. 메신저는 오피스에 수집된 업무방과 관련 담당자 대화만, 검은관리자는 확인 영수증만 조회합니다. 과거 제출본은 기간과 별도로 검색합니다. 전사 통계는 개별 업무 실적과 구분하세요.</p><p>연결된 원문 발췌 없음 · ${e(absent.join(', ')||'없음')}</p><p>Google·업무 노트 원문은 에이메스 채팅에서 필요한 자료를 확인해 연결합니다.</p></details>
 </aside><article class="sources"><label>근거를 넣을 보고 항목<select id="evTarget">${scope().map(x=>`<option value="${rows().indexOf(x)}" ${x===r?'selected':''}>${e(x.request.slice(0,68))}</option>`).join('')}</select></label>
 ${suggested.length?`<div class="evnote"><b>현재 보고 범위에서 ${suggested.length}개 항목에 수치를 연결할 수 있습니다.</b><details><summary>자동 배치 미리보기</summary>${suggested.map(([i,ids])=>'<p>'+e(rows()[i].request.slice(0,58))+'<br>'+e(ids.map(id=>a.facts.find(f=>f.id===id)?.loc).join(' / '))+'</p>').join('')}</details>${button('recommend','추천 근거를 초안에 반영','primary')}</div>`:''}
 <div class="line"><strong>연결 근거 ${r.evidence?.length||0}건</strong>${button('tab2','초안 보기')}</div>${attached(r)}
 <div class="sourceTabs">${['주요 수치',...sources].map((k,i)=>button('src'+i,k+(a.counts[k]?' '+a.counts[k]:''),k===selected?'primary':'')).join('')}</div>
 ${a.counts[selected]>35?'<small>검색 점수와 날짜 순으로 상위 35건을 표시합니다.</small>':''}
 ${matches.map(({f,i})=>proofCard(f,i,r)).join('')||'<p>계산 가능한 근거가 없습니다. 조회 범위를 확인하거나 누락일을 수집하세요.</p>'}
 </article></div>`;
}
function evidenceAction(act,n){
 if(act==='recommend'){
  let count=0;
  for(const [i,ids] of Object.entries(evData.suggestions)){
   const r=rows()[i];
   if(!scope().includes(r))continue;
   const bag=r.evidence??=[];
   for(const id of ids){
    const f=evData.facts.find(x=>x.id===id);
    if(f&&!f.partial&&bag.length<30&&!bag.some(x=>x.id===id)){
     bag.push(f);count++;
    }
   }
  }
  if(count)mark();
  tab=2;draw();notify('근거 '+count+'건을 연결했습니다. 본문을 확인하고 저장하세요.');return true;
 }
 if(act==='reloadEvidence'){readEvidence();return true}
 if(['cached','refresh','refreshAll'].includes(act)){readEvidence(act==='refreshAll'?'all':act);return true}
 if(act.startsWith('src')){
  evSource=['주요 수치',...unique(evData.facts.map(f=>f.source))][n];draw();return true;
 }
 if(act.startsWith('attach')||act.startsWith('detach')){
  const r=rows()[idx],bag=r.evidence??=[];
  if(act.startsWith('detach'))bag.splice(n,1);
  else{
   const f=evData.facts[n];
   if(f.partial||bag.some(x=>x.id===f.id))return true;
   if(bag.length>=30){notify('한 항목에 30건까지 가능합니다.');return true}
   bag.push(f);
  }
  mark();draw();notify('근거를 변경했습니다. 초안 저장을 눌러 보관하세요.');return true;
 }
 return false;
}

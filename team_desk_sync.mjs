// Read the same task detail and orders views as the signed-in dashboard.
const fs = await import('node:fs/promises');
const cfg=JSON.parse(await fs.readFile(globalThis.deskJob,'utf8'));
const path=await import('node:path');
const owners=JSON.parse(await fs.readFile(path.resolve(path.dirname(cfg.output),'..','owner-teams.json'),'utf8'));
const task=cfg.space ? await useTaskSpace(cfg.space) : await createTaskSpace(cfg.name);
const pg=task.page('p1');
const site='https://song.bbnn.kr';
const store=(value)=>fs.writeFile(cfg.output,JSON.stringify(value),{flag:'wx'});
if(!cfg.space) await pg.goto(site+'/');
await pg.waitForFunction(()=>document.querySelector('h1')?.innerText.trim()==='업무 총괄'||!!document.querySelector('input[type=password]'),undefined,{timeout:15000});
const ready=await pg.evaluate(()=>location.origin==='https://song.bbnn.kr' &&
 document.querySelector('h1')?.innerText.trim()==='업무 총괄' && !document.querySelector('input[type=password]'));
if(!ready){
 await store({state:'login',space:task.spaceId});
 if(!cfg.space) await task.finish({keep:[]});
}else{
 async function read(path){
  if(new URL(await pg.url()).origin!==site)throw Error('origin');
  const r=await pg.fetch(path,{method:'GET',timeout:18000});
  if(!r.ok||new URL(r.url).origin!==site) throw Error('read');
  return JSON.parse(r.body);
 }
 // Only retain the seven expense categories shown in the BNN company chart.
 // The budget response also contains unrelated entities and private balances.
 function expenses(data){
  const accounts=['kcp','main','offline'].map(slug=>data.sections.find(s=>s.slug===slug));
  const keys=['vendor','opex','labor','ship','mkt','tax','refund'];
  const month=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date()).slice(0,7);
  const rows=accounts[0].monthlyBreak.map(({month})=>{
   const parts=accounts.map(a=>a.monthlyBreak.find(x=>x.month===month)?.spend);
   const items={};
   for(const k of keys){
    if(!parts.every(x=>Number.isSafeInteger(x?.[k])))throw Error('incomplete budget');
    items[k]=parts.reduce((n,x)=>n+x[k],0);
   }
   return {month,items,total:Object.values(items).reduce((n,x)=>n+x,0)};
  });
  if(rows.at(-1)?.month!==month)throw Error('stale budget');
  return rows.slice(-4);
 }
 const [d,orders,yearly,budget]=await Promise.all([read('/api/tasks'),
  read('/api/orders/summary').catch(()=>null), read('/api/orders/yearly').catch(()=>null),
  read('/api/budget').then(expenses).catch(()=>null)]);
 if(!Array.isArray(d.ongoing)||!Array.isArray(d.done)) throw Error('format');
 const rows=[], faults=[];
 const pick=(x,keys)=>Object.fromEntries(keys.split(' ').map(k=>[k,x[k]??null]));
 for(const [group,list] of Object.entries({ongoing:d.ongoing,done:d.done}))for(const t of list){
  if(t.company_name!=='비앤앤컴퍼니'||!Number.isSafeInteger(t.id))continue;
  const title=t.title||'', owner=t.assignee_name||'';
  if(/퇴사|인사평가|이력서|경조사|채용|연봉|징계|직원 복지|법적 조치|시정명령/.test(title))continue;
  const design=/웹\s*디자인|웹\s*팀|상세\s*페이지|배너|썸네일|디자인\s*팀|상세\s*이미지|이미지\s*제작|영상\s*제작/.test(title);
  const marketing=/마케팅|광고|구글애즈|이벤트|프로모션|쿠폰|브랜드파워|바이럴|유입|매출감소|RCS|전환율|유튜브|SNS|캠페인|인플루언서|검색엔진|리타겟/i.test(title);
  const byOwner=Object.hasOwn(owners,owner) ? owners[owner] : null;
  if(!design&&!marketing&&!byOwner)continue;
  const team=design&&marketing?'공동':design?'웹디자인':marketing?'마케팅':byOwner;
  const row=pick(t,'id title assignee_name due_at ordered_at ordered_time phase status updated_at lastStageAt completed_at grade reportRound feedbackRound');
  Object.assign(row,{group,team,basis:design||marketing?'업무명':'원 담당자',stamp:[t.updated_at,t.lastStageAt,t.reportRound,t.feedbackRound].join('|')});
  rows.push(row);
 }
 const queue=rows.filter(x=>!cfg.known[x.id]||cfg.known[x.id]!==x.stamp);
 await Promise.all(Array.from({length:3},async()=>{
  while(queue.length){
   const row=queue.shift();
   try{
    const {task:t}=await read('/api/tasks/'+row.id);
    if(t.id!==row.id||!Array.isArray(t.stages))throw Error('detail');
    row.info=pick(t,'detail summary plan');
    row.info.stages=t.stages.map(s=>pick(s,'id kind round content created_at created_by'));
    row.info.files=(t.files||[]).map(f=>pick(f,'id original_name size uploaded_at'));
   }catch{faults.push(row.id)}
  }
 }));
 // An already-running desktop may only import the orders/yearly keys.
 if(!Object.hasOwn(cfg,'space')){
  if(!orders?.windows?.length||!yearly?.metrics?.sales)throw Error('incomplete orders');
  orders.budget=budget;
 }
 await store({state:'ok',rows,orders:orders?.windows?.length?orders:null,
  yearly:yearly?.metrics?.sales?yearly:null,budget,faults,counts:[d.ongoing.length,d.done.length]});
 if(!cfg.space)await task.finish({keep:[]});
}

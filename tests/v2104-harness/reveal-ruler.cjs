// Frozen resume27: loading-settled vs ready-settled, only for reveal-face.
const definition='Loading-settled vs ready-settled: max absolute ancestor offset x/y/w/h and landmark viewport rect x/y deltas at equal scrollY; consumer rect diagnostic only. Limits 4px / 0.1 CLS. Running/pending transform or entrance animation, unmatched scroll or noncomparable geometry are measurement-unavailable. Reveal separately requires finished flip, visible face, zero animation CLS and no broken images.';
function install(selector){
 window.__revealRuler=()=>{
  const el=document.querySelector(selector), chain=[], running=[];
  for(let n=el;n;n=n.parentElement){
   let x=0,y=0;for(let o=n;o;o=o.offsetParent){x+=o.offsetLeft;y+=o.offsetTop;}
   chain.push({tag:n.tagName,id:n.id,offset:{x,y,w:n.offsetWidth,h:n.offsetHeight},rect:n.getBoundingClientRect().toJSON()});
   for(const a of n.getAnimations()){
    if(a.playState!=='running'&&!a.pending)continue;
    const keys=a.effect?.getKeyframes()??[];
    if(a.transitionProperty==='transform'||keys.some(k=>['transform','translate','rotate','scale','opacity','filter','clipPath','perspective'].some(p=>p in k))||/enter|entrance|birth|reveal/i.test(a.animationName??''))
     running.push({depth:chain.length-1,name:a.transitionProperty||a.animationName||'WAAPI',state:a.playState,pending:a.pending});
   }
  }
  const marks=Object.fromEntries(Object.entries({header:'header',main:'main',footer:'footer',title:'main h1'}).map(([k,q])=>[k,document.querySelector(q)?.getBoundingClientRect().toJSON()??null]));
  const flip=window.__resume24Flip.inspect();
  return {at:performance.now(),scrollY,chain,running,marks,state:el?.dataset.imageState??null,faceVisible:flip.faceVisible,flipFinished:flip.records.some(x=>x.finishState==='finished')&&flip.events.some(x=>x.type==='transitionend'),events:flip.events,records:flip.records};
 };
}
const snapshot=p=>p.evaluate(()=>window.__revealRuler());
async function waitCapture(p,phase,scrollY){
 const h=await p.waitForFunction((phase,scrollY)=>{
  const s=window.__revealRuler();
  return s.chain.length>1&&s.state===(phase==='before'?'loading':'ready')&&
   (phase==='mid'?s.running.some(a=>a.name==='transform'):!s.running.length&&(phase==='before'||s.scrollY===scrollY))&&s;
 },{timeout:6500,polling:'raf'},phase,scrollY);
 try{return await h.jsonValue();}finally{await h.dispose();}
}
function compare(a,b){
 const unavailable=reason=>({status:'MEASUREMENT-UNAVAILABLE',reason,maxPx:null});
 if(a.running.length||b.running.length)return unavailable('running animation at capture');
 if(a.scrollY!==b.scrollY)return unavailable('scrollY mismatch');
 if(a.state!=='loading'||b.state!=='ready')return unavailable('unexpected image state');
 if(a.chain.length<2||a.chain.length!==b.chain.length||a.chain.some((e,i)=>e.tag!==b.chain[i].tag||e.id!==b.chain[i].id))return unavailable('ancestor chains not comparable');
 const delta=(x,y,keys)=>Object.fromEntries(keys.map(k=>[k,y[k]-x[k]]));
 const offsets=a.chain.map((e,i)=>delta(e.offset,b.chain[i].offset,['x','y','w','h']));
 const landmarks={}; for(const k of Object.keys(a.marks)){const x=a.marks[k],y=b.marks[k];if(!x&&!y)continue;if(!x||!y)return unavailable('landmark '+k+' not comparable');landmarks[k]=delta(x,y,['x','y']);}
 const maxPx=Math.max(0,...[...offsets,...Object.values(landmarks)].flatMap(x=>Object.values(x).map(Math.abs)));
 return {status:maxPx<=4?'PASS':'FAIL',maxPx,offsets,landmarks};
}
async function ready(p,before,control){
 const attempts=[];let mid;
 if(control==='phase-negative'){
  mid=await waitCapture(p,'mid');
  return {after:mid,geometry:compare(before,mid),attempts};
 }
 for(let i=0;i<3;i++){
  try{
   // Capture full state in a single page callback. A fast attempt with the wrong
   // phase is documented, then repeated after the actual flip settles.
   const after=i===0?await snapshot(p):await waitCapture(p,'after',before.scrollY);
   const geometry=compare(before,after);
   if(geometry.status!=='MEASUREMENT-UNAVAILABLE'&&after.flipFinished)return {after,geometry,attempts};
   attempts.push({after,geometry:after.flipFinished?geometry:{status:'MEASUREMENT-UNAVAILABLE',reason:geometry.reason||'flip not finished'}});
  }catch(e){attempts.push({status:'MEASUREMENT-UNAVAILABLE',reason:e.message,after:await snapshot(p)});}
  if(attempts.at(-1)?.after?.scrollY!==before.scrollY)await p.evaluate(y=>scrollTo({top:y,behavior:'instant'}),before.scrollY);
  // Avoid scoring a fully constructed but as-yet unstarted flip.
  await p.waitForFunction(()=>{const s=window.__revealRuler();return s.flipFinished||s.records.some(r=>r.finishState==='canceled');},{timeout:3500,polling:'raf'}).catch(()=>{});
 }
 const after=await snapshot(p),geometry=compare(before,after);
 // A missing completion/visibility after stable capture is an animation FAIL,
 // not a reason to throw away otherwise measurable layout.
 return {after,geometry,attempts};
}
async function acceptance(p,after,broken){
 const start=after.events.find(e=>e.type==='transitionstart');
 const end=after.events.find(e=>e.type==='transitionend');
 const record=after.records.find(e=>e.finishState==='finished');
 const shifts=start&&end&&record?await p.evaluate(([lo,hi])=>window.__bshifts.filter(x=>x.t>=lo&&x.t<=hi),[start.time,Math.max(end.time,record.finishedAt)]):[];
 const cls=start&&end&&record?shifts.filter(x=>!x.recent).reduce((sum,x)=>sum+x.value,0):null;
 return {start,end,record,finished:after.flipFinished,faceVisible:after.faceVisible,broken,shifts,cls,pass:!!(after.flipFinished&&start&&end&&start.time<end.time&&after.faceVisible&&cls===0&&broken.length===0)};
}
async function removeReservation(p,selector){
 return p.evaluate(sel=>{
  const e=document.querySelector(sel),box=e.closest('.reveal-card'),before={ratio:getComputedStyle(box).aspectRatio,height:box.offsetHeight};
  if(before.ratio==='auto'||before.height<=8)throw Error('No reserved aspect-ratio box');
  // Fixture only: remove the CSS reservation while the corresponding image is
  // loading, then automatically restore the underlying styles when it is ready.
  const key='data-resume27-unreserved';box.setAttribute(key,'');
  const style=document.createElement('style');style.textContent=`[${key}]:has(.flip-front[data-image-state="loading"]) {aspect-ratio:auto !important;}`;
  document.head.append(style);
  return {before,fixture:{ratio:getComputedStyle(box).aspectRatio,height:box.offsetHeight}};
 },selector);
}
module.exports={definition,install,snapshot,waitCapture,compare,ready,acceptance,removeReservation};

// Browser-only instrumentation; no animations are paused, changed or synthesized.
function install(sel){
 const log=window.__resume24Flip={events:[],records:[],pre:null};
 const snapshot=(e)=>{
  if(!e)return null;
  const rect=e.getBoundingClientRect(),sticky=getComputedStyle(e).position==='sticky';
  let x=0,y=0;for(let n=e;n;n=n.offsetParent){x+=n.offsetLeft;y+=n.offsetTop;}
  return {tag:e.tagName,rect:{x:rect.x+(sticky?0:scrollX),y:rect.y+(sticky?0:scrollY),w:rect.width,h:rect.height},offset:{x,y,w:e.offsetWidth,h:e.offsetHeight,left:e.offsetLeft,top:e.offsetTop},viewport:rect.toJSON(),state:e.dataset.imageState,transform:getComputedStyle(e).transform};
 };
 const find=()=>document.querySelector(sel)?.closest('.flip-inner');
 const match=a=>a.transitionProperty==='transform';
 let tracked;
 function track(){
  const e=find();if(e){
   const a=e.getAnimations().find(match);
   if(!tracked&&!e.classList.contains('revealed'))log.pre=snapshot(e.querySelector(sel));
   if(a&&a!==tracked){tracked=a;const record={at:performance.now(),start:Number(a.startTime),observedState:a.playState,timing:a.effect.getComputedTiming(),during:snapshot(e.querySelector(sel))};log.records.push(record);
    a.finished.then(()=>{record.finishedAt=performance.now();record.finishState=a.playState},()=>{record.finishState='canceled'});
   }
  }
  if(!log.records.some(a=>a.finishState==='finished'))requestAnimationFrame(track);
 }
 for(const type of ['transitionrun','transitionstart','transitionend','transitioncancel'])document.addEventListener(type,event=>{
  if(event.target!==find()||event.propertyName!=='transform')return;
  log.events.push({type,time:event.timeStamp,elapsed:event.elapsedTime});
  if(type==='transitionstart')trackOnce();
 },true);
 function trackOnce(){/* The scheduled frame tracks the same live WAAPI transition. */}
 log.inspect=()=>{
  const e=document.querySelector(sel);const nodes=[];for(let n=e;n;n=n.parentElement)nodes.push(n);
  const landmarks=Object.fromEntries(Object.entries({header:'header',main:'main',title:'main h1',footer:'footer'}).map(([k,q])=>[k,document.querySelector(q)]));
  const roots=new Set([...nodes,...Object.values(landmarks).filter(Boolean)]);
  const running=[...roots].flatMap(n=>n.getAnimations().filter(a=>(a.playState==='running'||a.pending)&&Number.isFinite(a.effect.getComputedTiming().endTime)).map(a=>a.animationName||a.transitionProperty));
  const front=find()?.querySelector('.flip-front'), css=front&&getComputedStyle(front);
  const matrix=n=>new DOMMatrixReadOnly(getComputedStyle(n).transform==='none'?undefined:getComputedStyle(n).transform);
  return {at:performance.now(),marks:Object.fromEntries(Object.entries(landmarks).map(([k,n])=>[k,snapshot(n)])),chain:nodes.map(snapshot),running,back:snapshot(e),front:snapshot(front),faceVisible:!!front&&front.complete&&front.naturalWidth>0&&front.dataset.imageState==='ready'&&css.visibility==='visible'&&css.display!=='none'&&matrix(find()).multiply(matrix(front)).m33>0.99,pre:log.pre,events:log.events,records:log.records};
 };
 requestAnimationFrame(track);
}
async function settled(p,label){
 await p.waitForFunction(()=>{const g=window.__resume24Flip?.inspect();return g?.records.some(x=>x.finishState==='finished')&&g.events.some(x=>x.type==='transitionend')&&g.running.length===0},{timeout:6500,polling:'raf'}).catch(e=>{throw Error(label+': '+e.message)});
 return p.evaluate(()=>window.__resume24Flip.inspect());
}
const metrics=(a,b)=>Object.fromEntries(['x','y','w','h'].map(k=>[k,b[k]-a[k]]));
const max=(d)=>Math.max(0,...Object.values(d).map(Math.abs));
function compare(a,b){
 const boxes={};let valid=a.chain.length===b.chain.length&&a.chain.length>1;
 for(const [key,x,y] of [...Object.keys(a.marks).map(k=>[k,a.marks[k],b.marks[k]]),...a.chain.map((x,i)=>['ancestor:'+i,x,b.chain[i]])]){
  if(!x&&!y)continue;
  if(!x||!y||x.tag!==y.tag){valid=false;continue;}
  boxes[key]={rect:metrics(x.rect,y.rect),offset:metrics(x.offset,y.offset)};
 }
 return {valid,boxes,maxPx:Math.max(0,...Object.values(boxes).flatMap(d=>[max(d.rect),max(d.offset)]))};
}
async function acceptance(p,before,after){
 const record=before.records.find(x=>x.finishState==='finished');
 const start=before.events.find(x=>x.type==='transitionstart');
 const end=before.events.find(x=>x.type==='transitionend');
 const shifts=await p.evaluate(([lo,hi])=>window.__bshifts.filter(x=>x.t>=lo&&x.t<=hi),[start.time,Math.max(end.time,record.finishedAt)]);
 // Mirror the existing CLS gate: user-input-associated entries are retained as raw evidence, not scored as CLS.
 const cls=shifts.filter(x=>!x.recent).reduce((s,x)=>s+x.value,0);
 const preDelta=before.pre?metrics(before.pre.offset,before.back.offset):null;
 return {start,end,record,preDelta,preToSettledPx:preDelta?max(preDelta):null,shifts,cls,faceVisible:after.faceVisible,pass:record.finishState==='finished'&&start.time<end.time&&!!preDelta&&max(preDelta)<=4&&cls===0&&after.faceVisible};
}
module.exports={install,settled,compare,acceptance};

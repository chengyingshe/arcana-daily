const fs=require('node:fs'),path=require('node:path');
const guard=require('./guard-final.cjs'), build=guard.requireFrozen();
const [phase,label,file]=process.argv.slice(2);
if(phase!=='gap'||!/^gap-(?:0[4-9]|1[0-9]|2[0-2])-mixed$/.test(label))throw Error('Invalid slice');
const cases=JSON.parse(fs.readFileSync(guard.safe(file)));
if(cases.length!==(label==='gap-22-mixed'?40:100)||new Set(cases.map(c=>c.id)).size!==cases.length||cases.some(c=>!['analytics-public','avatar','document','bundles','og','archetype','daily','daily-sse','day-create','day-poll','spread-sse','ssr-owned','stage-back','flip-back','history-detail','static-body','document-preload','deck-back','empty-back','progress-back','grid-face','home-recent','reveal-face','album-arrival','archetype-image','mine-images','podium','verify-image','share-events','share-image','share-preview'].includes(c.source)))throw Error('Unexpected case ledger');
const controlFile=c=>c.source==='analytics-public'&&c.route==='/admin'?'admin-analytics-current.json':c.source==='document-preload'&&c.negativeControl==='preload-absence-current.json'?'preload-absence-current.json':c.source==='empty-back'&&c.negativeControl==='empty-back-control-current.json'?'empty-back-control-current.json':null;
const controls=new Map(), na=new Map();
for(const c of cases){const file=controlFile(c);if(!file)continue;
 if(!controls.has(file))controls.set(file,new Map(JSON.parse(fs.readFileSync(path.join(guard.ROOT,file))).map(r=>[r.id,r])));
 const r=controls.get(file).get(c.id);
 if(!r||r.fingerprint!==build.fingerprint||r.classification!=='N/A_EVIDENCE_PENDING_ADJUDICATION'||r.lang!==c.lang||r.width!==c.width||r.states?.[0]?.route!==c.route)throw Error('Missing same-fingerprint negative control for '+c.id);
 na.set(c.id,r);
}
const {run}=require('./diagnose-auth-retest.cjs'),{execute}=require('./mixed-sample-runner.cjs');
const {execute:executeShare}=require('./share-decode-pilot-runner.cjs');
const P=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const out=path.join(guard.ROOT,label);fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await P.launch({executablePath:'/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell',args:['--no-sandbox','--disable-dev-shm-usage']});
 const rows=[],rep=new Set();
 try{for(const c of cases){
  const evidence=na.get(c.id);
  const r=evidence?{id:c.id,fingerprint:build.fingerprint,route:c.route,source:c.source,width:c.width,lang:c.lang,status:'N/A',pass:false,reference:evidence.reference,evidence:controlFile(c)}:c.kind?await run(browser,c.kind,c.width,c.lang,c.route,c.id):await (c.source.startsWith('share-')?executeShare:execute)(browser,label==='gap-16-mixed'&&c.source==='flip-back'?{...c,flipSettled:true}:c,out,rep);
  rows.push({...r,source:c.source});
  if(evidence)fs.writeFileSync(path.join(out,c.id+'.json'),JSON.stringify({...r,negativeControl:evidence},null,2));
  if(!c.kind)console.log(c.id,r.status,r.pass,r.error||'');
 }}finally{await browser.close();fs.writeFileSync(path.join(guard.ROOT,label+'.json'),JSON.stringify(rows,null,2));}
})().catch(e=>{console.error(e);process.exitCode=1});

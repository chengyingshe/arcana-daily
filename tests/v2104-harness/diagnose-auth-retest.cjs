const fs=require('node:fs'), crypto=require('node:crypto');
const guard=require('./guard-final.cjs'), build=guard.requireFrozen();
const {fixture,user}=require('./historic-layout-runner.cjs');
const puppeteer=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const base='http://127.0.0.1:4214', sleep=ms=>new Promise(r=>setTimeout(r,ms));
const chrome='/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell';
const phase=process.argv[2], label=process.argv[3]||phase;if(!['conditional','document','gap'].includes(phase)||!/^[-a-z0-9]+$/.test(label))throw Error('diagnostic phase required');
const root=guard.ROOT+'/'+label;fs.mkdirSync(root,{recursive:true});
const refs={auth:['frontend/src/main.jsx:19 raw retries a 401 after POST refresh and stores new tokens','frontend/src/main.jsx:21-22 useMe initializes from storedUser; auth.loading stays internal','frontend/src/main.jsx:34-35 Layout always renders children; while hold, UserMenu renders sign-in without cached user; auth.error is a separate alert'],analytics:['frontend/src/main.jsx:35 tracked branch stores returned stats but JSX never reads stats; no count or count placeholder exists in Layout'],document:['app/main.py:48 SSR markup is inside #root','app/main.py:176-184 SSR catalog is a card-list with a description','frontend/src/main.jsx:61 SPA catalog renders concepts, filters and a CardGrid','frontend/src/main.jsx:167,169 createRoot replaces server DOM and removes fallback styles']};
async function capture(p){return p.evaluate(()=>{
 const rect=e=>{if(!e)return null;const r=e.getBoundingClientRect(); if(!r.width||!r.height||getComputedStyle(e).visibility==='hidden')return null;return {x:r.x,y:r.y,w:r.width,h:r.height,visible:r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth,text:e.textContent.trim().slice(0,100),tag:e.tagName,className:e.className};};
 const selectors={header:'#root header',brand:'#root header .logo,#root header > a',toggle:'#root header .menu-toggle',nav:'#root header nav',cardsNav:'#root header nav a.site-nav-link[href^="/cards?"]',language:'#root header .site-language summary',main:'#root main',hero:'#root .hero',title:'#root h1, #seo-content h1',firstCard:'#root main a[href^="/cards/"] :is(img,object)',detailArt:'#root .detail-art .reveal-card',detailCopy:'#root .detail-layout > div:nth-child(2)',concepts:'#root .concepts',firstArticleSection:'#root .public-article section',filter:'#root input[type=search]',ssrList:'#root .card-list',mainLead:'#root main > p',footer:'#root footer',guest:'#root header .auth-slot > a',user:'#root header .user',stats:'#root [data-analytics-count],#root .visit-count'};
 return {at:performance.now(),innerWidth,innerHeight,lang:document.documentElement.lang,docHeight:document.documentElement.scrollHeight,marks:Object.fromEntries(Object.entries(selectors).map(([k,s])=>[k,rect(document.querySelector(s))])),visibleSkeletons:[...document.querySelectorAll('#root .skeleton,#root [aria-busy="true"]')].filter(e=>rect(e)?.visible).map(e=>e.className),visibleBroken:[...document.images].filter(i=>rect(i)?.visible&&i.complete&&!i.naturalWidth).map(i=>i.currentSrc||i.src),shifts:[...window.__shifts]};
})}
function compare(a,b,keys){return Object.fromEntries(keys.map(k=>{const x=a.marks[k],y=b.marks[k];return [k,x&&y?Object.fromEntries(['x','y','w','h'].map(d=>[d,y[d]-x[d]])):null]}))}
const max=d=>Math.max(0,...Object.values(d).filter(Boolean).flatMap(v=>Object.values(v).map(Math.abs)));
const cExpected=route=>route.startsWith('/missing')?404:200;
// app/main.py: spa() leaves #root empty for these routes. There is no SSR content to compare.
const shellRoutes=new Set(['/admin','/connect','/day','/leaderboard','/login','/mine','/profile','/spread','/verify/900001']);
async function run(b,kind,width,lang,route,caseId){
 const id=caseId||`${kind}-${route.replaceAll('/','_')}-${width}-${lang}`,ctx=await b.createBrowserContext(),p=await ctx.newPage(),epoch=Date.now(),net=[],errors=[],assets=[];let release,held=new Promise(r=>release=r);let markHeld,hit=new Promise(r=>markHeld=r),firstMe=true,doc=kind==='document';
 const row={id,kind,route,width,lang,fingerprint:build.fingerprint,references:refs[kind],network:net,errors,visual:'VISUAL-PENDING-MUSE',status:'NOT_EXECUTED'};
 const endpoint=kind==='auth'?'/api/v1/auth/refresh':'/api/v1/analytics/stats/public';
 try{
 await p.setViewport({width,height:width===390?844:900,isMobile:width===390,hasTouch:width===390,deviceScaleFactor:1});await p.setBypassServiceWorker(true);await p.setCacheEnabled(false);
 await p.evaluateOnNewDocument(kind=>{localStorage.age_ok='1';if(kind==='auth'){localStorage.access_token='b-fixture-expired';localStorage.refresh_token='b-fixture-refresh';localStorage.removeItem('user')}if(kind==='analytics')sessionStorage.setItem('tracked:'+location.pathname,'1');window.__shifts=[];new PerformanceObserver(list=>{for(const e of list.getEntries())window.__shifts.push({at:e.startTime,value:e.value,recent:e.hadRecentInput,sources:e.sources.map(s=>({tag:s.node?.tagName,from:s.previousRect.toJSON(),to:s.currentRect.toJSON()}))})}).observe({type:'layout-shift',buffered:true})},kind);
 await p.setRequestInterception(true);
 p.on('pageerror',e=>errors.push(e.message));
 p.on('response',r=>{const u=new URL(r.url());net.push({type:'response',path:u.pathname,method:r.request().method(),ms:Date.now()-epoch,status:r.status()});if(build.served.some(x=>x.path===u.pathname))assets.push(r.buffer().then(x=>({url:r.url(),sha256:crypto.createHash('sha256').update(x).digest('hex')})))});
 p.on('request',q=>void(async()=>{const u=new URL(q.url()),path=u.pathname;if(['data:','blob:'].includes(u.protocol))return q.continue();if(u.origin!==base)return q.abort();
 const e={type:'request',path,method:q.method(),resourceType:q.resourceType(),ms:Date.now()-epoch};net.push(e);
 if(doc&&q.isNavigationRequest()){await sleep(800);e.releasedMs=Date.now()-epoch;return q.continue()}
 if(doc&&build.served.some(x=>x.path===path&&path.endsWith('.js'))){await Promise.race([held,sleep(12000)]);e.releasedMs=Date.now()-epoch;return q.continue()}
 if(!path.startsWith('/api')||['/api/site-metadata','/api/public-page'].includes(path))return q.continue();
 let status=200,body=fixture(path);
 if(kind==='auth'&&path==='/api/v1/auth/me'){const expired=q.headers().authorization==='Bearer b-fixture-expired';if(expired){firstMe=false;status=401;body={code:'unauthorized'}}}
 if(!doc&&path===endpoint){e.held=true;markHeld();await held;e.releasedMs=Date.now()-epoch;body=kind==='auth'?{access_token:'b-fixture-valid',refresh_token:'b-fixture-rotated'}:{total:987654,unique_visitors:123456,today:54321}}
 return q.respond({status,contentType:'application/json',body:JSON.stringify(body)});
 })().catch(e=>errors.push(e.message)));
 const url=new URL(route,base);url.searchParams.set("lang",lang);const nav=p.goto(url.href,{waitUntil:'domcontentloaded',timeout:15000});nav.catch(()=>{});
 if(doc){row.shellOnly=shellRoutes.has(url.pathname);await p.waitForSelector(row.shellOnly?'#root':'#root h1, #seo-content h1',{timeout:4500});await p.waitForFunction(()=>[...document.styleSheets].some(s=>s.href?.includes('/assets/index-')),{timeout:8000});await sleep(350);row.before=await capture(p);if(row.shellOnly)row.shellEmpty=await p.$eval('#root',e=>!e.children.length&&!e.textContent.trim());row.status='EXECUTED';}
 else{await nav;await Promise.race([hit,sleep(4500).then(()=>{if(!net.some(e=>e.held))throw Error('target not intercepted')})]);row.status='EXECUTED';await p.waitForSelector('#root main',{timeout:5000});if(width===390){await p.click('#root header .menu-toggle');}await sleep(600);row.before=await capture(p);await sleep(420);row.during=await capture(p);}
 await p.screenshot({path:`${root}/${id}-before.png`,timeout:4500});
 const releaseMs=Date.now()-epoch;row.releaseMs=releaseMs;release();await nav;
 if(doc){await p.waitForFunction(()=>!document.querySelector('#ssr-fallback-style')&&!!document.querySelector('#root main h1'),{timeout:5000});row.contentArrivedMs=Date.now()-epoch-releaseMs;}
 else if(kind==='auth')await p.waitForSelector('#root header .user',{visible:true,timeout:5000});
 await sleep(550);row.after=await capture(p);await p.screenshot({path:`${root}/${id}-after.png`,timeout:4500});
 row.assets=await Promise.all(assets);guard.verifyResources(row.assets);
 const keys=doc?Object.keys(row.before.marks):['header','brand','toggle','cardsNav','language','main','hero','title','footer'];
 row.delta=compare(row.before,row.after,keys);row.viewportDelta=Object.fromEntries(Object.entries(row.delta).filter(([k])=>row.before.marks[k]?.visible&&row.after.marks[k]?.visible));
 // Compare the viewport-clipped rectangles, so growth below the fold is
 // not charged as movement. Keep every raw box, including document height.
 if(doc){const clip=(r,v)=>{const x=Math.max(r.x,0),y=Math.max(r.y,0);return {x,y,w:Math.max(0,Math.min(r.x+r.w,v.innerWidth)-x),h:Math.max(0,Math.min(r.y+r.h,v.innerHeight)-y)};};row.clippedViewportDelta=Object.fromEntries(Object.keys(row.viewportDelta).map(k=>{const x=clip(row.before.marks[k],row.before),y=clip(row.after.marks[k],row.after);return [k,Object.fromEntries(Object.keys(x).map(d=>[d,y[d]-x[d]]))];}));}
 row.maxDisplacement=doc?max(row.clippedViewportDelta):max(row.delta); row.cls=row.after.shifts.filter(x=>x.at>=row.before.at&&!x.recent).reduce((s,x)=>s+x.value,0);
 const checks={viewport:[row.before,row.after].every(x=>x.innerWidth===width&&x.innerHeight===(width===390?844:900)),noBroken:row.after.visibleBroken.length===0,errors:!errors.length,cls:row.cls<=0.1,displacement:row.maxDisplacement<=4};
 if(doc){const navReq=net.find(e=>e.type==='request'&&e.path===url.pathname&&e.resourceType==='document');checks.timedDocument=navReq?.releasedMs-navReq?.ms>=790&&net.some(e=>e.type==='response'&&e.path===url.pathname&&e.status===(cExpected(route)));checks.contentOnTime=row.contentArrivedMs<5000;if(row.shellOnly){checks.shellProof=row.shellEmpty===true;checks.contentPresent=!!row.after.marks.title;row.displacementScope='No comparable prerendered content; CLS and content arrival measured';}row.docHeightDelta=row.after.docHeight-row.before.docHeight;}
 else{row.holdDelta=compare(row.before,row.during,keys);row.holdCLS=row.during.shifts.filter(x=>x.at>=row.before.at&&!x.recent).reduce((s,x)=>s+x.value,0);checks.holdStable=row.holdCLS===0&&max(row.holdDelta)<=4&&!!row.before.marks.main&&!!row.during.marks.main;if(kind==='auth'&&url.pathname==='/mine'){
 const isPending=s=>s.marks.main?.className.split(/\s+/).includes('collection-pending')&&s.visibleSkeletons.includes(s.marks.main.className);
 checks.expectedProtectedSkeleton=isPending(row.before)&&isPending(row.during)&&!isPending(row.after)&&row.after.marks.main?.className.split(/\s+/).includes('mine-page');
 row.references=[...row.references,'frontend/src/main.jsx:80–85 GuardSkeleton delegates to MineView for /mine; :101 Require gates the authenticated page'];
 }else if(kind==='auth'&&['/profile','/admin'].includes(url.pathname)){
 const expected=url.pathname==='/profile'?['page','profile-data']:['admin','statgrid'];
 const hasGuard=s=>expected.every(name=>s.visibleSkeletons.includes(name));
 checks.expectedProtectedSkeleton=hasGuard(row.before)&&hasGuard(row.during)&&!row.after.visibleSkeletons.some(name=>expected.includes(name));
 row.references=[...row.references,'frontend/src/main.jsx:80–86,150 protected route uses GuardSkeleton until auth resolves'];
 }else if(kind==='auth')checks.noSkeleton=[row.before,row.during,row.after].every(x=>x.visibleSkeletons.length===0);const req=net.find(e=>e.held),res=net.find(e=>e.type==='response'&&e.path===endpoint);checks.network=req?.resourceType==='fetch'&&req.method===(kind==='auth'?'POST':'GET')&&req.releasedMs>=releaseMs&&res?.status===200&&res.ms>=req.releasedMs;if(kind==='auth'){const me=net.filter(e=>e.type==='response'&&e.path==='/api/v1/auth/me');checks.state=!firstMe&&me.some(e=>e.status===401&&e.ms<=req.ms)&&me.some(e=>e.status===200&&e.ms>=res.ms)&&!!row.before.marks.guest&&!!row.during.marks.guest&&!!row.after.marks.user&&!row.after.marks.guest;}else checks.state=[row.before,row.during,row.after].every(x=>!x.marks.stats)&&!!row.after.marks.main;}
 row.assertions=checks;row.pass=Object.values(checks).every(Boolean);
 }catch(e){row.error=e.message;row.pass=false;}finally{release();await ctx.close();fs.writeFileSync(`${root}/${id}.json`,JSON.stringify(row,null,2)+'\n');}
 console.log(id,row.status,row.pass,row.cls,row.maxDisplacement,row.error||JSON.stringify(row.assertions));return row;
}
module.exports={run};
if(require.main===module)(async()=>{const b=await puppeteer.launch({executablePath:chrome,args:['--no-sandbox','--disable-dev-shm-usage']}),rows=[];try{if(phase==='gap'){for(const c of JSON.parse(fs.readFileSync(guard.safe(process.argv[4])))){rows.push(await run(b,c.kind,c.width,c.lang,c.route,c.id));}}else for(const [kind,route] of phase==='conditional'?[['auth','/'],['analytics','/']]:(label==='odds-retest'?[['document','/odds']]:[['document','/cards'],['document','/cards/the-fool'],['document','/odds']]))for(const width of [390,1440])for(const lang of ['zh','en'])rows.push(await run(b,kind,width,lang,route));}finally{await b.close();fs.writeFileSync(`${__dirname}/${label===phase?(phase==='document'?'document-diagnosis':'conditional-diagnosis'):label}.json`,JSON.stringify(rows,null,2)+'\n');}})().catch(e=>{console.error(e);process.exitCode=1});

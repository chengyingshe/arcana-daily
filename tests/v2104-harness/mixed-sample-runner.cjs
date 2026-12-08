const fs=require('node:fs'), path=require('node:path'), crypto=require('node:crypto');
const guard=require('./guard-final.cjs');
const ruler=require('./reveal-ruler.cjs');
const flipGate=require('./flip-settled.cjs');
const {fixture:defaultFixture,user}=require('./historic-layout-runner.cjs');
const pptr=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const base='http://127.0.0.1:4214', sleep=ms=>new Promise(r=>setTimeout(r,ms));
const build=guard.requireFrozen(), asset=build.served.find(r=>r.path.endsWith('.js')).path;
const chr='/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell';
const fixture=(p,m,b)=>{if(p==='/api/v1/auth/refresh')return {body:{access_token:'b-fixture-valid',refresh_token:'b-fixture-refresh'}};return fs.existsSync(path.join(__dirname,'interactions.cjs'))?require('./interactions.cjs').fixture(p,m,b):undefined};
function match(t,u,r,b,og){return (!t.path||t.path===u.pathname)&&(!t.search||t.search===u.search)&&(!t.regex||new RegExp(t.regex).test(u.pathname))&&(!t.navigation||r.isNavigationRequest())&&(!t.metaImage||og===u.pathname+u.search)&&r.method()===t.method&&[t.resourceType].flat().includes(r.resourceType())&&(!t.bodyType||b?.type===t.bodyType)&&(!t.event||b?.event===t.event)}
async function observe(p,sel){return p.evaluate(s=>{
 const rect=e=>{if(!e)return null;let r=e.getBoundingClientRect();if(!r.width||!r.height||getComputedStyle(e).visibility==='hidden')return null;return {x:getComputedStyle(e).position==='sticky'?r.x:r.x+scrollX,y:getComputedStyle(e).position==='sticky'?r.y:r.y+scrollY,w:r.width,h:r.height,tag:e.tagName,inViewport:r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth,complete:e.tagName==='IMG'?e.complete:undefined,loaded:e.tagName==='IMG'?!!e.naturalWidth&&(!e.dataset.imageState||e.dataset.imageState==='ready'):undefined,imageState:e.dataset.imageState}};
 const marks={};for(const [k,q] of Object.entries({header:'header',main:'main',footer:'footer',title:'main h1',consumer:s}))marks[k]=q?rect(document.querySelector(q)):null;
 return {marks,innerWidth,innerHeight,lang:document.documentElement.lang,broken:[...document.images].filter(i=>i.complete&&!i.naturalWidth&&rect(i)).map(i=>i.currentSrc||i.src),root:!!document.querySelector('#root'),body:document.body?.innerText.slice(0,400)};
 },sel)}
const avatarGeometry=p=>p.evaluate(()=>Object.fromEntries(Object.entries({header:'header',main:'main',title:'main h1',slot:'header .avatar',image:'header .avatar img',user:'header .user > button'}).map(([k,q])=>{
 const e=document.querySelector(q);if(!e)return [k,null];const css=getComputedStyle(e);
 return [k,{rect:e.getBoundingClientRect().toJSON(),offsetTop:e.offsetTop,offsetHeight:e.offsetHeight,offsetWidth:e.offsetWidth,transform:css.transform,animationName:css.animationName,animation:e.getAnimations().map(a=>({name:a.animationName,time:a.currentTime,state:a.playState})),lineHeight:css.lineHeight,imageState:e.dataset.imageState}];
})));
async function waitUntil(fn,label,ms=5500){const end=Date.now()+ms;while(Date.now()<end){if(await fn())return;await sleep(45)}throw Error('Timed out: '+label)}
async function execute(b,c,out,rep){
 const ctx=await b.createBrowserContext(),p=await ctx.newPage(),req=[],responses=[],resources=[],err=[],capture=[],holds=[];let og=null,release=false,snapStart=null,firstMe=true,epoch=Date.now();
 let r={id:c.id,source:c.source,class:c.class,route:c.route,width:c.width,lang:c.lang,fingerprint:build.fingerprint,visual:'VISUAL-PENDING-MUSE',requests:req,responses,errors:err,status:'NOT_EXECUTED'};
 try{
 await p.setViewport({width:c.width,height:c.width===390?844:900,isMobile:c.width===390,hasTouch:c.width===390,deviceScaleFactor:1});await p.setCacheEnabled(false);await p.setBypassServiceWorker(true);
 await p.evaluateOnNewDocument(({c,u})=>{localStorage.age_ok='1';if(c.state!=='guest'){localStorage.access_token='b-fixture-valid';if(c.source!=='auth-refresh')localStorage.user=JSON.stringify(u)}for(const [k,v] of Object.entries(c.localStorage||{}))localStorage.setItem(k,v);for(const [k,v] of Object.entries(c.sessionStorage||{}))sessionStorage.setItem(k.replace('<path>',location.pathname),v);window.__bshifts=[];new PerformanceObserver(l=>{for(const e of l.getEntries())window.__bshifts.push({t:e.startTime,value:e.value,recent:e.hadRecentInput,sources:e.sources?.map(s=>({tag:s.node?.tagName,from:s.previousRect.toJSON(),to:s.currentRect.toJSON()}))})}).observe({type:'layout-shift',buffered:true})},{c,u:user});
 if(c.source==='reveal-face'){await p.evaluateOnNewDocument(flipGate.install,c.pending);await p.evaluateOnNewDocument(ruler.install,c.pending);}
 if(c.source==='flip-back' && c.flipSettled)await p.evaluateOnNewDocument(flipGate.install,c.pending);
 p.on('pageerror',e=>err.push(e.message));p.on('response',res=>{responses.push({url:res.url(),method:res.request().method(),resourceType:res.request().resourceType(),status:res.status(),ms:Date.now()-epoch});if(build.served.some(x=>base+x.path===res.url()))capture.push(res.buffer().then(x=>resources.push({url:res.url(),sha256:crypto.createHash('sha256').update(x).digest('hex')})).catch(e=>err.push(e.message)))});
 const url=new URL(c.route,base);if(url.origin!==base)throw Error('Non-isolated route');url.searchParams.set('lang',c.lang);
 const isDoc=c.targetMatcher.resourceType==='document', ownership=c.source==='ssr-owned';const prerender=isDoc||ownership||c.delayMode==='timed-bundle';
 await p.setRequestInterception(true);
 p.on('request',q=>{void (async()=>{
 const u=new URL(q.url()),f=q.resourceType();if(['data:','blob:'].includes(u.protocol))return q.continue();if(u.origin!==base)return q.abort();
 let body;try{body=JSON.parse(q.postData()||'null')}catch{}const initiator=q.initiator?.();const event={initiator:initiator?.type,url:q.url(),method:q.method(),resourceType:f,ms:Date.now()-epoch,bodyType:body?.type,event:body?.event,hit:match(c.targetMatcher,u,q,body,og)&&(!ownership||u.search==='')&&(c.source!=='document-preload'||['parser','preload'].includes(initiator?.type))&&(!c.targetMatcher.afterResponsePrefix||responses.some(x=>new URL(x.url).pathname.startsWith(c.targetMatcher.afterResponsePrefix)&&x.method==='GET'&&x.status===200))};req.push(event);
 if(event.hit&&!release&&c.avatarMode!=='normal'){event.delayed=true;if(isDoc||c.delayMode==='timed-bundle'){await sleep(800)}else await new Promise(resolve=>{if(ownership)resolve.ownershipResponse=true;holds.push(resolve)});event.releasedMs=Date.now()-epoch}
 if(prerender&&u.pathname===asset&&!release){if(isDoc)await Promise.race([sleep(5500),new Promise(resolve=>holds.push(resolve))]);else await Promise.race([sleep(5500),new Promise(resolve=>holds.push(resolve))])}
 if(event.hit&&c.avatarMode==='failure')return q.respond({status:404,contentType:'text/plain',body:'Isolated avatar fixture unavailable'});
 if(!u.pathname.startsWith('/api')||['/api/site-metadata','/api/public-page'].includes(u.pathname)&&q.method()==='GET')return q.continue();
 let data;if(c.source==='auth-refresh'&&u.pathname==='/api/v1/auth/me'&&q.headers().authorization==='Bearer b-fixture-expired'){firstMe=false;data={status:401,body:{code:'unauthorized'}}}else if(c.source==='avatar'&&u.pathname==='/api/v1/auth/me')data={body:{...user,avatar_url:c.targetMatcher.path+(c.targetMatcher.search||'')}};else data=fixture(u.pathname,q.method(),body);
 if(!data)data={body:defaultFixture(u.pathname)};
 if(c.missingCatalogSlug&&u.pathname==='/api/cards'&&q.method()==='GET'){data={body:defaultFixture(u.pathname).filter(card=>card.slug!==c.missingCatalogSlug)};}
 if(c.emptyCollectionFixture&&u.pathname==='/api/me/collection/cards'&&q.method()==='GET'){const collection=defaultFixture(u.pathname);data={body:{...collection,owned:0,completion:0,stardust:0,cards:collection.cards.map(card=>({...card,owned:false}))}};}
 const ct=data.contentType||'application/json', payload=typeof data.body==='string'?data.body:JSON.stringify(data.body??{});event.fixture={status:data.status||200,contentType:ct,bodySha256:crypto.createHash('sha256').update(payload||'').digest('hex')};return q.respond({status:event.fixture.status,contentType:ct,body:payload});
 })().catch(e=>err.push('intercept: '+e.message));});
 const navigation=p.goto(url.href,{waitUntil:'domcontentloaded',timeout:8500});navigation.catch(()=>{});
 if(prerender){const isNavigationResponse=x=>x.resourceType==='document'&&x.method==='GET'&&x.url.split('#')[0]===url.href.split('#')[0];await waitUntil(()=>responses.some(isNavigationResponse),'document response');await p.waitForSelector('#root',{timeout:5000});r.navigationHTTP=responses.find(isNavigationResponse)?.status}else r.navigationHTTP=(await navigation)?.status();
 if(c.action)for(const a of c.action){
  if(a.ogHarness){if(c.state==='guest'&&url.pathname==='/admin'){await waitUntil(()=>responses.some(x=>x.resourceType==='document'&&new URL(x.url).pathname==='/admin/login'&&x.status===200),'guest admin login document');await p.waitForSelector('#root main h1',{timeout:5000});const final=new URL(p.url());if(final.origin!==base||final.pathname!=='/admin/login')throw Error('Unexpected guest admin OG destination');r.ogDocument=final.href;}og=await p.evaluate(()=>{const m=document.querySelector('meta[property="og:image"]');return m?new URL(m.content,location.origin).pathname:null});if(!og)throw Error('Missing og:image meta');r.ogPath=og;og+='?resume19-og-harness=1';await p.evaluate(s=>{const im=new Image(240,160);im.id='og-probe';im.style='position:fixed;top:96px;left:12px;object-fit:contain;background:#17263b';document.body.append(im);im.src=s},og);continue}
  if(a.mobileMenu){if(c.width===390)await p.click('header .menu-toggle');continue}
  const q=a.click||a.fill||a.wait||a.scroll;await p.waitForSelector(q,{visible:true,timeout:4000}); const el=(await p.$$(q))[a.nth||0];if(!el)throw Error('Missing action element '+q);if(a.click){await el.evaluate(e=>e.scrollIntoView({block:'center',inline:'center',behavior:'instant'}));await sleep(180);const point=await el.evaluate(e=>{const b=e.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;return {x,y,enabled:!e.disabled,hit:e.contains(document.elementFromPoint(x,y)),selected:e.getAttribute('aria-pressed'),label:e.getAttribute('aria-label')}});(r.actions??=[]).push({selector:q,...point});if(!point.hit||!point.enabled)throw Error('Action not hittable: '+q);if(c.width===390)await p.touchscreen.tap(point.x,point.y);else await p.mouse.click(point.x,point.y);if(a.selected)await p.waitForFunction(sel=>document.querySelector(sel)?.getAttribute('aria-pressed')==='true',{timeout:2000},q);}if(a.fill)await el.type(a.value);if(a.scroll)await el.evaluate(e=>e.scrollIntoView({block:'center'}));
 }
 await waitUntil(()=>req.some(x=>c.avatarMode==='normal'?x.hit:x.delayed),'target request');r.status='EXECUTED';
 if(c.delayMode==='timed-bundle'){
 await waitUntil(()=>responses.some(x=>x.url.endsWith('.css')&&x.status===200),'delayed stylesheet response');
 r.emptyShell=await p.$eval('#root',e=>!e.children.length&&!e.textContent.trim());
 }
 if(c.pending&&!r.emptyShell)await waitUntil(async()=>(await observe(p,c.pending)).marks.consumer,'visible pending consumer'); if(!prerender)await sleep(350); if(c.missingCatalogSlug){
  // The preceding catalog response replaces main, starting its independent entrance animation.
  r.entranceAnimations=await p.evaluate(async()=>{
   const animations=(document.querySelector('main')?.getAnimations()||[]).filter(a=>a.animationName==='pageEnter');
   const names=animations.map(a=>a.animationName);await Promise.all(animations.map(a=>a.finished));return names;
  });
 }if(c.source==='flip-back' && c.flipSettled){
  r.flipLoading=await flipGate.settled(p,'loading-settled');
  r.flipHoldProof=req.filter(x=>x.delayed&&!x.releasedMs).map(x=>({url:x.url,ms:x.ms}));
  if(r.flipLoading.back.state!=='loading'||!r.flipHoldProof.length)throw Error('Missing same-request loading hold at settled phase');
 }
 if(c.source==='reveal-face'){
  if(c.rulerControl==='layout-negative')r.reservationFixture=await ruler.removeReservation(p,c.pending);
  r.revealBeforeAttempts=[];
  for(let i=0;i<3;i++){
   try{const b=i===0?await ruler.snapshot(p):await ruler.waitCapture(p,'before');if(b.state==='loading'&&b.chain.length>1&&!b.running.length){r.revealBefore=b;break;}r.revealBeforeAttempts.push(b);}
   catch(e){r.revealBeforeAttempts.push({error:e.message,snapshot:await ruler.snapshot(p)});}
  }
  if(!r.revealBefore){r.status='MEASUREMENT-UNAVAILABLE';r.error='No settled loading capture after retries';r.pass=false;await p.screenshot({path:path.join(out,c.id+'-unavailable.png'),timeout:3000}).catch(()=>{});return r;}
  r.revealHoldProof=req.filter(x=>x.delayed&&!x.releasedMs).map(x=>({url:x.url,ms:x.ms}));
 }
 r.before=await observe(p,c.pending);if(c.source==='avatar')r.avatarBefore=await avatarGeometry(p);if(ownership)r.ownershipInitial=await p.$eval('#ownership',e=>e.textContent.trim());snapStart=r.revealBefore?.at??await p.evaluate(()=>performance.now());const evidenceGroup=[c.source,c.route,c.width,c.avatarMode||''].join(':');const hasPair=!rep.has(evidenceGroup);
 const beforePath=path.join(out,c.id+'-loading.png'),afterPath=path.join(out,c.id+'-normal.png');await p.screenshot({path:beforePath,type:'png',timeout:5000});
 if(ownership){
  // Release the inline SSR consumer first; keep the module held while the actual
  // server-generated ownership script handles the fixture response.
  const resolve=holds.find(x=>x.ownershipResponse);
  if(!resolve)throw Error('SSR ownership request was not held');
  resolve();
  await p.waitForFunction(t=>{const e=document.querySelector('#ownership');return e&&e.getAttribute('aria-busy')==='false'&&e.textContent.trim()!==t&&!e.querySelector('button')},{timeout:2000},r.ownershipInitial);
  r.ownershipResolved=await p.$eval('#ownership',e=>({text:e.textContent,busy:e.getAttribute('aria-busy')}));
  r.after=await observe(p,'#ownership');
  await p.screenshot({path:afterPath,type:'png',timeout:5000});
 }
 const guestAdminRedirect=c.delayMode==='timed-bundle'&&url.pathname==='/admin'&&c.state==='guest';
 const redirect=guestAdminRedirect?p.waitForNavigation({waitUntil:'domcontentloaded',timeout:5500}):null;
 redirect?.catch(()=>{});
 if(c.source==='flip-back'&&c.flipSettled&&c.control==='negative'){
  r.injected=await p.evaluate(s=>{const e=document.querySelector(s).closest('.flip-inner'),old=parseFloat(getComputedStyle(e).marginLeft)||0;e.style.marginLeft=(old+12)+'px';return {property:'margin-left',before:old,after:parseFloat(getComputedStyle(e).marginLeft)}},c.ready);
 }
 release=true;holds.splice(0).forEach(fn=>fn());await navigation;
 if(redirect){const response=await redirect;const final=new URL(p.url());r.guestAdminRedirect={path:final.pathname,http:response?.status()};if(final.origin!==base||final.pathname!=='/admin/login'||response?.status()!==200)throw Error('Unexpected guest admin redirect');snapStart=0;}

 if(c.ready&&!ownership)await waitUntil(async()=>{const x=(await observe(p,c.ready)).marks.consumer;return x&&(c.avatarMode==='failure'?x.imageState==='error':(!c.image||x.loaded))},'visible ready consumer');
 if(c.source==='reveal-face'){
  const result=await ruler.ready(p,r.revealBefore,c.rulerControl);
  r.revealAfter=result.after;r.revealGeometry=result.geometry;r.revealAfterAttempts=result.attempts;
  if(r.revealGeometry.status==='MEASUREMENT-UNAVAILABLE')r.status='MEASUREMENT-UNAVAILABLE';
 }else await sleep(450);
 if(!ownership)r.after=await observe(p,c.ready);r.shifts=await p.evaluate(t=>window.__bshifts.filter(x=>x.t>=t),snapStart);r.cls=r.shifts.filter(x=>!x.recent).reduce((s,x)=>s+x.value,0);
 if(c.source==='flip-back'&&c.flipSettled){
  r.flipReady=await flipGate.settled(p,'ready-settled');
  r.flipGeometry=flipGate.compare(r.flipLoading,r.flipReady);
  r.flipAnimation=await flipGate.acceptance(p,r.flipLoading,r.flipReady);
  r.flipNetwork=req.some(q=>q.delayed&&q.releasedMs>=q.ms&&responses.some(x=>x.url===q.url&&x.status===200&&x.ms>=q.releasedMs));
 }
 if(c.source==='avatar')r.avatarAfter=await avatarGeometry(p);
 const comparable=Object.entries(r.before.marks).flatMap(([k,v])=>{const a=r.after.marks[k];return v&&a?[[k,{dx:a.x-v.x,dy:a.y-v.y,dw:a.w-v.w,dh:a.h-v.h}]]:[]});r.delta=Object.fromEntries(comparable);r.maxDisplacement=Math.max(0,...comparable.filter(([k])=>(c.source!=='og'||k==='consumer')&&(k!=='consumer'||c.pending===c.ready||c.sameGeometrySlot)&&(k!=='footer'||r.before.marks[k]?.inViewport&&r.after.marks[k]?.inViewport)).flatMap(([k,d])=>[Math.abs(d.dx),Math.abs(d.dy),...(k==='consumer'&&(c.image||c.sameGeometrySlot)?[Math.abs(d.dw),Math.abs(d.dh)]:[])]));
 if(r.revealGeometry)r.maxDisplacement=r.revealGeometry.maxPx;
 if(r.flipGeometry)r.maxDisplacement=r.flipGeometry.maxPx;
 await Promise.all(capture); guard.verifyResources(resources);r.resources=resources;
 r.assertions={viewport:[r.before,r.after].every(s=>s.innerWidth===c.width&&s.innerHeight===(c.width===390?844:900)),cls:r.cls<=0.1,displacement:r.maxDisplacement<=4,noBroken:r.after.broken.length===0,consumer:!!c.pending&&!!c.ready&&(r.emptyShell===true||!!r.before.marks.consumer)&&!!r.after.marks.consumer&&(!c.image||(c.avatarMode==='normal'?r.after.marks.consumer.loaded:c.avatarMode==='failure'?r.before.marks.consumer.imageState==='loading'&&r.after.marks.consumer.imageState==='error':!r.before.marks.consumer.loaded&&r.after.marks.consumer.loaded)),errors:!err.length,noLimitation:!c.limitation};
 if(c.avatarMode){const same=(key)=>{const a=r.avatarBefore[key]?.rect,b=r.avatarAfter[key]?.rect;return a&&b&&['x','y','width','height'].every(n=>Math.abs(a[n]-b[n])<=4);};r.assertions.avatarSlot=['header','main','title','slot','image','user'].every(same)&&['slot','image'].every(k=>r.avatarBefore[k].rect.width===r.avatarAfter[k].rect.width&&r.avatarBefore[k].rect.height===r.avatarAfter[k].rect.height);r.assertions.avatarNetwork=req.some(q=>q.hit&&(c.avatarMode==='normal'||q.delayed))&&responses.some(q=>new URL(q.url).pathname===c.targetMatcher.path&&(!c.targetMatcher.search||new URL(q.url).search===c.targetMatcher.search)&&q.status===(c.avatarMode==='failure'?404:200));}
 if(c.source==='document-preload'){r.preloadLink=await p.evaluate(path=>[...document.querySelectorAll('link[rel=preload][as=image]')].some(e=>new URL(e.href).pathname===path),c.targetMatcher.path);r.assertions.preloadNetwork=r.preloadLink&&req.some(q=>q.hit&&q.delayed&&q.releasedMs>q.ms&&['parser','preload'].includes(q.initiator)&&responses.some(x=>x.url===q.url&&x.status===200&&x.ms>=q.releasedMs));}
 if(ownership)r.assertions.nativeOwnership=!!r.ownershipResolved&&responses.some(x=>new URL(x.url).pathname==='/api/me/collection/cards'&&!new URL(x.url).search&&x.status===200);
 if(c.delayMode==='timed-bundle'){r.assertions.bundleNetwork=build.served.every(x=>req.some(q=>q.url===base+x.path&&q.delayed&&q.releasedMs-q.ms>=790)&&responses.some(y=>y.url===base+x.path&&y.status===200));if(r.emptyShell)r.displacementScope='No comparable prerendered elements in the verified empty root; CLS and readiness still asserted.';}
 if(r.flipGeometry){r.assertions.flipProbe=r.flipNetwork&&r.flipGeometry.valid&&r.flipReady.back.state==='ready';r.assertions.flipAnimation=r.flipAnimation.pass;}
 if(r.revealGeometry){r.revealAnimation=await ruler.acceptance(p,r.revealAfter,r.after.broken);r.assertions.displacement=r.revealGeometry.status==='PASS';r.assertions.revealAnimation=r.revealAnimation.pass;r.assertions.revealNetwork=r.revealHoldProof.some(held=>req.some(q=>q.url===held.url&&q.releasedMs>=q.ms&&responses.some(x=>x.url===q.url&&x.status===200&&x.ms>=q.releasedMs)));}
 r.pass=Object.values(r.assertions).every(Boolean);if(!r.pass||hasPair){if(!ownership)await p.screenshot({path:afterPath,type:'png',timeout:5000});if(r.flipAnimation?.faceVisible){await p.$eval(c.ready,e=>e.closest('.flip-inner').querySelector('.flip-front').scrollIntoView({block:'center',inline:'center',behavior:'instant'}));await p.screenshot({path:path.join(out,c.id+'-face.png'),type:'png',timeout:5000});}if(r.pass)rep.add(evidenceGroup)}else{const hash=crypto.createHash('sha256').update(fs.readFileSync(beforePath)).digest('hex');fs.appendFileSync(path.join(out,'redundant.sha256'),`${hash}  ${path.basename(beforePath)}\n`);fs.unlinkSync(beforePath);if(ownership){const hash=crypto.createHash('sha256').update(fs.readFileSync(afterPath)).digest('hex');fs.appendFileSync(path.join(out,'redundant.sha256'),`${hash}  ${path.basename(afterPath)}\n`);fs.unlinkSync(afterPath);}}
 }catch(e){r.error=e.message;r.pass=false;r.timeout=/timed out|timeout/i.test(e.message);if(!r.timeout)await p.screenshot({path:path.join(out,c.id+'-diagnostic.png'),timeout:3000}).catch(()=>{});}
 finally{release=true;holds.splice(0).forEach(fn=>fn());await ctx.close().catch(()=>{});fs.writeFileSync(path.join(out,c.id+'.json'),JSON.stringify(r,null,2)+'\n');}
 return r;
}
module.exports={execute};
async function main(){const [casefile,out]=process.argv.slice(2);guard.safe(casefile);guard.safe(out);fs.mkdirSync(out);const cases=JSON.parse(fs.readFileSync(casefile));const b=await pptr.launch({executablePath:chr,args:['--no-sandbox','--disable-dev-shm-usage']});const rep=new Set(),rows=[];try{for(const c of cases){const r=await execute(b,c,out,rep);rows.push(r);console.log(c.id,r.status,r.pass,r.cls,r.maxDisplacement,r.error||'')}}finally{await b.close();fs.writeFileSync(path.join(out,'matrix.json'),JSON.stringify(rows.map(({requests,responses,shifts,...r})=>r),null,2)+'\n')}}
if(require.main===module)main().catch(e=>{console.error(e);process.exitCode=1});

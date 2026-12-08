const guard=require('./guard-final.cjs');guard.requireFrozen();
// Round5 held-response stability harness. Mock transport is explicit; no external traffic.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const pptr=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const root=(process.env.V2104_EVIDENCE || '/home/ubuntu/tarot-v2104-evidence'),base='http://127.0.0.1:4214',sleep=ms=>new Promise(r=>setTimeout(r,ms));
const catalog=JSON.parse(fs.readFileSync('/home/ubuntu/tarot-hotfix-v2104/data/cards.json')).map(c=>({...c,image_url:'/assets/cards/'+c.slug+'.webp'}));
const user={id:'fixture-admin',name:'Fixture',email:'fixture@example.invalid',role:'admin',credits_enabled:true,credits:100,is_active:true,plan:'free'};
function fixture(q){
 if(q==='/api/cards')return catalog;
 if(q.endsWith('/auth/me'))return user;
 if(q.endsWith('/auth/providers'))return {github:false,google:false};
 if(q.endsWith('/public-config'))return {billing_enabled:false};
 if(q.endsWith('/billing/status'))return {plan:'free',limits:{day_card:{remaining:1,limit:1},spread:{remaining:3,limit:3}}};
 if(q==='/api/me/collection/cards')return {cards:catalog.map((c,i)=>({...c,owned:i<3})),owned:3,total:78,completion:4,stardust:100,foil_count:0,achievements:{earned:[]}};
 if(q==='/api/me/collection')return {items:[{id:'fixture',kind:'reading',title_en:'Fixture record',content:'Fixture reflection',summary:'Fixture',lang:'en',created_at:'2026-12-03T00:00:00Z',source:'web'}]};
 if(q==='/api/leaderboard')return {items:[{rank:1,name:'Fixture',score:10}]};
 if(q==='/api/announcements')return [];
 if(q==='/api/guest-status')return {remaining:3,limit:3};
 if(q.includes('/ledger/verify/'))return {valid:true,entry:{serial:900001,card_slug:'the-star',entry_hash:'fixture-not-proof',created_at:'2026-12-03T00:00:00Z'}};
 if(q==='/api/me/api-keys')return {items:[{id:'fixture-key',name:'Fixture key',masked_key:'fixture-not-secret',revoked:false}]};
 if(q.endsWith('/oauth/linked'))return [];
 if(q.endsWith('/admin/users'))return {items:[user],total:1};
 if(q.endsWith('/admin/stats'))return {users_total:1,today_generations:0,mcp_calls:0};
 if(q.endsWith('/admin/codes'))return [];
 if(q.endsWith('/admin/discoveries'))return {items:[]};
 if(q.endsWith('/admin/content'))return {day_cards:[],readings:[]};
 if(q.endsWith('/analytics/stats'))return {daily_trend:[],top_pages:[]};
 return {};
}
async function landmarks(p,custom={}){return p.evaluate(custom=>{
 const selectors={header:'header',cta:'main button[type=submit], main .gold, main .btn-primary, main button, main a.button',footer:'footer',content:'main > section, main > article, main > .surface, main > .public-article, main > div',...custom};
 const out={};for(const [key,selector] of Object.entries(selectors)){const e=document.querySelector(selector);if(!e){out[key]={absent:true,selector};continue;}const r=e.getBoundingClientRect();out[key]={selector,tag:e.tagName,text:e.textContent.slice(0,100),x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height};}return out;
 },custom);}
async function run(cases,out){guard.safe(out);fs.mkdirSync(out,{recursive:true});const rows=[];
 const b=await pptr.launch({executablePath:'/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell',args:['--no-sandbox']});
 try{for(const c of cases)for(const width of [390,1440]){

 const id=c.id+'-'+width,ctx=await b.createBrowserContext(),p=await ctx.newPage(),held=[],requests=[],errors=[],resources=[];let released=false;
 const respond=r=>{const q=new URL(r.url()).pathname;if(!q.startsWith('/api')||['/api/site-metadata','/api/public-page'].includes(q))return r.continue();return r.respond({status:200,contentType:'application/json',body:JSON.stringify(fixture(q))});};
 try{
 await p.setViewport({width,height:width===390?844:900});
 await p.evaluateOnNewDocument((u,guest)=>{localStorage.age_ok='1';if(!guest){localStorage.access_token='fixture';localStorage.user=JSON.stringify(u);}window.__shifts=[];new PerformanceObserver(list=>{for(const e of list.getEntries())window.__shifts.push({value:e.value,startTime:e.startTime,hadRecentInput:e.hadRecentInput,sources:e.sources?.map(s=>({tag:s.node?.tagName,previousRect:s.previousRect.toJSON(),currentRect:s.currentRect.toJSON()}))});}).observe({type:'layout-shift',buffered:true});},user,!!c.guest);
 p.on('pageerror',e=>errors.push(e.message));p.on('response',async r=>{if(/\.(js|css)(\?|$)/.test(r.url()))try{resources.push({url:r.url(),sha256:crypto.createHash('sha256').update(await r.buffer()).digest('hex')});}catch{}});
 await p.setRequestInterception(true);p.on('request',async r=>{try{const u=new URL(r.url());if(['data:','blob:'].includes(u.protocol))return r.continue();if(u.origin!==base)return r.abort();const type=r.resourceType(); const matcher=c.targetMatcher||{}; let hit=false; if(matcher.resourceType==='document') hit=type==='document'; else if(matcher.urlRegex) hit=new RegExp(matcher.urlRegex).test(u.pathname); else if(matcher.urlSubstring) hit=u.pathname.includes(matcher.urlSubstring); else hit=u.pathname===c.target; requests.push({url:r.url(),method:r.method(),resourceType:type,held:hit&&!released});if(hit&&!released){held.push(r);return;}await respond(r);}catch(e){errors.push(e.message);}});
 await p.goto(base+c.route+'?lang='+(c.lang||'en'),{waitUntil:'domcontentloaded'});await p.waitForSelector('main');await sleep(700);
 if(c.action)await p.evaluate(c.action);
 await sleep(700);await p.evaluate(()=>document.fonts.ready);await p.evaluate(()=>scrollTo(0,0));
 const viewport=await p.evaluate(()=>({innerWidth,innerHeight}));if(viewport.innerWidth!==width||viewport.innerHeight!==(width===390?844:900))throw Error(`Viewport mismatch: ${JSON.stringify(viewport)}`);
 const before=await landmarks(p,c.landmarks||{});await p.screenshot({path:path.join(out,id+'-loading.png'),fullPage:true});
 await p.evaluate(()=>scrollTo(0,0));const start=await p.evaluate(()=>performance.now());released=true;await Promise.all(held.map(respond));await sleep(1800);
 const after=await landmarks(p,c.landmarks||{}),shifts=await p.evaluate(t=>window.__shifts.filter(s=>s.startTime>=t),start);
 const delta={};for(const key of Object.keys(before)){const a=before[key],z=after[key];delta[key]=a.absent||z.absent?{notComparable:true,missingAcrossTransition:!!a.absent!==!!z.absent,before:a,after:z}:{dx:z.x-a.x,dy:z.y-a.y,dw:z.width-a.width,dh:z.height-a.height};}
 const cls=shifts.filter(s=>!s.hadRecentInput).reduce((n,s)=>n+s.value,0),maxDisplacement=Math.max(0,...Object.values(delta).filter(d=>!d.notComparable).map(d=>Math.max(Math.abs(d.dx),Math.abs(d.dy))));
 await p.screenshot({path:path.join(out,id+'-normal.png'),fullPage:true});
 guard.verifyResources(resources); const targetMatched=requests.some(x=>x.held); const status=targetMatched?'EXECUTED':'N/A';
 rows.push({...c,id,width,viewport,build:guard.requireFrozen().fingerprint,mock:true,status,targetMatched,heldCount:held.length,before,after,delta,shifts,cls,maxDisplacement,pass:status==='EXECUTED'&&cls<=.1&&maxDisplacement<=4&&errors.length===0&&!Object.values(delta).some(d=>d.notComparable),errors,requests,resources});
 }catch(e){rows.push({...c,id,width,pass:false,error:e.stack,errors,requests});}finally{fs.writeFileSync(path.join(out,id+'.json'),JSON.stringify(rows.at(-1),null,2));fs.writeFileSync(path.join(out,'matrix.json'),JSON.stringify(rows,null,2));console.log(id,rows.at(-1).pass,rows.at(-1).cls,rows.at(-1).maxDisplacement);await ctx.close();}
 }}finally{await b.close();}return rows;
}
module.exports={run,fixture,user,catalog,landmarks};
if(require.main===module){const cases=JSON.parse(fs.readFileSync(process.argv[2]));run(cases,process.argv[3]).then(rows=>{if(rows.some(r=>r.status!=='N/A'&&!r.pass))process.exitCode=1}).catch(e=>{console.error(e);process.exitCode=1});}

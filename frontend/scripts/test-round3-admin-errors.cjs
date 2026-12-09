// Real Chromium rendering with MOCK API responses only. Never calls providers.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const puppeteer=require(process.env.PUPPETEER_MODULE||'/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const base=process.env.TEST_BASE||'http://127.0.0.1:4189';
if(!/^http:\/\/127\.0\.0\.1:/.test(base))throw Error('Mock tests require loopback');
const out=process.env.EVIDENCE_DIR||'/home/ubuntu/tarot-v211-evidence/after/frontend-mock';fs.mkdirSync(out,{recursive:true});
const catalog=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../data/cards.json'))).map(c=>({...c,image_url:'/assets/cards/'+c.slug+'.webp'}));
const drawn=['the-star','the-fool','the-sun'].map((slug,i)=>({...catalog.find(c=>c.slug===slug),rarity:['epic','legendary','hidden'][i],foil:true,reversed:false,is_new:true,ledger:{serial:900001+i,entry_hash:'MOCK-not-a-ledger-proof'},fate:{stardust:400,since_rare:20,rare_limit:20,since_epic:60,epic_limit:60}}));
const user={id:'mock-user',name:'Mock traveler',email:'mock@example.invalid',role:'admin',plan:'free',credits_enabled:false,leaderboard_public:true};
const routes=[['01-home','/'],['03-spread','/spread'],['04-day','/day-card'],['05-cards','/cards'],['06-detail','/cards/the-star'],['07-mine','/mine'],['08-leaderboard','/leaderboard'],['09-odds','/odds'],['10-verify','/verify/900001'],['10-invalid','/verify/invalid'],['11-connect','/connect'],['12-profile','/profile'],['13-login','/login'],['14-privacy','/privacy'],['14-terms','/terms'],['15-admin','/admin'],['15-admin-login','/admin/login'],['16-404','/missing'],['billing-return','/billing/return']];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{const b=await puppeteer.launch({executablePath:process.env.CHROME_PATH||'/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell',args:['--no-sandbox']});const errors=[],rows=[],flows=[],events=[];let readings=0,state='normal',jobStarted=0;
async function setup(width=390,height=844,reduced=false){const c=await b.createBrowserContext(),p=await c.newPage();await p.setViewport({width,height});if(reduced)await p.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}]);p.on('pageerror',e=>errors.push({url:p.url(),error:e.message}));await p.evaluateOnNewDocument(u=>{localStorage.age_ok='1';localStorage.access_token='mock';localStorage.user=JSON.stringify(u);window.__animations=[];document.addEventListener('animationstart',e=>window.__animations.push({name:e.animationName,target:e.target.className,time:performance.now()}),true);document.addEventListener('transitionrun',e=>window.__animations.push({name:'transition:'+e.propertyName,target:e.target.className,time:performance.now()}),true);const click=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){if(this.download){window.__share=this.href;return}return click.call(this)}},user);await p.setRequestInterception(true);p.on('request',r=>{const u=new URL(r.url()),q=u.pathname;if(u.origin!==base)return r.abort();if(!q.startsWith('/api'))return r.continue();let data={},status=200;
if(state==='loading'&&/cards|leaderboard|collection/.test(q))return;
if(state==='error'&&/cards|leaderboard|collection/.test(q))return r.respond({status:503,contentType:'application/json',body:JSON.stringify({code:'service_unavailable'})});
if(q.includes('/admin/')||q.endsWith('/analytics/stats'))return r.respond({status:503,contentType:'application/json',body:JSON.stringify({code:'service_unavailable'})});
if(q.endsWith('/collection/cards'))data={cards:catalog.map((c,i)=>({...c,owned:i<8})),completion:10,owned:8,total:78,foil_count:1,stardust:400,achievements:{earned:[]}};
else if(q.endsWith('/me/collection'))data={items:['2024-02-29','2026-12-31T23:59:59Z','2027-01-01T00:00:01','2026-12-31T23:30:00-08:00'].map((created_at,id)=>({kind:'daily',id,created_at,title_en:'Boundary '+id,title_zh:'边界 '+id,lang:new URL(r.url()).searchParams.get('lang')||'en',source:'web',image_url:drawn[0].image_url,summary:'MOCK boundary fixture'}))};
else if(q.endsWith('/cards'))data=catalog;
else if(q.endsWith('/auth/me'))data=user;
else if(q.endsWith('/oauth/linked'))data=[];
else if(q.endsWith('/api-keys'))data={items:[]};
else if(/auth\/(email-login|verify-code|send-code)$/.test(q)){status=400;data={code:'invalid_code'}}
else if(q.includes('/ledger/verify/')){if(q.endsWith('/invalid')){status=404;data={code:'not_found'}}else data={valid:true,entry:{serial:900001,card_slug:'the-star',entry_hash:'MOCK-not-a-proof',created_at:'2026-01-01T12:00:00Z'}}}
else if(q.endsWith('/guest-status'))data={remaining:3,limit:3};
else if(q.endsWith('/leaderboard'))data={items:[1,2,3,4].map(rank=>({rank,name:rank===1?'traveler_42':rank===2?'旅人 #43':'Mock traveler '+rank,score:50-rank}))};
else if(q.endsWith('/daily'))data={card:drawn[0]};
else if(q.endsWith('/reading/stream')){readings++;const req=JSON.parse(r.postData());return r.respond({contentType:'text/event-stream',body:'data: '+JSON.stringify({cards:req.type==='spread'?drawn:[drawn[0]]})+'\n\ndata: '+JSON.stringify({content:'MOCK reflection — not a real generated reading.'})+'\n\ndata: [DONE]\n\n'})}
else if(q==='/api/day-card'){jobStarted=Date.now();data={job_id:'mock-job'}}
else if(q==='/api/day-card/mock-job')data={status:Date.now()-jobStarted<28000?'pending':'done',...drawn[0],card_name_en:'Mock reflection',title_en:'Mock reflection',archetype_slug:'the-star',reading:'MOCK reflection — not a real generation.'};
else if(q.endsWith('/public-config'))data={billing_enabled:false};
else if(q.endsWith('/billing/status'))data={plan:'free',limits:{day_card:{remaining:1,limit:1},spread:{remaining:3,limit:3}}};
else if(q.endsWith('/admin/discoveries'))data={items:[]};
else if(q.endsWith('/analytics/stats'))data={};
else if(q.endsWith('/admin/stats'))data={users_total:12,today_generations:3,mcp_calls:8};
else if(q.endsWith('/admin/users'))data={items:[user],total:1};
else if(q.endsWith('/admin/content'))data={day_cards:[],readings:[]};
else if(q.endsWith('/analytics/events')){events.push(JSON.parse(r.postData()));data={ok:true}};
if(state==='empty'&&q.endsWith('/cards'))data=[];if(state==='empty'&&q.endsWith('/leaderboard'))data={items:[]};
if(q==='/api/announcements')data=[{serial:900001,kind:'discovery',card_slug:'the-star',created_at:'2026-01-01T00:00:00Z'}];
else if(q.includes('announcements')){status=404;data={code:'not_found'}}
else if(q.endsWith('/odds'))data={};
return r.respond({status,contentType:'application/json',body:JSON.stringify(data)});});return {c,p};}
async function go(p,route,lang='en'){await p.evaluateOnNewDocument((guest,u)=>{if(guest){localStorage.removeItem('access_token');localStorage.removeItem('user')}else{localStorage.access_token='mock';localStorage.user=JSON.stringify(u)}},['/admin/login','/login','/billing/return'].includes(route),user);await p.goto(base+route+'?lang='+lang,{waitUntil:'networkidle0'});await p.waitForSelector('main');}
async function inventory(p,extra){const row={...extra,...await p.evaluate(()=>({title:document.title,description:document.querySelector('meta[name=description]')?.content,htmlLang:document.documentElement.lang,ogTitle:document.querySelector('meta[property="og:title"]')?.content,text:document.body.innerText,attributes:[...document.querySelectorAll('[placeholder],[aria-label]')].map(e=>({placeholder:e.getAttribute('placeholder'),label:e.getAttribute('aria-label')})),overflow:document.documentElement.scrollWidth>innerWidth,overflowElements:[...document.querySelectorAll('main *')].filter(e=>{let r=e.getBoundingClientRect();return r.width&&r.right>innerWidth+1}).slice(0,12).map(e=>({tag:e.tagName,class:e.className,right:e.getBoundingClientRect().right})),brokenImages:[...document.images].filter(i=>i.complete&&!i.naturalWidth).map(i=>i.src)}))};rows.push(row);fs.writeFileSync(path.join(out,'audit.json'),JSON.stringify({mock:true,rows,errors},null,2));return row;}
async function snap(p,name,width){await p.evaluate(()=>{if(document.getElementById('mock-label'))return;let e=document.createElement('div');e.id='mock-label';e.textContent='MOCK APIs • LOCAL BROWSER • NOT LIVE DATA';e.style='position:fixed;bottom:0;left:0;z-index:99999;background:#632b00;color:white;font:10px sans-serif;padding:3px';document.body.append(e)});await p.screenshot({path:path.join(out,name+'-'+width+'.png'),fullPage:true});}
try{const {c,p}=await setup();for(const lang of ['zh','en','ja','ko','es','fr','de']){await go(p,'/admin',lang);await p.waitForSelector('main [role=alert]');flows.push({flow:'G8-admin-dynamic-error',lang,text:await p.$eval('main [role=alert]',e=>e.innerText)});}await c.close()}finally{fs.writeFileSync(path.join(out,'round3-admin-errors.json'),JSON.stringify({mock:true,boundary:'Real Chromium, mocked 503 admin and analytics APIs, no production requests',flows,errors},null,2));await b.close()}})().catch(e=>{console.error(e);process.exit(1)});

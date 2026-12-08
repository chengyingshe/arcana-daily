const fs=require('node:fs');
const assert=require('node:assert/strict');
const P=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const candidate=require((process.env.V2104_EVIDENCE || '/home/ubuntu/tarot-v2104-evidence') + '/candidate-build.json');
const base='http://127.0.0.1:4214';
const out='billing-ui'; fs.mkdirSync(out,{recursive:true});
const executablePath='/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell';
(async()=>{
 // Preserve the original resume28 zh fixture expectations independently of the candidate.
 const label=k=>({proActive:'已开通 Pro',alreadyPro:'你已开通 Pro',billingProviderError:'计费服务暂时不可用，请稍后重试或联系支持'})[k];
 const browser=await P.launch({executablePath,args:['--no-sandbox','--disable-dev-shm-usage']}); const rows=[];
 try{for(const width of [390,1440])for(const mode of ['pro-badge','already-pro-conflict','provider-unavailable-retry']){
 const row={width,mode,fingerprint:candidate.fingerprint,fixture:true},ctx=await browser.createBrowserContext(),p=await ctx.newPage();
 let count=0;
 try{
 await p.setViewport({width,height:width===390?844:900,isMobile:width===390,hasTouch:width===390});
 await p.evaluateOnNewDocument(user=>{localStorage.age_ok='1';localStorage.access_token='fixture-only';localStorage.user=JSON.stringify(user)}, {id:mode==='pro-badge'?'fixture-pro':'fixture-free',name:'Fixture',email:'fixture@example.invalid',credits:30});
 await p.setRequestInterception(true);
 p.on('request',r=>{void(async()=>{
 const u=new URL(r.url()); if(u.origin!==base)return r.abort(); const api=(status,body)=>r.respond({status,contentType:'application/json',body:JSON.stringify(body)});
 if(u.pathname==='/api/v1/auth/me')return api(200,{id:mode==='pro-badge'?'fixture-pro':'fixture-free',name:'Fixture',email:'fixture@example.invalid',credits:30});
 if(u.pathname==='/api/v1/billing/public-config')return api(200,{billing_enabled:true,environment:'test_mode',price_usd:9.99});
 if(u.pathname==='/api/v1/billing/status')return api(200,{plan:mode==='pro-badge'?'pro':'free',billing_enabled:true});
 if(u.pathname==='/api/v1/billing/checkout'&&r.method()==='POST'){count++;return mode==='provider-unavailable-retry'?api(503,{detail:{detail:'billing_unavailable'}}):api(409,{detail:'already_pro'});}
 if(r.method()!=='GET')return api(200,{});
 return r.continue();})().catch(()=>{});});
 await p.goto(base+'/?lang=zh',{waitUntil:'domcontentloaded'});await p.waitForSelector('header .nav-upgrade');
 if(width===390)await p.click('header .menu-toggle');
 assert.equal(await p.evaluate(()=>innerWidth),width);
 if(mode==='pro-badge'){
 await p.waitForSelector('header a.nav-upgrade',{visible:true});
 assert.equal(await p.$eval('header a.nav-upgrade',e=>e.textContent),label('proActive'));
 assert.equal(await p.$eval('header a.nav-upgrade',e=>e.getAttribute('href')),'/profile?lang=zh#plan');
 assert.equal(await p.$('header button.nav-upgrade'),null);
 if(width===390){
  const bar=await p.$('.bottom-nav');
  if(bar){
   row.tabBar=`${out}/tabs-390.png`;
   row.tabIcons=await bar.$$eval('svg',icons=>icons.map(icon=>icon.innerHTML));
   await bar.screenshot({path:row.tabBar}).catch(error=>{row.tabBarError=error.message;});
  }
 }
 }else{
 if(mode==='already-pro-conflict'){
  await p.waitForSelector('header button.nav-upgrade',{visible:true});
  row.freeHeader=`${out}/free-header-${width}.png`;
  await p.screenshot({path:row.freeHeader});
 }
 await p.click('header button.nav-upgrade');await p.waitForSelector('.dialog.pricing button.gold',{visible:true});
 await p.click('.dialog.pricing button.gold');await p.waitForSelector('.billing-message');
 assert.equal(await p.$eval('.billing-message',e=>e.textContent),label(mode==='already-pro-conflict'?'alreadyPro':'billingProviderError'));
 if(mode==='provider-unavailable-retry') {await p.waitForFunction(()=>!document.querySelector('.dialog.pricing button.gold')?.disabled);await p.click('.dialog.pricing button.gold');await p.waitForFunction(()=>!document.querySelector('.dialog.pricing button.gold')?.disabled);assert.equal(count,2);}else assert.equal(count,1);
 }
 row.pass=true;
 }catch(e){row.pass=false;row.error=e.message;}finally{row.requests=count;row.screenshot=`${out}/${mode}-${width}.png`;await p.screenshot({path:row.screenshot}).catch(()=>{});rows.push(row);await ctx.close();console.log(width,mode,row.pass,row.error||'');}
 }}finally{await browser.close();fs.writeFileSync(out+'/summary.json',JSON.stringify({scope:'isolated browser fixtures only; real-account checkout chain not verified',fingerprint:candidate.fingerprint,rows,ok:rows.length===6&&rows.every(r=>r.pass)},null,2));}process.exitCode=rows.every(r=>r.pass)?0:1;
})().catch(e=>{console.error(e);process.exitCode=1});

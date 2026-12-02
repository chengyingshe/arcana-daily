// Run against a local Vite preview with mocked APIs; never calls a payment provider.
// TEST_BASE, PUPPETEER_MODULE and CHROME_PATH select the local browser environment.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const puppeteer=require(process.env.PUPPETEER_MODULE||'puppeteer-core');
const base=process.env.TEST_BASE||'http://127.0.0.1:4178';
(async()=>{
 const browser=await puppeteer.launch({executablePath:process.env.CHROME_PATH,args:['--no-sandbox']});
 const results=[];
 const user={id:'billing-test',name:'Billing test',email:'billing-test@example.invalid',credits_enabled:false};
 try{
 for(const lang of ['zh','en','ja','ko','es','fr','de']){
  const context=await browser.createBrowserContext(), page=await context.newPage();
  let plan='free',statusCalls=0,providerFailure=false;
  await page.setViewport({width:390,height:844});
  await page.setCacheEnabled(false);
  await page.setRequestInterception(true);
  page.on('request',request=>{
   const path=new URL(request.url()).pathname;
   if(!path.startsWith('/api/'))return request.continue();
   let body={},status=200;
   if(path.endsWith('/auth/me'))body=user;
   else if(path.endsWith('/auth/email-login'))body={access_token:'test-token',refresh_token:'test-refresh',user};
   else if(path.endsWith('/billing/public-config'))body={billing_enabled:true};
   else if(path.endsWith('/billing/status')){statusCalls++;body={plan};}
   else if(path.endsWith('/billing/cancel')||path.endsWith('/billing/checkout')){status=502;body={detail:{code:providerFailure?'billing_cancel_unavailable':'billing_provider_error',message:'provider INTERNAL_CODE'}};}
   else if(path.endsWith('/oauth/linked'))body=[];
   else if(path.endsWith('/api-keys'))body={items:[]};
   return request.respond({status,contentType:'application/json',body:JSON.stringify(body)});
  });
  await page.evaluateOnNewDocument(l=>{localStorage.lang=l;localStorage.age_ok='1';},lang);
  await page.goto(base+'/billing/return?payment_status=success',{waitUntil:'networkidle0'});
  const guest=await page.$eval('.billing-return',e=>e.innerText);
  assert.equal(statusCalls,0,'anonymous return must not poll');
  assert.equal(await page.$eval('.billing-return a',e=>new URL(e.href).searchParams.get('next')),'/profile#plan');
  if(lang==='zh')assert.match(guest,/支付已完成，登录后即可查看 Pro 权益/);
  if(lang==='en')assert.match(guest,/Payment completed\. Sign in to view your Pro benefits\./);
  if(process.env.EVIDENCE_DIR&&['zh','en'].includes(lang))await page.screenshot({path:`${process.env.EVIDENCE_DIR}/billing-return-${lang}.png`,fullPage:true});
  await Promise.all([page.waitForNavigation(),page.click('.billing-return a')]);
  await page.type('input[type=email]','billing-test@example.invalid');
  await page.type('input[type=password]','test-password');
  await Promise.all([page.waitForNavigation(),page.evaluate(()=>document.querySelector('input[type=password]').nextElementSibling.click())]);
  assert.equal(new URL(page.url()).pathname+new URL(page.url()).hash,'/profile#plan');
  assert.ok(await page.$('#plan'));
  await page.waitForFunction(()=>{const top=document.querySelector('#plan').getBoundingClientRect().top;return top>=-1&&top<innerHeight/2});
  const planPosition=await page.$eval('#plan',e=>({top:e.getBoundingClientRect().top,scrollY:window.scrollY}));
  assert.ok(planPosition.scrollY>0,'mobile login must scroll to the plan, not just retain the hash');
  await page.goto(base+'/billing/return',{waitUntil:'networkidle0'});
  assert.ok(await page.$('.billing-return .pulse'));
  plan='pro';
  await page.waitForFunction(()=>!document.querySelector('.billing-return .pulse'));
  const active=await page.$eval('.billing-return',e=>e.innerText);
  assert.notEqual(active,guest);
  await page.goto(base+'/profile#plan',{waitUntil:'networkidle0'});
  page.on('dialog',dialog=>dialog.accept());providerFailure=true;
  await page.waitForSelector('#plan button:not(.gold)');await page.click('#plan button:not(.gold)');
  await page.waitForSelector('.toast');
  const cancel=await page.$eval('.toast',e=>e.innerText);
  assert.doesNotMatch(cancel,/billing_|INTERNAL_CODE/);
  if(lang==='zh')assert.equal(cancel,'暂时无法取消，请稍后重试或联系支持');
  if(lang==='en')assert.match(cancel,/Unable to cancel right now/);
  plan='free';
  await page.reload({waitUntil:'networkidle0'});
  await page.waitForFunction(()=>document.querySelector('#plan button.gold'));await page.click('#plan button.gold');await page.waitForSelector('.pricing .gold');await page.click('.pricing .gold');
  await page.waitForSelector('.billing-message');
  const checkout=await page.$eval('.billing-message',e=>e.innerText);
  assert.doesNotMatch(checkout,/billing_|INTERNAL_CODE/);
  // Accelerate only the return page's deadline; keep polling behavior intact.
  await page.evaluateOnNewDocument(()=>{const original=window.setTimeout;window.setTimeout=(fn,ms,...args)=>original(fn,ms===30000?100:ms,...args)});
  await page.goto(base+'/billing/return',{waitUntil:'networkidle0'});
  const timeout=await page.$eval('.billing-return',e=>e.innerText);
  assert.equal(await page.$('.billing-return .pulse'),null);
  if(lang==='en')assert.match(timeout,/Confirmation timed out/);
  if(lang==='zh')assert.match(timeout,/等待确认已超时/);
  results.push({lang,guest,loginDestination:'/profile#plan',planPosition,active,cancel,checkout,timeout});
  await context.close();
 }
 console.log(JSON.stringify(results,null,2));
 if(process.env.EVIDENCE_DIR)fs.writeFileSync(`${process.env.EVIDENCE_DIR}/billing-browser-results.json`,JSON.stringify(results,null,2));
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});

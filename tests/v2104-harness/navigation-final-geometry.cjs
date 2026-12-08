const fs=require('node:fs'),crypto=require('node:crypto');
const P=require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const guard=require('./guard-final.cjs'), {fingerprint}=guard.requireFrozen();
const origin='http://127.0.0.1:4214';
const routes=['/','/cards','/cards/the-fool','/odds','/connect','/leaderboard','/mine','/profile','/login','/admin/login','/today','/refund','/privacy','/terms','/pricing','/verify/900001','/not-a-page','/spread','/day'];
const rows=[]; const output='navigation-final-geometry.json';
(async()=>{
 const browser=await P.launch({executablePath:'/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell',args:['--no-sandbox','--disable-dev-shm-usage']});
 try{for(const width of [390,1440])for(const route of routes){
  const height=width===390?844:900,ctx=await browser.createBrowserContext(),p=await ctx.newPage(),row={route,width,height,pass:false},errors=[],resources=[];
  try{
   await p.setViewport({width,height,isMobile:width===390,hasTouch:width===390,deviceScaleFactor:1}); await p.evaluateOnNewDocument(()=>localStorage.age_ok='1');
   await p.setRequestInterception(true); p.on('request',r=>{const u=new URL(r.url()); void (u.origin===origin||['blob:','data:'].includes(u.protocol)?r.continue():r.abort()).catch(()=>{});}); p.on('pageerror',e=>errors.push(e.message)); p.on('response',async r=>{if(/\.(js|css)(?:\?|$)/.test(r.url()))try{resources.push({url:r.url(),sha256:crypto.createHash('sha256').update(await r.buffer()).digest('hex')});}catch{}});
   await p.goto(origin+route+'?lang=zh',{waitUntil:'domcontentloaded'}); await p.waitForSelector('#root > .bottom-nav'); await p.evaluate(()=>document.fonts.ready);
   row.geometry=await p.evaluate(w=>{
    const header=document.querySelector('#root>header'); const q=s=>header.querySelector(s); const rect=e=>e.getBoundingClientRect().toJSON(); const y=r=>r.top+r.height/2;
    const nodes=w===390?[['brand',q('.logo')],['menu',q('.menu-toggle')]]:[['brand',q('.logo')],...[...q('nav').querySelectorAll(':scope>a')].map(a=>[a.getAttribute('href'),a]),['billing',q('.nav-upgrade')],['lang',q('summary')],['account',q('.auth-slot > *')]];
    const headerCenter=y(rect(header)); const controls=nodes.map(([name,node])=>{if(!node)throw Error(`Missing header control ${name}`);const r=rect(node);return {name,y:y(r),offsetPx:y(r)-headerCenter,rect:r};});
    const min=Math.min(...controls.map(c=>c.y)),max=Math.max(...controls.map(c=>c.y)); const heading=document.querySelector('main h1'),main=document.querySelector('main'),cta=main.querySelector('.gold'),panel=main.querySelector('.surface,.play-card,.feature');
    const styles=(el,keys)=>el&&Object.fromEntries(keys.map(k=>[k,getComputedStyle(el)[k]]));
    return {viewport:[innerWidth,innerHeight], headerCenter,controls,spreadPx:max-min,style:{h1:styles(heading,['fontFamily','fontSize']),main:styles(main,['maxWidth']),cta:styles(cta,['borderRadius','background']),panel:styles(panel,['borderRadius'])}};
   },width);
   if(width===390){await p.click('header .menu-toggle');row.mobileMenu=await p.$$eval('header nav.open .site-nav-link',els=>els.map(e=>({href:e.getAttribute('href'),ownCenter:e.getBoundingClientRect().y+e.getBoundingClientRect().height/2})));}
   guard.verifyResources(resources); row.pass=row.geometry.viewport[0]===width&&row.geometry.viewport[1]===height&&row.geometry.spreadPx<=2&&Math.max(...row.geometry.controls.map(c=>Math.abs(c.offsetPx)))<=2&&!errors.length&&(width!==390||row.mobileMenu.length===6);
  }catch(e){row.error=e.message;}finally{row.errors=errors;rows.push(row);await ctx.close();}
 }}finally{await browser.close();fs.writeFileSync(output,JSON.stringify({fingerprint,planned:38,passed:rows.filter(r=>r.pass).length,rows,scope:'Mobile compares visible closed-header brand and menu, not stacked open-menu rows; their coordinates are recorded separately.'},null,2)+'\n');}
 if(rows.length!==38||rows.some(r=>!r.pass))process.exitCode=1;
})().catch(e=>{console.error(e);process.exitCode=1;});

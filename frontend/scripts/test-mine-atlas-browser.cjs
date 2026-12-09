// Chromium candidate test: only loopback files plus intercepted mock APIs.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const puppeteer=require(process.env.PUPPETEER_MODULE||'/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const base=process.env.TEST_BASE||'http://127.0.0.1:4189';
assert.match(base,/^http:\/\/127\.0\.0\.1:\d+$/);
const out=process.env.EVIDENCE_DIR||'/tmp/mine-atlas-evidence';
fs.mkdirSync(out,{recursive:true});
const user={id:'mock',name:'Mock traveler',role:'user',credits_enabled:false};
const deck=require('../../data/cards.json');
const indices=[0,3,10,23,27,38,48,60,75];
const fixture=deck.map((c,i)=>({...c,owned:indices.includes(i),count:i===3?4:1,foil_count:i===3?2:0,image_url:'/assets/cards/'+c.slug+'.webp',first_obtained_at:new Date(Date.UTC(2026,11,indices.includes(i)?12-indices.indexOf(i):1+(i%27))).toISOString()}));
fixture.push({...fixture[0],slug:'mock-secret',owned:false,rarity:'hidden',name_en:'Mock Secret Name'});
const stats={};
(async()=>{
 const browser=await puppeteer.launch({executablePath:process.env.CHROME_PATH||'/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell',args:['--no-sandbox']});
 try {
 for(const [width,height] of [[390,844],[1440,900]]){
  const ctx=await browser.createBrowserContext(),p=await ctx.newPage();const errors=[];let mode='owned',failed=false,boostCount=0,downloadCount=0,historySource;
  p.on('pageerror',e=>errors.push(e.message));
  await p.setViewport({width,height});
  await p.evaluateOnNewDocument(u=>{localStorage.age_ok='1';localStorage.access_token='mock-only';localStorage.user=JSON.stringify(u);const click=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){if(this.download){window.mockDownloads=(window.mockDownloads||0)+1;return}return click.call(this)}},user);
  await p.setRequestInterception(true);
  p.on('request',r=>{const u=new URL(r.url());if(u.origin!==base)return r.abort();let q=u.pathname;
   if(!q.startsWith('/api/'))return r.continue();let data={},status=200;
   if(q.endsWith('/auth/me'))data=user;
   if(q.endsWith('/stardust/boost'))boostCount++;
   if(q.endsWith('/collection/cards')){
    if(failed){status=500;data={code:'server_error'}}else{
     const cards=mode==='empty'?fixture.map(c=>({...c,owned:false,count:0,foil_count:0})):fixture;
     const owned=cards.filter(c=>c.owned).length;data={cards,owned,total:cards.length,completion:Math.round(100*owned/cards.length),stardust:500,foil_count:owned?2:0,next_boost:boostCount?'resonance':null,achievements:{earned:[{code:'mock_badge'}],next_collection_milestone:10}};
    }
   }
   if(q==='/api/me/collection'){historySource=u.searchParams.get('source');data={items:[{kind:'daily',id:1,lang:'en',title_local:'Mock history',source:'mcp',created_at:'2026-12-01',summary:'Mock history summary'}]}}
   if(q==='/api/me/collection/daily/1')data={kind:'daily',card:fixture[0],content:'Mock history detail'};
   return r.respond({status,contentType:'application/json',body:JSON.stringify(data)});
  });
  const go=async(lang='en')=>{await p.goto(base+'/mine?lang='+lang);await p.waitForSelector('.mine-atlas')};
  const tab=async(i)=>p.click(`.mine-atlas .board-tabs button:nth-child(${i})`);
  const chip=async(i)=>p.click(`.mine-atlas .filter-chips button:nth-child(${i})`);
  const toolbar=()=>p.evaluate(()=>{const b=document.querySelector('.atlas-toolbar');const a=document.querySelector('#mine-atlas-title');window.scrollTo(0,scrollY+a.getBoundingClientRect().bottom+16-Number.parseFloat(getComputedStyle(b).top))});
  const capture=async(name)=>{
   const layout=await p.evaluate(()=>({width:innerWidth,height:innerHeight,docWidth:document.documentElement.scrollWidth,title:document.querySelector('main h1')?.innerText,errors:document.querySelectorAll('main .error-card').length}));
   assert.deepEqual([layout.width,layout.height,layout.docWidth],[width,height,width]);assert.equal(layout.errors,0);assert.ok(layout.title);
   await p.screenshot({path:path.join(out,`${width}-${name}.png`)});
  };
  const count=()=>p.$$eval('.atlas-card',c=>c.length);
  await go();assert.equal(await count(),9);assert.equal(await p.$eval('.atlas-options select',e=>e.value),'recent');
  assert.deepEqual(await p.$$eval('.recent-cards small',e=>e.map(n=>n.textContent)),indices.slice(0,6).map(i=>fixture[i].name_en));
  assert.equal(await p.$$eval('header .site-nav-link',n=>n.length),6);
  await capture('default-top');await toolbar();await capture('default-owned');
  await tab(1);assert.equal(await count(),79);await capture('all');
  const scroll=await p.evaluate(async()=>{const bar=document.querySelector('.atlas-toolbar'),nav=document.querySelector('header');let worst=0,old=performance.now();for(let i=0;i<45;i++){window.scrollBy(0,50);await new Promise(requestAnimationFrame);const now=performance.now();worst=Math.max(worst,now-old);old=now}return {top:bar.getBoundingClientRect().top,header:nav.getBoundingClientRect().bottom,worst,scrollY}});
  assert.ok(scroll.top>=scroll.header-1 && scroll.scrollY>1500);assert.ok(scroll.worst<500,JSON.stringify(scroll));stats[width]={scroll};
  await toolbar();await tab(3);assert.equal(await count(),70);await capture('missing');
  const input='.mine-atlas input[type=search]';await p.type(input,'Mock Secret Name');assert.equal(await count(),0);
  await p.$eval('.mine-atlas .empty-state button',e=>e.click());await p.waitForFunction(()=>document.querySelectorAll('.atlas-card').length===9);await toolbar();await tab(1);await p.focus(input);await p.keyboard.sendCharacter(fixture[0].name_ja);await p.waitForFunction(()=>{const n=document.querySelectorAll('.atlas-card').length;return n>0&&n<79});await capture('search');
  await p.focus(input);await p.keyboard.down('Control');await p.keyboard.press('a');await p.keyboard.up('Control');await p.keyboard.press('Backspace');
  await chip(6);assert.ok(await count()>0 && await count()<79);await capture('rarity');await chip(1);
  await p.select('.atlas-options select','name');await capture('sort-name');
  assert.equal(await p.$eval('.atlas-group progress',e=>e.max),22);await capture('group-progress');
  const open=async(sel)=>{await p.$eval(sel,e=>{e.focus();e.click()});await p.waitForSelector('.atlas-dialog[role=dialog]')};
  await open('.atlas-card.owned');assert.ok((await p.$eval('.atlas-dialog',e=>e.innerText)).includes('Obtained:'));await capture('detail-owned');
  await p.click('.atlas-actions button');downloadCount=await p.evaluate(()=>window.mockDownloads);assert.equal(downloadCount,1);
  await p.keyboard.press('Escape');await p.waitForSelector('.atlas-dialog',{hidden:true});assert.equal(await p.evaluate(()=>document.activeElement.classList.contains('atlas-card')),true);
  await open('.atlas-group:not(:last-child) .atlas-card.locked');assert.ok(await p.$('.atlas-dialog img'));await capture('detail-missing');
  await p.mouse.click(2,2);await p.waitForSelector('.atlas-dialog',{hidden:true});
  await open('.atlas-group:last-child .atlas-card.locked');assert.equal(await p.$('.atlas-dialog img'),null);assert.equal(await p.$eval('.atlas-dialog h2',e=>e.innerText),'?');await capture('detail-hidden');
  await p.click('.atlas-dialog .x');await toolbar();await p.click('.atlas-density button:nth-child(2)');await capture('small');
  await go();assert.equal(await p.$eval('.atlas-density button:nth-child(2)',e=>e.getAttribute('aria-pressed')),'true');
  await p.click('.boost-actions button');await p.waitForFunction(()=>document.querySelector('.boost-actions button').disabled);assert.equal(boostCount,1);
  await p.click('.history summary');await p.select('.history select','mcp');await p.waitForSelector('.history-record-grid button');assert.equal(historySource,'mcp');
  await p.click('.history-record-grid button');await p.waitForSelector('.modal .reading');assert.match(await p.$eval('.modal .reading',e=>e.innerText),/Mock history detail/);
  if(width===390){
   const {I18N_ROWS}=await import('../src/dictionaries.mjs');
   for(const [i,lang] of ['zh','en','ja','ko','es','fr','de'].entries()){
    await go(lang); const labels=await p.$$eval('.mine-atlas .board-tabs button, .mine-atlas .filter-chips button, .mine-atlas option, .atlas-density button',e=>e.map(n=>n.textContent));
    const keys=['atlasAll','atlasOwned','atlasMissing','allRarities','rarity_common','rarity_uncommon','rarity_rare','rarity_epic','rarity_legendary','rarity_hidden','sortDeck','sortRecent','sortRarity','sortName','gridLarge','gridSmall'];
    assert.deepEqual(labels,keys.map(key=>I18N_ROWS.find(r=>r[0]===key)[i+1]));
    assert.notEqual(await p.$eval('.bottom-nav a span',e=>e.textContent),'navHome');
   }
  }
  failed=true;await p.goto(base+'/mine?lang=en');await p.waitForSelector('.mine-page .error-card');failed=false;await p.click('.mine-page .error-card button');await p.waitForSelector('.mine-atlas');
  mode='empty';await go();assert.equal(await count(),79);assert.equal(await p.$eval('.atlas-options select',e=>e.value),'deck');assert.ok(await p.$('.collection-empty-slot a'));await capture('empty');
  const overlap=await p.evaluate(()=>{window.scrollTo(0,document.body.scrollHeight);const nav=document.querySelector('.bottom-nav'),footer=document.querySelector('footer');const a=nav.getBoundingClientRect(),b=footer.getBoundingClientRect();return Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top))*Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))});assert.equal(overlap,0);stats[width].bottomNavOverlap=overlap;
  await p.evaluate(()=>localStorage.removeItem('access_token'));const guest=await ctx.newPage();await guest.setViewport({width,height});await guest.goto(base+'/mine?lang=en');await guest.waitForSelector('.guest-preview');await guest.screenshot({path:path.join(out,`${width}-guest.png`)});await guest.close();
  assert.deepEqual(errors,[]);await ctx.close();
 }
 fs.writeFileSync(path.join(out,'metrics.json'),JSON.stringify(stats,null,2));console.log('Atlas browser tests passed at 390×844 and 1440×900',stats);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

// Dedicated mock fixture at 4196; never targets the normal 4191 service.
const {chromium} = require('../frontend/node_modules/playwright');
const fs = require('fs');
const out = '/home/ubuntu/tarot-v211-evidence/round4/states/ssr';
(async () => {
  fs.mkdirSync(out, {recursive:true});
  const browser = await chromium.launch({headless:true});
  const results = [];
  try {
    for (const width of [390, 1440]) {
      const page = await browser.newPage({viewport:{width,height:900},javaScriptEnabled:false});
      for (const lang of ['zh','en','ja','ko','es','fr','de']) {
        for (const route of ['privacy','terms','odds','about','cards/the-fool']) {
          const response = await page.goto(`http://127.0.0.1:4196/${route}?lang=${lang}`);
          await page.locator('h1').waitFor();
          const check = await page.evaluate(() => ({
            overflow:document.documentElement.scrollWidth > innerWidth,
            links:[...document.querySelectorAll('a')].map(a => {const r=a.getBoundingClientRect();return {href:a.getAttribute('href'),width:r.width,height:r.height};}),
            title:document.querySelector('h1').textContent,
            lang:document.documentElement.lang,
            scripts:document.scripts.length
          }));
          if(response.status()!==500 || check.overflow || check.scripts || check.links.some(a=>a.width<44||a.height<44)) throw Error(JSON.stringify(check));
          const retry = await Promise.all([page.waitForNavigation(),page.locator('a').first().click()]);
          if(retry[0].status()!==500) throw Error('retry did not reach injected render failure');
          const file = `${route.replaceAll('/','-')}-${lang}-${width}.png`;
          await page.screenshot({path:`${out}/${file}`,fullPage:true});
          results.push({route,lang,width,status:response.status(),cache:response.headers()['cache-control'],vary:response.headers().vary,retryStatus:retry[0].status(),fault:'mock main._page raises RuntimeError in dedicated ASGI app; no lifespan, no API mounted',javascript:false,file,...check});
        }
      }
      await page.close();
    }
    fs.writeFileSync(`${out}/browser-results.json`,JSON.stringify(results,null,2));
    console.log(`${results.length} SSR mock screenshots and retry checks passed`);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

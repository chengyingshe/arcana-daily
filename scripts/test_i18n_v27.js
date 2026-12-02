const puppeteer = require('/home/ubuntu/mobiletest/node_modules/puppeteer-core');
const EXE = '/home/ubuntu/mobiletest/chrome-headless-shell/linux-158.0.8127.91/chrome-headless-shell-linux64/chrome-headless-shell';
(async () => {
  const browser = await puppeteer.launch({ executablePath: EXE, args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 900 });
  await page.goto('http://127.0.0.1:18027/', { waitUntil: 'networkidle0' });
  await page.evaluate(() => localStorage.setItem('lang', 'zh'));
  await page.reload({ waitUntil: 'networkidle0' });
  for (const button of await page.$$('button')) {
    const text = await button.evaluate(element => element.textContent);
    if (text.includes('年满')) { await button.click(); break; }
  }
  await page.waitForSelector('select');
  await page.select('select', 'en');
  await new Promise(resolve => setTimeout(resolve, 300));
  const en = await page.evaluate(() => ({ text: document.body.innerText, lang: document.documentElement.lang }));
  if (!en.text.includes('Meanings')) throw Error('English navigation missing');
  for (const word of ['牌义', '我的塔罗', '登录', '隐私', '条款']) if (en.text.includes(word)) throw Error(`Unexpected Chinese UI word: ${word}`);
  await page.select('select', 'ja');
  await new Promise(resolve => setTimeout(resolve, 300));
  const ja = await page.evaluate(() => ({ text: document.body.innerText, lang: document.documentElement.lang }));
  if (!ja.text.includes('カードの意味')) throw Error('Japanese navigation missing');
  console.log(JSON.stringify({ englishNavigation: true, englishChineseUiAbsent: true, englishHtmlLang: en.lang, japaneseNavigation: true, japaneseHtmlLang: ja.lang }));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });

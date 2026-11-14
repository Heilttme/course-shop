const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../frontend');
const out = path.join(root, 'materials');
const evidence = path.resolve(__dirname, '../evidence');
const server = http.createServer((req, res) => {
  const requested = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
  const name = requested.startsWith('/shop/') ? requested.slice(5) : requested;
  const filename = path.resolve(root, '.' + name);
  if (!filename.startsWith(root + path.sep)) { res.writeHead(403); res.end(); return; }
  try {
    const types = {'.html':'text/html; charset=utf-8','.css':'text/css','.woff2':'font/woff2','.png':'image/png','.jpg':'image/jpeg','.json':'application/json'};
    res.setHeader('Content-Type', types[path.extname(filename)] || 'application/octet-stream');
    res.end(fs.readFileSync(filename));
  } catch { res.writeHead(404); res.end(); }
});
(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}/materials/`;
  const browser = await chromium.launch({headless:true,channel:'chrome'});
  try {
    const page = await browser.newPage({viewport:{width:960,height:900}});
    const failures=[];
    page.on('response',r=>{if(r.status()>=400)failures.push({url:r.url(),status:r.status()});});
    for (const name of ['components','data','network','database','broker','backup','build','security']) {
      await page.goto(base+`proof-${name}.html`);
      await page.screenshot({path:path.join(out,`proof-${name}.png`),fullPage:true});
    }
    await page.setViewportSize({width:1280,height:720});
    await page.goto(base+'index.html');
    await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()));});
    await page.emulateMedia({media:'print'});
    const overflow=await page.evaluate(()=>{
      return [...document.querySelectorAll('.slide')].flatMap((s,i)=>{
        const footer=s.querySelector('footer').getBoundingClientRect();
        const content=[...s.children].filter(c=>c.tagName!=='FOOTER');
        let last=Math.max(...content.map(c=>c.getBoundingClientRect().bottom));
        if(last>footer.top-8){s.classList.add('compact');last=Math.max(...content.map(c=>c.getBoundingClientRect().bottom));}
        return last>footer.top-8?[{slide:i+1,title:s.querySelector('h1').textContent,overlap:Math.round(last-footer.top)}]:[];
      });
    });
    if(overflow.length)throw new Error('Slides overlap footer: '+JSON.stringify(overflow));
    const compact=await page.locator('.slide.compact').evaluateAll(xs=>xs.map(x=>[...x.parentNode.querySelectorAll('.slide')].indexOf(x)+1));
    const index=path.join(out,'index.html');
    if(compact.length){let n=0;fs.writeFileSync(index,fs.readFileSync(index,'utf8').replace(/<section class="slide">/g,()=>`<section class="slide${compact.includes(++n)?' compact':''}">`));}
    await page.pdf({path:path.join(out,'presentation.pdf'),printBackground:true,preferCSSPageSize:true});
    await page.locator('.slide').first().screenshot({path:path.join(evidence,'colloquium-presentation-cover.png')});
    const count=await page.locator('.slide').count();
    const broken=await page.locator('img').evaluateAll(xs=>xs.filter(i=>!i.naturalWidth).map(i=>i.src));
    if(failures.length||broken.length)throw new Error(JSON.stringify({failures,broken}));
    const result={status:'passed',slides:count,brokenImages:broken,failedResources:failures,overflow:[],compactSlides:compact,pdfBytes:fs.statSync(path.join(out,'presentation.pdf')).size};
    fs.writeFileSync(path.join(evidence,'colloquium-materials.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.close());

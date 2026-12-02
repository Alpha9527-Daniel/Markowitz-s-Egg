import puppeteer from 'puppeteer-core';
const b = await puppeteer.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe', headless:'new', args:['--hide-scrollbars']});
const p = await b.newPage();
await p.setViewport({width:1440,height:900});
await p.goto('http://127.0.0.1:1313/macro/liquidity/',{waitUntil:'networkidle2'});
await new Promise(r=>setTimeout(r,1500));
const out = await p.evaluate(()=>{
  const cards=[...document.querySelectorAll('.lq-card')].map(c=>({cls:c.className, w:Math.round(c.getBoundingClientRect().width)}));
  const ch=[...document.querySelectorAll('.lq-card .chart')].map(c=>{
    const r=c.getBoundingClientRect();
    const cv=c.querySelector('canvas');
    const ec=window.echarts&&window.echarts.getInstanceByDom(c);
    return {w:Math.round(r.width), h:Math.round(r.height), canvas:cv?Math.round(cv.getBoundingClientRect().width):null, opt:ec?ec.getWidth():null};
  });
  return {cards, ch, content: Math.round(document.querySelector('.lq-card').parentElement.getBoundingClientRect().width)};
});
console.log(JSON.stringify(out,null,1));
await b.close();

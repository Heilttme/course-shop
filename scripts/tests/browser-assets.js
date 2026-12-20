async (page) => {
 const p=page;
 await p.setViewportSize({width:1440,height:1000});
 const bad=[];const requests=[];const transportErrors=[];
 p.on('requestfailed',r=>transportErrors.push({path:new URL(r.url()).pathname,error:r.failure()?.errorText}));
 p.on('response',r=>{const value={path:new URL(r.url()).pathname,status:r.status()};requests.push(value);if(r.status()>=400)bad.push(value);});
 await p.goto('https://15073.koara.live/shop/');
 await p.getByRole('heading',{name:'Для вашего ритма'}).scrollIntoViewIfNeeded();
 await p.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode().catch(()=>null)));});
 const brokenImages=await p.locator('img').evaluateAll(xs=>xs.filter(i=>!i.naturalWidth).map(i=>i.src));
 const fontErrors=await p.evaluate(()=>[...document.fonts].filter(f=>f.status==='error').map(f=>({family:f.family,style:f.style,weight:f.weight})));
 const result={status:bad.length||brokenImages.length||transportErrors.length||fontErrors.length?'failed':'passed',bad,requests,brokenImages,transportErrors,fontErrors};
 return result;
}

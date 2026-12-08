/* Isolated Chromium screenshot fixture. Never reads the live companion API. */
const {chromium}=require('playwright');
const http=require('node:http');
const fs=require('node:fs/promises');
const path=require('node:path');
const root=path.resolve(__dirname,'..');
(async()=>{
  const server=http.createServer(async(req,res)=>{
    const name=req.url.split('?')[0];
    if(name.startsWith('/api/')||name==='/ws'){res.writeHead(404);return res.end();}
    const files={'/':'web/index.html','/assets/app.js':'web/app.js','/assets/style.css':'web/style.css','/assets/deck.css':'web/deck.css'};
    if(!files[name]){res.writeHead(404);return res.end();}
    res.setHeader('Content-Type',name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html');
    res.end(await fs.readFile(path.join(root,files[name])));
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const browser=await chromium.launch({headless:true,...(process.env.CHROME_EXECUTABLE?{executablePath:process.env.CHROME_EXECUTABLE}:{})});
  try{
    const page=await browser.newPage({viewport:{width:1200,height:880},deviceScaleFactor:2});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/?mode=demo`);
    await page.locator('#source-pill').filter({hasText:'DEMO'}).waitFor();
    const target=path.join(root,'docs/screenshots');await fs.mkdir(target,{recursive:true});
    for(const [name,selector] of [['overview',null],['agents','.deck-nav [data-nav="agents"]'],['alerts','.deck-nav [data-nav="notices"]'],['settings','#settings-button']]){
      if(selector)await page.locator(selector).click();
      await page.screenshot({path:path.join(target,`${name}.png`)});
    }
    // Demonstration controls must never make requests that could execute actions.
    let mutations=0;page.on('request',r=>{if(r.method()!=='GET')mutations++;});
    await page.locator('.deck-nav [data-nav="home"]').click();
    await page.locator('[data-favorite="hermes"]').click();
    if(mutations||errors.length)throw new Error(JSON.stringify({mutations,errors}));
    console.log('Captured four browser preview screens with synthetic data; no action requests.');
  } finally{await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});

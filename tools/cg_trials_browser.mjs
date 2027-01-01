// Standalone smoke check against the unmodified on-disk trial set. Do not retain mock ballots.
import fs from "node:fs";
import path from "node:path";
import {pathToFileURL} from "node:url";
import assert from "node:assert/strict";
const {chromium} = await import(process.env.LAB_PLAYWRIGHT?pathToFileURL(process.env.LAB_PLAYWRIGHT).href:"playwright");
const [room, output] = process.argv.slice(2);
const data=JSON.parse(fs.readFileSync(path.join(room,"proof.json")));
const browser=await chromium.launch({executablePath:process.env.LAB_BROWSER,headless:true,args:["--disable-gpu","--mute-audio","--disable-background-networking"]});
try{
  for(const width of [1440,768,375]){
    const page=await browser.newPage({viewport:{width,height:970},deviceScaleFactor:1,acceptDownloads:true});
    const errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    page.on('request',req=>{if(/^https?:/.test(req.url()))errors.push(req.url())});
    await page.goto(pathToFileURL(path.join(room,'index.html')).href);
    const buttons=page.getByRole("navigation").getByRole("button");
    assert.equal(await buttons.count(),5);
    for(let i=0;i<5;i++){
      await buttons.nth(i).click();
      await page.getByRole("textbox").fill("test-"+i);
      for(const k of [1,0]){
        await page.locator("#mode button").nth(k).click();
        await page.locator("img").evaluateAll(xs=>Promise.all(xs.map(x=>x.decode())));
        assert.equal(await page.locator("#cold img").count(),4);
        const rows=data.frames.slice(i*4,i*4+4);
        assert.deepEqual(await page.locator('#cold img').evaluateAll(xs=>xs.map(x=>x.getAttribute('src'))),rows.map(r=>r['ab'[k]].name));
        assert.equal(await page.locator("#source img").count(),rows.filter(x=>x.master).length);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
      }
    }
    await buttons.first().click();
    assert.equal(await page.getByRole("textbox").inputValue(),"test-0");
    const event=page.waitForEvent('download');await page.locator('#export').click();
    const download=await event;
    const ballot=JSON.parse(fs.readFileSync(await download.path()));
    assert.equal(ballot.review,data.id);assert.equal(ballot.signed_off,false);
    assert.deepEqual(ballot.notes,Array.from({length:5},(_,i)=>'test-'+i));
    await download.delete();await page.getByRole("textbox").fill('');
    if(output)await page.screenshot({path:path.join(output,'cuts-'+width+'.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    await page.close();
    console.log(width,'verified',data.id);
  }
}finally{await browser.close()}

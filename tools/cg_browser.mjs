/* Exercise a local review produced by tools.cg_board. No server or cloud required. */
import {pathToFileURL} from 'node:url';
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
const [folder,queue,out] = process.argv.slice(2);
const {chromium} = await import(process.env.LAB_PLAYWRIGHT ? pathToFileURL(process.env.LAB_PLAYWRIGHT).href : "playwright");
const browser = await chromium.launch({executablePath:process.env.LAB_BROWSER,headless:true,args:['--mute-audio']});
try{
for(const width of [360,768,1440]){
 const p=await browser.newPage({viewport:{width,height:950},deviceScaleFactor:1});
 const err=[];
 p.on("pageerror",e=>err.push(e.message));
 p.setDefaultTimeout(15000);
 await p.goto(pathToFileURL(path.join(folder,"镜证-湿磨审片.html")).href);
 const $=q=>p.locator(q);
 await p.waitForFunction(()=>document.querySelector("video").readyState>=1);
 assert.equal(await $("details").count(),100);
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),width);
 for(const item of [1,2,3,4,5]){
  await $("#area").selectOption({index:item});
  assert.equal(await $("details").count(),20);
 }
 await $("#area").selectOption({index:0});
 await $("#q").fill("21.49.0");assert.equal(await $("details").count(),1);
 await $("summary").click();
 assert.ok(await $("details[open]").isVisible());
 await $("#q").fill("xyz-bad");assert.equal(await $("details").count(),0);
 await $("#q").fill("");
 await $("#prev").click();assert.equal(await $("#clock").textContent(),"F0001");
 await $("#shots button").nth(3).click();
 await p.waitForFunction(()=>document.querySelector("#clock").textContent==="F0721"&&!document.querySelector("video").seeking);
 await $("#next").click();assert.equal(await $("#clock").textContent(),"F0722");
 await $("#memo").fill("矿团下落时复核衬板边缘");
 await $("#mark").click();
 await $("#prev").click();
 assert.equal(await $("#clock").textContent(),"F0721");
 await $("#notes button").click();
 assert.equal(await $("#clock").textContent(),"F0722");
 const [download] =await Promise.all([p.waitForEvent("download"),$("#save").click()]);
 const parsed=JSON.parse(fs.readFileSync(await download.path()));
 assert.deepEqual(parsed.notes,[{frame:722,text:"矿团下落时复核衬板边缘"}]);
 assert.equal(parsed.signed_off,false);
 await $("#data").setInputFiles(path.join(queue,"status.json"));
 await $("#message").filter({hasText:"已读取快照"}).waitFor();
 const before=await $("#count").textContent();
 const state=JSON.parse(fs.readFileSync(path.join(queue,"status.json")));
 for(const raw of ["{","{}",JSON.stringify({...state,job:"f".repeat(64)})]){
  await $("#data").setInputFiles({name:"bad.json",mimeType:"application/json",buffer:Buffer.from(raw)});
  await $("#message").filter({hasText:"保留原快照"}).waitFor();
  assert.equal(await $("#count").textContent(),before);
 }
 await $("#data").setInputFiles(path.join(queue,"status.json"));
 await $("#message").filter({hasText:"已读取快照"}).waitFor();
 await $("#shots button").nth(4).click();
 await p.evaluate(()=>document.querySelector("video").currentTime=42.5);
 await p.waitForFunction(()=>!document.querySelector("video").seeking);
 await p.evaluate(()=>window.scrollTo(0,0));
 await p.screenshot({path:path.join(out,"cg-"+width+".png")});
 p.once("dialog",d=>d.accept());
 await $("#file").setInputFiles(path.join(folder,"review/Cycles-72.mp4"));
 await $("#message").filter({hasText:"仅供播放"}).waitFor();
 assert.equal(await $("#notes button").count(),0);
 assert.deepEqual(err,[]);
 console.log("PASS",width);
 await p.close();
}
}finally{await browser.close()}

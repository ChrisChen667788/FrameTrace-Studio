/* Browser regression for a real locally generated proof packet. */
import {pathToFileURL} from "node:url";
import path from "node:path";
import fs from "node:fs";
import assert from "node:assert/strict";
const [root, folder, out]=process.argv.slice(2);
const {chromium}=await import(process.env.LAB_PLAYWRIGHT?pathToFileURL(process.env.LAB_PLAYWRIGHT).href:"playwright");
const browser=await chromium.launch({headless:true,executablePath:process.env.LAB_BROWSER,args:["--mute-audio","--disable-gpu","--disable-background-networking"]});
const pkg=JSON.parse(fs.readFileSync(path.join(root,"packet.json")));
const packet=JSON.parse(pkg.scope);
try {
 for(const width of [1440,768,375]){
  const page=await browser.newPage({viewport:{width,height:1040},deviceScaleFactor:1,acceptDownloads:true});
  const err=[];
  page.on("pageerror",x=>err.push(x.message));
  page.on("request", req=>{if(/^https?:/.test(req.url()))err.push("remote request");});
  const $=s=>page.locator(s);
  const ready=()=>page.waitForFunction(()=>document.querySelector("#mark").disabled===false);
  const seek=()=>page.waitForFunction(()=>{const v=document.querySelector("video");return !v.seeking && v.readyState>1;});
  const fits=async()=>assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  page.setDefaultTimeout(18000);
  await page.goto(pathToFileURL(path.join(root,"复核台.html")).href);
  if(await page.evaluate(()=>!window.ftRoom.media))await $("#movie").setInputFiles(path.join(folder,"cycles.mp4"));
  await ready();await fits();
  assert.equal(await $("#cuts button").count(),6);
  assert.equal(await $("#cuts button:disabled").count(),6-Math.ceil(packet.frame_count/240));
  await $("#next").click();await seek();
  assert.equal(await $("#pos").innerText(),"F0002");
  await page.keyboard.press("Shift+ArrowRight");await seek();
  assert.equal(await $("#pos").innerText(),"F0026");
  await $("#scrub").evaluate(e=>{e.value=97;e.dispatchEvent(new Event("input"));});
  await seek();assert.equal(await $("#pos").innerText(),"F0097");
  await page.mouse.move(2,3);
  await page.screenshot({path:path.join(out,"review-"+width+".png"),animations:"disabled"});
  if(packet.issues.length){
    await $("#alertJump").click();await seek();
    const current=Number(await $("#scrub").inputValue());
    assert.ok(packet.issues.includes(current));
    const n=packet.native?.find(x=>x.frame===current);
    if(n){
      await $("#overlay").click();
      assert.equal(await $("#heat rect").count(),n.tiles.length);
      assert.ok(await $("#heat").isVisible());
      await fits();
      if(width===1440)await page.screenshot({path:path.join(out,"cut-overlay.png")});
      await $("#overlay").click();assert.ok(await $("#heat").isHidden());
    }
  }
  await $("#name").fill("demo");
  await $("#memo").fill("检查材质");await $("#mark").click();
  await $("#role").selectOption("industrial");
  assert.equal(await $("#marks div").count(),0);
  await $("#role").selectOption("director");
  assert.equal(await $("#marks div").count(),1);
  await $("#notes").fill("测试草稿");
  await $("#decide").selectOption("revise");
  assert.ok(await $("#decide option[value=approve]").isDisabled());
  const pending=page.waitForEvent("download");await $("#save").click();
  const download=await pending;
  const doc=JSON.parse(fs.readFileSync(await download.path()));
  assert.equal(doc.packet,pkg.id);assert.equal(doc.reviewer,"demo");assert.equal(doc.decision,"revise");
  assert.equal(doc.frames[0].frame,Number(await $("#scrub").inputValue()));
  await download.delete();
  await $("#marks button:last-child").click();
  assert.equal(await $("#marks div").count(),0);
  await $("button[data-tab=evidence]").click();await fits();
  assert.equal(await $("#modules article").count(),5);
  await $("button[data-tab=catalog]").click();await fits();
  assert.equal(await $("details").count(),100);
  for(let i=1;i<=5;i++){
    await $("#area").selectOption({index:i});assert.equal(await $("details").count(),20);
  }
  await $("#q").fill("24.49.0");assert.equal(await $("details").count(),1);
  await $("summary").click();await fits();
  await $("button[data-tab=review]").click();
  // The accompanying voiced proxy has exactly the same picture duration as the clean original.
  await $("#movie").setInputFiles(path.join(folder,"sound.mp4"));
  await page.waitForFunction(()=>document.querySelector("#status").textContent.includes("净片摘要不符"));
  const corrupted={...pkg,scope:pkg.scope.replace(packet.movie,"f".repeat(64))};
  await $("#packet").setInputFiles({name:"packet.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(corrupted))});
  await page.waitForFunction(()=>document.querySelector("#status").textContent.includes("无法读取"));
  page.once("dialog",d=>d.accept());
  await $("#packet").setInputFiles(path.join(root,"packet.json"));
  await page.waitForFunction(()=>document.querySelector("#status").textContent.includes("请选择匹配"));
  await $("#movie").setInputFiles(path.join(folder,"cycles.mp4"));await ready();
  assert.deepEqual(err,[]);
  await page.close();
  console.log(width,"review / seek / marks / role / export / evidence / 100 rows / reject + reload OK");
 }
}finally{await browser.close();}

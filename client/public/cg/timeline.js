"use strict";
const $ = name => document.getElementById(name);
const media = $("player"), payload = window.ftReview || {};
let plan, tick, total, title, pending, objectURL, locked = false, revision = 0, notes = [];
const report = msg => $("message").textContent = msg;
const stamp = n => "F"+String(n).padStart(4,"0");
const label = (tag, text) => {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
};
const hash = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join("");
function canonical(o) {
  if (Array.isArray(o)) return "["+o.map(canonical).join(",")+"]";
  if (o !== null && typeof o === "object")
    return "{"+Object.keys(o).sort().map(k=>JSON.stringify(k)+":"+canonical(o[k])).join(",")+"}";
  return JSON.stringify(o);
}
function frameAt(seconds) {
  let lo = 0, hi = total, t = seconds/tick + 1e-6;
  while (lo+1<hi) {
    const mid = Math.floor((hi+lo)/2);
    if (plan.edges[mid] <= t) lo=mid; else hi=mid;
  }
  return lo+1;
}
function show(n) {
  const i=plan.shots.findIndex(row=>row.end>=n);
  const shot=plan.shots[i];
  $("clock").textContent=stamp(n)+" / "+total;
  $("pts").textContent=(plan.edges[n-1]*tick).toFixed(5)+" s  ·  源 "+stamp(plan.sources[n-1]);
  $("scrub").value=n;
  $("prev").disabled=!locked||n===1;
  $("next").disabled=!locked||n===total;
  $("mark").disabled=!locked||plan.uncertain.includes(n)||media.seeking;
  if(plan.uncertain.includes(n)) report("时间戳或帧时长有歧义，已暂停本帧标记。");
  if (title!==i) {
    $("shot").textContent=shot.title;
    $("note").textContent=shot.note||"请逐帧核对当前镜头。";
    $("detail").textContent=stamp(shot.start)+" – "+stamp(shot.end)+"  ·  "+(shot.rate==="0"?"定格":"源帧步幅 "+shot.rate);
    Array.from($("shots").children).forEach((b,j)=>b.setAttribute("aria-current",String(i===j)));
    title=i;
  }
}
function seek(n) {
  if(!locked) {report("请先载入匹配的片源。");return;}
  const k=Math.max(1,Math.min(n,total));
  media.pause();
  pending=k;
  report(plan.uncertain.includes(k)?"时间码待核对。":"定位至 "+stamp(k)+"，可用左右方向键逐帧查看。");
  media.currentTime=(plan.edges[k-1]+(plan.edges[k]-plan.edges[k-1])/2)*tick;
  show(k);
}
function setLocked(value) {
  locked=value;
  for(const id of ["scrub","prev","next","mark"]) $(id).disabled=!locked;
}
setLocked(false);
media.addEventListener("seeked",()=>{
  if(!locked)return;
  const n=frameAt(media.currentTime);
  if(pending&&n!==pending) report("浏览器未定位到目标帧，请核实时间码。");
  pending=0;
  show(n);
});
media.addEventListener("timeupdate",()=>{if (locked&&!media.seeking&&!pending) show(frameAt(media.currentTime));});
media.addEventListener("seeking",()=>{$("mark").disabled=true;});
media.addEventListener("error",()=>{setLocked(false);report("本机无法解码所选视频。");});
media.addEventListener("loadedmetadata",()=>{
  const end=plan.edges[total]*tick;
  if(!Number.isFinite(media.duration)||Math.abs(media.duration-end)>Math.max(.05,tick)) {
    setLocked(false);report("播放器与解码时长不一致，仅供播放。");return;
  }
  setLocked(true);
  report(plan.uncertain.length?"有 "+plan.uncertain.length+" 帧需人工辨认。":"片源摘要一致。暂停后可用左右方向键逐帧查看。");
  show(1);
});
async function loadIndex(o) {
  const {timeline,...data}=o;
  const n=data.sources.length;
  if(data.schema!=="ft-timeline/1"||n<1||data.edges.length!==n+1||
     data.edges[0]!==0||data.edges.some((x,i)=>!Number.isSafeInteger(x)||(i&&data.edges[i-1]>=x))||
     data.sources.some(x=>!Number.isSafeInteger(x)||x<1)||!Array.isArray(data.uncertain)||
     data.unit.length!==2||data.unit.some(x=>!Number.isSafeInteger(x)||x<1)||
     data.shots.length<1||data.shots.at(-1).end!==n||data.shots.some((s,i)=>
       !Number.isInteger(s.end)||s.end<s.start||s.start!==(i?data.shots[i-1].end+1:1))||
     await hash(new TextEncoder().encode(canonical(data)))!==timeline) throw Error();
  if(notes.length&&!confirm("新表会清除本页意见，已导出吗？"))return;
  revision++;
  setLocked(false);
  if(objectURL) URL.revokeObjectURL(objectURL);
  media.removeAttribute("src");
  media.load();
  pending=0;title=-1;notes=[];drawNotes();
  plan=o; tick=o.unit[0]/o.unit[1]; total=n;
  $("project").textContent=o.project+"  /  "+o.revision;
  $("format").textContent=(o.variable?"VFR · 变帧率":"CFR · 固定帧率")+"  /  "+n+" 帧  /  "+(o.edges[n]*tick).toFixed(3)+" s";
  $("shots").replaceChildren();
  o.shots.forEach((row,i)=>{
    const b=label("button",String(i+1).padStart(2,"0")+"  "+row.title);
    b.onclick=()=>seek(row.start);
    $("shots").append(b);
  });
  $("digest").textContent="片源 "+o.media.slice(0,12)+"  ·  时间线 "+timeline.slice(0,12);
  $("scrub").max=n;
  $("empty").hidden=false;
  $("empty").textContent="请选择与镜头表匹配的视频";
  report("镜头表已校验，等待片源。");
  show(1);
}
async function bind(bytes) {
  const id=revision;
  if(bytes.byteLength!==plan.bytes||await hash(bytes)!==plan.media||id!==revision) throw Error();
  if(objectURL) URL.revokeObjectURL(objectURL);
  setLocked(false);
  pending=0;
  objectURL=URL.createObjectURL(new Blob([bytes],{type:"video/mp4"}));
  media.src=objectURL;
  $("empty").hidden=true;
}
function select(btn,input,fn) {
  $(btn).onclick=()=>$(input).click();
  $(input).onchange=async e=>{
    const file=e.target.files[0];
    if(!file)return;
    try {await fn(file);}
    catch {report("校验失败，保留当前审阅。请核对镜头表、片源版本及文件大小。");}
    finally {e.target.value="";}
  };
}
select("plan","index",async file=>{
  if(file.size>16000000) throw Error();
  await loadIndex(JSON.parse(await file.text()));
});
select("open","movie",async file=>{
  if(!plan||file.size!==plan.bytes||file.size>512*1024**2) throw Error();
  await bind(await file.arrayBuffer());
});
$("scrub").oninput=e=>seek(Number(e.target.value));
function step(k){if(locked)seek((pending||frameAt(media.currentTime))+k);}
$("prev").onclick=()=>step(-1);
$("next").onclick=()=>step(1);
document.addEventListener("keydown",e=>{
  if(!locked||e.altKey||e.ctrlKey||e.metaKey||e.target.closest("input,select,textarea,video,[contenteditable]"))return;
  if(["ArrowRight","ArrowLeft"].includes(e.key)){e.preventDefault();step(e.key==="ArrowRight"?1:-1);}
});
function drawNotes(){
  $("notes").replaceChildren();
  $("save").disabled=$("undo").disabled=!notes.length;
  $("who").disabled=!!notes.length;
  for(const item of notes) {
    const b=label("button",stamp(item.frame)+"  "+({inspect:"待核对",repair:"需修改",keep:"可保留"})[item.opinion]+" · "+item.text);
    b.dataset.level=item.opinion;
    b.onclick=()=>seek(item.frame);
    $("notes").append(b);
  }
}
$("mark").onclick=()=>{
  if(!locked || media.seeking)return;
  media.pause();
  const frame=frameAt(media.currentTime),text=$("memo").value.trim();
  if(plan.uncertain.includes(frame))return;
  if(!/^[\p{L}\p{N}_.-]{1,48}$/u.test($("who").value.trim())||!text) {
    report("请填复核人代号和具体意见，代号中请勿使用空格。");return;
  }
  notes.push({frame,text,source:plan.sources[frame-1],pts:plan.edges[frame-1],opinion:$("opinion").value});
  $("memo").value="";drawNotes();report("意见暂存在本页，关闭前请导出。");
};
$("undo").onclick=()=>{notes.pop();drawNotes();report("已撤回末条意见。");};
$("save").onclick=()=>{
  if(!notes.length)return;
  const packet={schema:"ft-opinions/1",timeline:plan.timeline,media:plan.media,reviewer:$("who").value.trim(),notes,signed_off:false};
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(packet)],{type:"application/json"}));
  a.download="review-"+plan.timeline.slice(0,10)+".json";a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),3000);
};
drawNotes();
if(payload.progress) {
  const s=payload.progress;
  $("progress").hidden=false;
  $("sealed").textContent=s.verified+" / "+s.total+" 帧 · "+s.clips+" 段已核对 · "+new Date(s.updated*1000).toLocaleString();
}
if(payload.catalog){
  $("catalog").hidden=false;
  $("q").oninput=()=>{
    const q=$("q").value.trim().toLowerCase();
    const items=payload.catalog.filter(r=>Object.values(r).join(" ").toLowerCase().includes(q));
    $("total").textContent=items.length+" / "+payload.catalog.length+" 项 · 待独立复核";
    $("list").replaceChildren();
    for(const r of items){
      const d=label("details",""),s=label("summary","");
      s.append(label("small",r.id),label("code",r.version),label("small",r.area),label("b",r.title));
      d.append(s,label("p",r.test),label("p","待补  "+r.gap));$("list").append(d);
    }
  };
  $("q").oninput();
}
if(payload.manifest) loadIndex(payload.manifest).then(()=>{
  if(payload.preview) return bind(Uint8Array.from(atob(payload.preview),c=>c.charCodeAt(0)));
}).catch(()=>report("内嵌片源或时间轴校验失败，已暂停标记。"));

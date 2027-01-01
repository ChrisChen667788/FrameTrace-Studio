"use strict";
const byId = (id) => document.getElementById(id);
const video = byId("video"), data = window.cgReview;
const shots = [
  ["全景", "厂房全景", "先看检修平台和筒体的空间关系。暂停检查支座是否漂浮、明暗交界是否闪烁。", "装配场景 · 未完成摄影测量"],
  ["传动", "齿轮与筒体", "跟踪小齿轮、大齿圈和筒体。核对旋向、咬合位置与声音节奏。", "画面转速不能用作设备测速"],
  ["剖面", "钢球与矿团", "对照剖切边缘、提升条和钢球的接触。局部算例经过放大和慢放。", "模拟时间 0.00 – 0.64 s"],
  ["解体", "矿团近景", "跟随矿团下落，检查筒壁遮挡和离焦。连通组不等于筛分粒级。", "回看 0.18 – 0.80 s"],
  ["流动", "固液动量交换", "检查箭头与粒子的相对运动。单值包络仅用于显示，无法表示翻卷和飞溅。", "回看 0.50 – 1.80 s"],
  ["回看", "从模拟到实机", "核对结论和现场依据。尺寸、转速、给排料与破碎试验须同设备、同工况复核。", "商业配音与实测验收待补"]
];
let rows=[], notes=[], objectURL, selected=-1, loaded=false, pending=0;
const frame = () => Math.max(1, Math.min(1440,Math.floor(video.currentTime * 24 + 1e-4) + 1));
const stamp = (n) => "F" + String(n).padStart(4, "0");
function message(text) { byId("message").textContent=text; }
function element(name, text) {
  const n=document.createElement(name);
  n.textContent=text;
  return n;
}
function pick(n) {
  const i=Math.floor((n-1)/240);
  byId("clock").textContent=stamp(n);
  if (i===selected) return;
  selected=i;
  ["title","note","detail"].forEach((id,k)=>byId(id).textContent=shots[i][k+1]);
  Array.from(byId("shots").children).forEach((b,j)=>b.setAttribute("aria-current",String(j===i)));
}
function jump(n) {
  const k=Math.max(1,Math.min(1440,n));
  if (loaded) {
    video.pause();
    video.currentTime=(k-.75)/24;
  }
  pending=k;
  pick(k);
}
shots.forEach(([title],i)=>{
  const b=element("button","0"+(i+1)+" "+title);
  b.onclick=()=>jump(240*i+1);
  byId("shots").append(b);
});
pick(1);
byId("prev").onclick=()=>jump((loaded?frame():pending||1)-1);
byId("next").onclick=()=>jump((loaded?frame():pending||1)+1);
byId("open").onclick=()=>byId("file").click();
byId("load").onclick=()=>byId("data").click();
function source(url,label) {
  loaded=false;
  pending=1;
  notes=[];
  byId("notes").replaceChildren();
  byId("source").textContent=label;
  pick(1);
  byId("empty").hidden=true;
  video.src=url;
  message("");
}
video.onloadedmetadata=()=>{
  loaded=Math.abs(video.duration-60)<.01;
  if(!loaded) message("素材长度与 60 秒分镜不符，仅供播放。");
  else if (pending>1) jump(pending);
  else pick(1);
};
video.ontimeupdate=video.onseeked=()=>{if(loaded) pick(frame());};
video.onerror=()=>{loaded=false;message("无法读取视频。请检查挂载和文件格式。");};
byId("file").onchange=(e)=>{
  const f=e.target.files[0];
  if(!f) return;
  if(notes.length&&!confirm("切换视频会清除本次标记。已导出意见吗？")) {e.target.value="";return;}
  if(objectURL) URL.revokeObjectURL(objectURL);
  objectURL=URL.createObjectURL(f);
  source(objectURL,f.name+" · 自选文件，按 24 帧/秒定位");
  e.target.value="";
};
byId("mark").onclick=()=>{
  const msg=byId("memo").value.trim();
  if(!loaded||!msg){message("请载入 60 秒素材并填写意见。");return;}
  video.pause();
  const n=frame();
  notes.push({frame:n,text:msg});
  const b=element("button",stamp(n)+"  "+msg);
  b.onclick=()=>jump(n);
  byId("notes").append(b);
  byId("memo").value="";
  message("已记录于当前页面，离开前请导出。");
};
byId("save").onclick=()=>{
  if(!notes.length){message("还没有审片标记。");return;}
  const doc={movie:byId("source").textContent,fps:24,frameBase:1,notes,signed_off:false};
  const url=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
  const link=document.createElement("a");
  link.href=url;
  link.download="FrameTrace-review.json";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
};
function statusView(s) {
  const states={verified:"已校验分段",rendering:"正在渲染",interrupted:"已中断",paused:"已暂停","on-battery":"电池暂停",assembled:"净片已拼接"};
  if(!Object.hasOwn(states,s.state)||s.requested!==1440||!Number.isInteger(s.verified)||s.verified<0||s.verified>1440||
    !Number.isFinite(s.updated)||!Number.isFinite(new Date(s.updated*1000).valueOf())||!(/^[a-f0-9]{64}$/).test(s.job)||
    (data && s.job!==data.progress.job)||s.signed_off!==false||(s.state==="assembled"&&s.verified!==1440)) throw Error();
  byId("state").textContent=states[s.state];
  byId("count").textContent=s.verified+" / 1,440 帧已封装 · "+(s.verified/24).toFixed(2)+" 秒";
  byId("bar").value=s.verified;
  byId("stamp").textContent="快照 "+new Date(s.updated*1000).toLocaleString()+" · "+s.job.slice(0,8);
}
byId("data").onchange=async(e)=>{
  const f=e.target.files[0];
  if(!f) return;
  try{
    if(f.size>65536) throw Error();
    statusView(JSON.parse(await f.text()));
    message("已读取快照，未校验分段原件。");
  } catch {message("进度文件格式或工程不匹配，保留原快照。");}
  e.target.value="";
};
function filter(){
  const area=byId("area").value;
  const q=byId("q").value.trim().toLowerCase();
  const found=rows.filter(d=>(!area||d.area===area)&&Object.values(d).join(" ").toLowerCase().includes(q));
  byId("total").textContent=found.length+" / "+rows.length+" 项 · 均待独立复核";
  byId("list").replaceChildren();
  for(const d of found) {
    const det=element("details",""),s=element("summary","");
    s.append(element("small",d.id),element("code",d.version),element("small",d.area),element("b",d.title));
    det.append(s,element("p","验证方式　"+d.test),element("p","待补证据　"+d.gap));
    byId("list").append(det);
  }
  if(!found.length) byId("list").append(element("p","没有匹配项，请修改检索条件。"));
}
byId("q").oninput=byId("area").onchange=filter;
async function init(){
  if(data){
    statusView(data.progress);
    source("review/Metal-HD.mp4","Metal · 1080p · 合成旁白");
    for(const [label,url] of data.links){
      const a=element("a",label);
      a.href=url;
      a.target="_blank";
      a.rel="noopener";
      byId("links").append(a);
    }
  }
  rows=data?data.catalog:await (await fetch("/api/cg/catalog")).json();
  for(const area of new Set(rows.map(r=>r.area)))byId("area").append(element("option",area));
  filter();
}
init().catch(()=>message("清单载入失败，请检查工作台服务或离线文件。"));

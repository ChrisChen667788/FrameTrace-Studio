"use strict";
(() => {
  const data=window.ftSurface;
  if(!data || !data.pairs?.length || data.signed_off!==false) return;
  const $=id=>document.getElementById(id);
  const text=(id,t)=>{$(id).textContent=t;};
  const el=(tag,t)=>{const n=document.createElement(tag);n.textContent=t;return n;};
  const example=data.example==="flange";
  const labels={shell:"筒壳",drum:"滚筒件",drive:"传动件",static:"静态结构"};
  if (example) {
    labels.shell="法兰本体";
    labels.drive="检具";
    delete labels.drum;
    document.querySelector("h1").textContent="同一零件，哪一帧变暗了？";
    document.querySelector("footer").textContent="程序化法兰，固定机位与平面深度。F2 中法兰本体的 RGB 强度乘以 0.21，F3 与 F4 为正常对照。请勿将示例用于工件合格判定。";
  }
  const labelsByMode={
    current:["previous","current","生产帧对照。拖动分隔线，或用方向键查看同机位变化。"],
    warped:["warped","current","左侧按相机和零件运动对齐。无法匹配的区域以黑色填充。"],
    cold:["cold_a","cold_b","单独渲染的低分辨率参考。与生产原帧分开复核。"],
    heat:["current","heat","蓝色表示变暗，橙色表示变亮，灰色表示未匹配。"],
    crop:["crop_a","crop_b","384 × 216 像素裁片，取自相同的 4K 屏幕坐标。"]
  };
  if(example) {
    labelsByMode.current[2]="左右拖动查看法兰亮度。选中分隔线后也可以用方向键微调。";
    labelsByMode.warped[2]="本例机位和试件均不移动，静态对齐后仅比较色值。";
    labelsByMode.cold[2]="两侧均为未注入故障的同一幅参考图。";
  }
  const notes = new Map();
  let active=0,mode="current";
  const tabs=Array.from(document.querySelectorAll("[data-mode]"));
  function move(){
    const t=$("wipe").value;
    $("frame").style.setProperty("--x",t+"%");
    $("wipe").setAttribute("aria-valuetext","左侧显示 "+t+"%");
    text("amount",t+"%");
  }
  function switchMode(value){
    const row=data.pairs[active];
    mode=value==="crop"&&!row.crop?"current":value;
    for(const node of tabs) {
      node.setAttribute("aria-pressed",String(node.dataset.mode===mode));
      node.disabled=node.dataset.mode==="crop"&&!row.crop;
    }
    const [left,right,description]=labelsByMode[mode];
    $("a").src=row.images[left];$("b").src=row.images[right];
    text("left",mode==="heat"?(example?"测试帧":"生产帧"):"F"+row.pair[0]);
    text("right",mode==="heat"?"亮度差":"F"+row.pair[1]);
    text("explain",description);
    $("wipe").value=50;move();
  }
  function select(i){
    active=i;
    const row=data.pairs[i];
    Array.from($("pairs").children).forEach((btn,j)=>btn.setAttribute("aria-pressed",String(i===j)));
    text("status",({inspect:"需复查",no_trigger:"未触发",unresolved:"证据不足"})[row.state]);
    text("summary","有效跟踪 "+(row.coverage*100).toFixed(1)+"%　/　亮度异常区域 "+row.patch_count+" 处");
    $("bodies").replaceChildren();
    for(const [key,label] of Object.entries(labels)){
      const x=row.groups[key],tr=document.createElement("tr"),ok=x.status==="measured";
      if(ok && x.flags.length) tr.className="alert";
      const cells=[label,x.tracked.toLocaleString("zh-CN"), ok?x.mean.toFixed(2):"样本少",ok?(x.dark_fraction*100).toFixed(1)+"%":"—"];
      for(const val of cells) tr.append(el("td",val));
      $("bodies").append(tr);
    }
    text("hint","以相邻帧亮度差减去独立参考的变化量。变暗占比统计偏差不高于 −26 的有效点。");
    $("note").value=notes.get(active)||"";
    switchMode(mode);
  }
  function card(title,metric,hint){
    const box=document.createElement("article");
    box.append(el("small",title),document.createElement("br"),el("span",metric),el("p",hint));
    $("other").append(box);
  }
  const {physics:p,precision:g,playback:v}=data.other;
  if(p) card("湿磨仿真 · 轴向内力矩冲量",p.coupled_internal_nms.toExponential(2)+" N·m·s",
      "局部能量残差 "+p.coupled_energy_residual_j.toFixed(2)+" J。"+(p.convergence_proven?"收敛结果待复核。":"固体轨迹收敛待验。"));
  if(g) card("实体装配 · STEP 试配",g.bore_count+" 孔 / 间隙 "+g.gap_mm.toFixed(2)+" mm",
      g.first_contact_s===null?"本窗口未探测到接触。":"首次接触 "+g.first_contact_s.toFixed(3)+" s。名义几何试验，未作制造认证。");
  if(v) card("媒体剪辑 · 局部回读",v.verified_frames+" / "+v.source_frames+" 帧",
      "核对对白 "+v.verified_samples.toLocaleString("zh-CN")+" 个样点。缓存峰值 "+(v.cache_peak_bytes/1048576).toFixed(2)+" MiB。");
  if(!$("other").children.length) document.querySelector(".section").hidden=true;
  data.pairs.forEach((row,i)=>{
    const button=el("button","F"+row.pair.join(" – "));button.onclick=()=>select(i);$("pairs").append(button);
  });
  $("note").oninput=()=>notes.set(active,$("note").value.trim());
  $("save").onclick=()=>{
    const payload={schema:"ft.surface.notes.1",inspection:data.pin,notes:Array.from(notes).filter(e=>e[1]).map(([i,comment])=>({pair:data.pairs[i].pair,comment})),signed_off:false,replaced:false};
    const a=el("a","");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:"application/json"}));
    a.download="surface-notes.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  };
  $("wipe").oninput=move;
  tabs.forEach(node=>node.onclick=()=>switchMode(node.dataset.mode));
  text("subtitle",(example?"故障注入示例":"精渲快照")+"　 /　 F1 – "+data.prefix+"　 ·　 "+data.pairs.length+" 组已测");
  $("loading").hidden=true;$("main").hidden=false;select(0);
})();

"use strict";
(() => {
  const byId = id => document.getElementById(id);
  const message = s => { byId("message").textContent = s; };
  const flags = new Set();
  let rows = [], active = 0, area = "", marked = false;
  const el = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  function detail() {
    const item = rows.find(row => row.id === active);
    byId("detail").hidden = !item;
    if (!item) return;
    byId("num").textContent = item.area+"　/　"+item.id+"　·　"+item.version;
    byId("title").textContent = item.title;
    byId("method").textContent = item.test.replace(/^\S+\s+/, "");
    byId("entry").textContent = "python -B -m "+item.module+" --help";
    byId("gap").textContent = item.gap;
    byId("command").textContent = "python -B -m pytest -q "+item.node;
    byId("proof").textContent = item.recorded ? "本机回归通过　·　未独立签收" : "未加载测试回执　·　未独立签收";
    byId("pin").setAttribute("aria-pressed", String(flags.has(active)));
    byId("pin").textContent = flags.has(active) ? "取消标记" : "标记复核";
    for (const child of byId("list").children) {
      if (child.classList.contains("row")) child.setAttribute("aria-current",String(+child.dataset.n === active));
    }
  }
  function show() {
    const query = byId("search").value.trim().toLowerCase();
    const picked = rows.filter(row => (!area || row.area === area) && (!marked || flags.has(row.id)) &&
      [row.id,row.title,row.version,row.area,row.gap,row.test].join(" ").toLowerCase().includes(query));
    if (!picked.some(row => row.id===active)) active = picked[0]?.id || 0;
    for (const group of byId("groups").children) group.setAttribute("aria-pressed",String(area===group.dataset.area));
    byId("list").replaceChildren();
    for (const row of picked) {
      const node = el("button","");
      node.className="row";
      node.dataset.n=String(row.id);
      node.append(el("span",row.version),el("span",row.title),el("i",flags.has(row.id)?"已标记":""));
      node.setAttribute("aria-label",row.id+" "+row.version+" "+row.title+(flags.has(row.id)?" 已标记":""));
      node.onclick = () => {
        active=row.id;
        detail();
        if (matchMedia("(max-width:900px)").matches) byId("detail").focus();
      };
      byId("list").append(node);
    }
    if (!picked.length) {
      const empty=el("p","没有匹配项。请调整关键词或取消筛选。");
      empty.className="empty";
      byId("list").append(empty);
    }
    byId("count").textContent=picked.length+" 项";
    byId("only").setAttribute("aria-pressed",String(marked));
    byId("only").textContent="已标记 "+flags.size;
    byId("export").disabled=!flags.size;
    detail();
  }
  byId("only").onclick = () => {marked=!marked;show();};
  byId("search").oninput = show;
  byId("pin").onclick = () => {
    if (!active) return;
    if (flags.has(active)) flags.delete(active); else flags.add(active);
    const pos=byId("list").scrollTop;
    show();
    byId("list").scrollTop=pos;
  };
  byId("export").onclick = () => {
    const saved = rows.filter(row=>flags.has(row.id)).map(({id,version,title,gap,node})=>({id,version,title,gap,node}));
    const data={schema:"ft.review.notes.1",items:saved,signed_off:false};
    const a = el("a","");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    a.download="frametrace-review.json";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),3000);
  };
  byId("copy").onclick = async () => {
    try {await navigator.clipboard.writeText(byId("command").textContent);message("已复制复跑命令。");}
    catch {const r=document.createRange();r.selectNodeContents(byId("command"));getSelection().removeAllRanges();getSelection().addRange(r);message("已选中命令，可用快捷键复制。");}
  };
  const diagnostics={
    collision:["装配干涉",762], incomplete:["干涉检查截断",763], revision_conflict:["装配混版",760],
    uncalibrated:["实机参数待标定",840], unconverged:["时间步收敛待证",846],
    energy_open:["能量未闭合",838], torque_open:["力矩未闭合",834],
    wrong_view:["机位串镜",899], edit_gaps:["主轨空隙",853], voice_cues:["音字错位",880], rerender:["重排待处理",881]
  };
  function showChecks(info,box){
    const {issues,wrong_view_frames_inclusive:ranges}=info;
    if(info.signed_off!==false || info.published!==false || !Array.isArray(issues) ||
       issues.length!==new Set(issues).size || !issues.every(k=>typeof k==="string" && Object.hasOwn(diagnostics,k)) ||
       !Array.isArray(ranges) || ranges.length>20000 || issues.includes("wrong_view")!==(ranges.length>0) ||
       !ranges.every(a=>Array.isArray(a) && a.length===2 && a.every(Number.isSafeInteger) && a[0]>=1 && a[0]<=a[1] && a[1]<=100000000)) throw Error();
    box.append(el("strong","联检记录　·　"+issues.length+" 项待核查"));
    if (ranges.length) box.append(el("p","错机位区间（含首尾）　"+ranges.slice(0,6).map(([a,b])=>"F"+a+" – F"+b).join("　/　")+(ranges.length>6?"　等 "+ranges.length+" 段":"")));
    const group=el("div","");
    group.className="risks";
    for(const k of issues){
      const [label,id]=diagnostics[k];
      const btn=el("button",label+"　↗ "+id);
      if(!rows.some(row=>row.id===id)) {
        btn.disabled=true;
        btn.textContent=label+" · 上组 "+id;
      }
      btn.onclick=()=>{
        active=id;
        area=rows.find(row=>row.id===id).area;
        marked=false;
        byId("search").value="";
        show();
        byId("list").querySelector('[aria-current="true"]').scrollIntoView({block:"nearest"});
        byId("detail").focus();
      };
      group.append(btn);
    }
    box.append(group);
    box.hidden=false;
    message("来自独立样本的本地检查。选择问题可查看相关验证方法，需另核原件。");
  }
  byId("import").onclick = () => byId("file").click();
  byId("file").onchange=async e => {
    const f=e.target.files[0];
    e.target.value="";
    if (!f) return;
    const box=byId("preview");
    box.hidden=true;
    box.replaceChildren();
    try {
      if (f.size>8*1024*1024) throw Error();
      const info=JSON.parse(await f.text());
      if(info.scope==="independent sources, local review only") return showChecks(info,box);
      const reasons={rights:"许可待核",files:"素材缺失或被改动",stale:"旧产物需重制",gaps:"轨道缺帧",overlap:"重叠需复核"};
      if (!/^[a-f0-9]{64}$/.test(info.id)||info.signed_off!==false||info.published!==false||
          info.human_review_needed!==true||!Array.isArray(info.blockers)||!info.blockers.every(k=>Object.hasOwn(reasons,k))) throw Error();
      const stale=info.changes?.stale||[];
      const titles=info.blockers.map(k=>reasons[k]);
      box.append(el("strong","工程 "+info.id.slice(0,12)+"　·　仅预检摘要"),
        el("p",titles.length?titles.join("　/　"):"未列阻断项，仍需独立复核。"),
        el("p","异常文件 "+Object.keys(info.files).length+" 项　·　许可影响 "+info.terms.affected.length+" 项　·　待重制 "+stale.length+" 项"));
      box.hidden=false;
      message("已在浏览器内读取文件，未上传，未核实源文件或签名。");
    } catch {message("无法读取，请选择交付预检或联检 checks.json，文件上限 8 MiB。");}
  };
  async function start(){
    const snapshot=window.ftEngineering;
    const stage=snapshot ? snapshot.items[0]?.id===951 : new URLSearchParams(location.search).get("stage")==="1";
    const first=stage?951:751;
    const data=snapshot ? snapshot.items : await (await fetch(stage?"/api/cg/stage":"/api/cg/next")).json();
    if(!snapshot) {
      const link=byId("series");
      link.href=stage?"./engineering.html":"./engineering.html?stage=1";
      link.textContent=stage?"上一组 · 751–950":"下一组 · 951–1150";
      link.hidden=false;
    }
    if(stage){
      document.querySelector(".heading small").textContent="FRAMETRACE　 /　 951 — 1150";
      document.querySelector(".heading h1").textContent="装配、仿真与成片复验";
    }
    if (data.length!==200 || data.some((r,i)=>r.id!==i+first)) throw Error();
    rows=data;
    const passed=rows.filter(r=>r.recorded).length;
    message(passed?"已匹配 "+passed+" 项本机回归。结果仅对应导出时的工作树。":"选择模块查看实现、复跑命令与待验项。可读取交付预检 JSON。");
    for (const name of ["", ...new Set(rows.map(r=>r.area))]) {
      const scope=rows.filter(r=>!name||r.area===name);
      const node=el("button",name||"全部模块");
      node.dataset.area=name;
      node.append(el("small",scope[0].id+" – "+scope.at(-1).id+"　"+scope.length+" 项"));
      node.onclick=()=>{area=name;show();byId("list").scrollTop=0;};
      byId("groups").append(node);
    }
    show();
  }
  start().catch(()=>message("开发目录未完整加载。请通过镜证本机服务或完整离线页打开。"));
})();

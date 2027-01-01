"use strict";
(() => {
  const el = id => document.getElementById(id);
  const video = el("video"), roles = el("role"), scrub = el("scrub");
  const names = ["厂房全景", "传动电机", "筒内研磨", "冲击破碎", "矿浆流动", "装配回望"];
  let rows = [], file = null, selected = 1, url, ready = false, cursor;
  let actor = roles.value, drafts = {}, generation = 0;
  const node = (tag, text) => {
    const obj = document.createElement(tag);
    if (text !== undefined) obj.textContent = text;
    return obj;
  };
  function status(s, error = false) {
    el("status").textContent = s;
    el("status").dataset.error = error;
  }
  for (const button of document.querySelectorAll("nav button")) {
    button.onclick = () => {
      video.pause();
      for (const b of document.querySelectorAll("nav button")) {
        b.setAttribute("aria-pressed", b === button);
        el(b.dataset.tab).hidden = b !== button;
      }
    };
  }
  function display() {
    const term = el("q").value.trim().toLowerCase(), area = el("area").value;
    const items = rows.filter(r => (!area || area === r.area) &&
      Object.values(r).join(" ").toLowerCase().includes(term));
    el("count").textContent = items.length + " / " + rows.length + " 项 · 研发记录";
    el("items").replaceChildren(...items.map(r => {
      const d = node("details"), header = node("summary");
      header.append(node("code", r.id + "   " + r.version), r.title);
      d.append(header, node("p", "核验　" + r.test), node("p", "待补　" + r.gap));
      return d;
    }));
  }
  function catalog(items) {
    rows = items;
    for (const name of new Set(items.map(r => r.area))) el("area").add(new Option(name, name));
    display();
  }
  el("q").oninput = el("area").onchange = display;
  function position(k) {
    if (!file) return;
    const n = file.proof.sealed;
    selected = Math.min(n, Math.max(1, k));
    const t = selected - 1, f = file.proof.frames[t];
    scrub.value = selected;
    el("tc").value = [0,Math.floor(t/1440),Math.floor(t/24)%60,t%24]
      .map(x => String(x).padStart(2,"0")).join(":");
    el("pos").textContent = "F" + String(selected).padStart(4,"0");
    const native=file.packet.native?.find(x=>x.frame===selected);
    el("native").hidden=!native;
    el("heat").toggleAttribute("hidden",!native || el("overlay").getAttribute("aria-pressed")!=="true");
    if (native) {
      el("deep").textContent="4K 亮度检查 · "+native.tiles.length+" / 144 格提示　"+native.pct_at_least_128+"% 像素变化 ≥128 级（10 位）";
      el("heat").replaceChildren(...native.tiles.map(r=>svg("rect",{x:r.x,y:r.y,
        width:native.tile_wh[0],height:native.tile_wh[1],fill:r.mean_change<0?"#fa805b":"#59cfed",
        "fill-opacity":.22,stroke:"white","stroke-opacity":.55,"stroke-width":3})));
    }
    el("motion").textContent = "亮度 " + f.luma + "　帧差 " + (f.motion ?? "切点");
    el("alerts").textContent = f.flags.join(" · ") || "全段提示 " + file.packet.issues.length + " 帧";
    for (const [i,b] of Array.from(el("cuts").children).entries())
      b.setAttribute("aria-current", i === Math.floor(t / 240));
    for (const field of ["x1","x2"]) cursor.setAttribute(field, (t + 0.5) * 1000 / n);
    el("prev").disabled = !ready || selected === 1;
    el("next").disabled = !ready || selected === n;
  }
  function jump(k) {
    if (!ready) return;
    video.pause();
    position(k);
    video.currentTime = (selected - .65) / 24;
  }
  el("overlay").onclick=()=>{
    const b=el("overlay");
    const on=b.getAttribute("aria-pressed")==="false";
    b.setAttribute("aria-pressed",on);
    b.textContent=on?"隐藏区域 · 红暗蓝亮":"显示变化区域";
    position(selected);
  };
  el("alertJump").onclick=()=>{
    const issues=file.packet.issues;
    jump(issues.find(x=>x>selected) || issues[0]);
  };
  function toggle(state) {
    ready = state;
    for (const id of ["prev","next","scrub","save","mark","alertJump"]) el(id).disabled = !ready;
    el("placeholder").hidden = ready;
    if (file) {
      for (const [i,b] of Array.from(el("cuts").children).entries())
        b.disabled = !ready || !file.proof.shots[i].count;
      position(selected);
    }
  }
  video.onloadedmetadata = () => {
    const n = file.proof.sealed;
    if (Math.abs(video.duration*24 - n) > .25 || video.videoWidth!==1920 || video.videoHeight!==1080) {
      toggle(false);
      return status("净片长度或尺寸不符，请选择配套文件。",true);
    }
    toggle(true);
    status("已复验 " + n + " / 1440 帧　·　1080p 静音代理　·　左右键逐帧　·　" +
      file.packet.pending.length + " 项待补证据");
  };
  video.onerror = () => {toggle(false); status("净片不可用，请重新选择配套文件。", true);};
  video.ontimeupdate = video.onseeked = () => {
    if (ready && !video.seeking) position(1+Math.floor(video.currentTime*24 + .00001));
  };
  el("prev").onclick = () => jump(selected-1);
  el("next").onclick = () => jump(selected+1);
  scrub.oninput = () => jump(Number(scrub.value));
  document.addEventListener("keydown", e => {
    if (el("review").hidden || !ready || e.metaKey || e.altKey || e.ctrlKey ||
      e.target.closest("input,textarea,select,video,[contenteditable]")) return;
    if (["ArrowLeft","ArrowRight"].includes(e.key)) {
      e.preventDefault();
      jump(selected+(e.key==="ArrowLeft"? -1:1)*(e.shiftKey?24:1));
    }
  });
  const svg = (tag, props) => {
    const s = document.createElementNS("http://www.w3.org/2000/svg",tag);
    for (const [k,v] of Object.entries(props)) s.setAttribute(k,v);
    return s;
  };
  function plot({frames,shots,sealed}) {
    el("cuts").replaceChildren(...shots.map((s,i) => {
      const b = node("button",names[i]);
      b.append(node("span",s.count ? s.count+" / 240":"待渲染"));
      b.onclick = () => jump(s.first);
      return b;
    }));
    const chart = svg("svg",{viewBox:"0 0 1000 100",preserveAspectRatio:"none"});
    for (const [key,color,max] of [["luma","#8adbc9",255],["motion","#f6ca8d",32]]) {
      for (const s of shots.filter(s=>s.count)) {
        const pts = frames.slice(s.first-1,s.first+s.count-1)
          .filter(r => r[key] != null)
          .map(r => (r.frame-.5)*1000/sealed+","+ (94-88*Math.min(1,r[key]/max)));
        chart.append(svg("polyline",{points:pts.join(" "),fill:"none",stroke:color,
          "stroke-width":1.6,"vector-effect":"non-scaling-stroke"}));
      }
    }
    cursor=svg("line",{y1:0,y2:100,stroke:"white","stroke-width":2});
    chart.append(cursor);
    for (const frame of file.packet.issues) {
      const x=(frame-.5)*1000/sealed;
      chart.append(svg("line",{x1:x,x2:x,y1:0,y2:100,stroke:"#ff917a","stroke-width":5}));
    }
    el("strip").replaceChildren(chart);
    el("alertJump").hidden=!file.packet.issues.length;
    el("strip").onclick = e => {
      const box = e.currentTarget.getBoundingClientRect();
      jump(Math.floor((e.clientX-box.left)*sealed/box.width)+1);
    };
  }
  const draft = () => drafts[actor] ??= {frames:[],name:"",notes:"",memo:"",decide:"hold"};
  const fields = ["name","notes","memo","decide"];
  function marks() {
    el("marks").replaceChildren(...draft().frames.map((r,i) => {
      const row = node("div"), b = node("button","F"+r.frame+" · "+r.note), del = node("button","移除");
      b.onclick = () => jump(r.frame);
      del.onclick = () => {draft().frames.splice(i,1);marks();};
      row.append(b,del);return row;
    }));
  }
  function switchRole() {
    actor = roles.value;
    for (const k of fields) el(k).value = draft()[k];
    marks();
  }
  roles.onchange = switchRole;
  for (const k of fields) el(k).oninput = () => {draft()[k] = el(k).value;};
  el("mark").onclick = () => {
    const note = el("memo").value.trim();
    if (!note || draft().frames.length>=1440) return status("请填写意见，每人最多 1440 条。",true);
    if (video.seeking) return status("画面定位中，请在画面稳定后标记。",true);
    if (!video.paused) {
      video.pause();position(1+Math.floor(video.currentTime*24 + .00001));
    }
    draft().frames.push({frame:selected,note});
    el("memo").value = draft().memo = "";
    marks();
    status("已记录 F"+selected+" · 关闭页面前请导出意见。");
  };
  el("save").onclick = () => {
    const reviewer = el("name").value.trim(), notes = el("notes").value.trim();
    if (!/^[a-zA-Z0-9_.-]{1,64}$/.test(reviewer) || !notes || el("memo").value.trim())
      return status("请填写英文或数字编号、审片结论，并先添加未保存的当前帧意见。",true);
    const data = {packet:file.packet.id,role:actor,reviewer,decision:el("decide").value,
      notes,frames:draft().frames};
    const a = node("a");
    const raw = new Blob([JSON.stringify(data,null,2)],{type:"application/json"});
    if (raw.size>2097152) return status("单份意见不能超过 2 MiB。",true);
    a.href=URL.createObjectURL(raw);
    a.download=actor+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
    status("已导出意见草稿，须由对应人员独立签名。");
  };
  async function hash(bytes) {
    const sum = await crypto.subtle.digest("SHA-256",bytes);
    return Array.from(new Uint8Array(sum),x=>x.toString(16).padStart(2,"0")).join("");
  }
  async function load(payload) {
    const {scope,report,id}=payload, enc=new TextEncoder();
    const p0 = JSON.parse(scope);
    if (await hash(enc.encode(scope))!==id || await hash(enc.encode(report))!==p0.proof)
      throw Error("复核包摘要不符");
    const data={packet:{...p0,id},proof:JSON.parse(report)};
    const {packet:p,proof:r} = data;
    if (p.schema!=="ft.review.v2" || p.signed_off!==false || p.total!==1440 || p.fps!==24 ||
       !/^[0-9a-f]{64}$/.test(p.id) || r.job!==p.job || r.proxy.sha256!==p.movie ||
       !Number.isInteger(r.sealed) || r.sealed<1 || r.sealed>1440 || r.sealed!==p.frame_count ||
       r.frames.length!==r.sealed || r.frames.some((x,i)=>x.frame!==i+1 || !Array.isArray(x.flags)) ||
       r.shots.length!==6 || r.shots.some((x,i)=>x.first!==i*240+1 || x.count!==Math.min(240,Math.max(0,r.sealed-i*240))))
      throw Error("复核包不完整");
    const modules = [r,...Object.values(p.modules)].map(s => {
      const a=node("article"),dl=node("dl");
      for (const [k,v] of Object.entries(s.metrics)) dl.append(node("dt",k),node("dd",v));
      a.append(node("h3",s.title),dl,...s.pending.map(x=>node("p","· "+x)));
      return a;
    });
    if (file && !confirm("切换复核包将清除页面上尚未导出的意见，继续吗？")) return;
    generation++;
    video.pause();video.removeAttribute("src");video.load();
    if (url) URL.revokeObjectURL(url);
    file = data;selected=1;drafts={};switchRole();
    for (const id of ["links","evidenceLinks"]) el(id).replaceChildren();
    el("modules").replaceChildren(...modules);
    el("decide").lastElementChild.disabled = p.pending.length>0 || p.frame_count<1440;
    el("coverage").textContent = "已复验 "+r.sealed+" 帧";
    scrub.max=r.sealed;plot(r);toggle(false);
    status("复核包已载入，请选择匹配的 cycles.mp4。");
  }
  for (const [button,id] of [["load","packet"],["open","movie"]]) {
    el(button).onclick = () => {el(id).value=""; el(id).click();};
  }
  el("packet").onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {if(f.size>4000000) throw Error();await load(JSON.parse(await f.text()));}
    catch {status("无法读取，请核对 packet.json。",true);}
  };
  el("movie").onchange = e => openMovie(e.target.files[0]);
  async function openMovie(m) {
    if (!m) return;
    if(!file || m.size>320000000) return status("请先读取复核包，净片上限 320 MB。",true);
    const token=++generation;
    try {
      const fingerprint=await hash(await m.arrayBuffer());
      if (token!==generation) return;
      if (fingerprint!==file.packet.movie) throw Error();
      toggle(false);if (url) URL.revokeObjectURL(url);
      url=URL.createObjectURL(m);video.src=url;
    } catch {status("净片摘要不符或浏览器无法校验，未替换画面。",true);}
  }
  toggle(false);
  if (window.ftRoom) {
    const room=window.ftRoom;
    catalog(room.rows);
    load(room.payload).then(async () => {
      for (const [label,path] of room.links) {
        const a=node("a",label);a.href=path;a.target="_blank";a.rel="noopener";
        el("links").append(a);el("evidenceLinks").append(a.cloneNode(true));
      }
      if (room.media) {
        const bytes=atob(room.media);
        const arr=new Uint8Array(bytes.length);
        for(let i=0;i<bytes.length;i++) arr[i]=bytes.charCodeAt(i);
        await openMovie(new Blob([arr],{type:"video/mp4"}));
      }
    }).catch(()=>status("复核包读取失败，请校验原件或使用支持本地摘要校验的浏览器。",true));
  } else {
    el("modules").textContent="加载复核包后可查看逐帧检查与各项缺口。";
    fetch("/api/cg/production").then(r=>r.json()).then(catalog)
      .catch(()=>{el("count").textContent="请用镜证运行或打开离线复核台";});
  }
})();

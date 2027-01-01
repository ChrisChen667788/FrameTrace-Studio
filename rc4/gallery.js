"use strict";
const films=[["coupling","湿磨慢放","Wet mill · slow motion","240 个流体粒子、48 个矿粒和 6 个磨球。将 1/6 秒计算窗口慢放至 6 秒，记录 29 次断键。","A 1/6 s window stretched to 6 s. 240 fluid particles, 48 ore elements, six balls and 29 broken bonds."],["clearance","法兰与检具","STEP · first contact","10 mm 初始间隙，设定横移速度 20 mm/s。首次接触在 0.500 秒，越界后可查看干涉体积。","A 10 mm gap closes at 20 mm/s. First contact at 0.500 s, then measure overlap in an ideal solid model."],["inspection","局部变暗诊断","Frame inspection","仅调暗法兰，保持检具和背景不变。72,543 个跟踪点中 98.6% 超过阈值。此比例描述注入区域。","The flange alone is darkened. 98.6% of 72,543 tracked flange pixels cross the threshold. This measures the affected area."]], groups=[["逐帧看片","Frame review",[["review-gear","传动与齿圈","Drive and ring gear"],["review-flow","筒内流动","Inside the drum"],["review-fracture","矿团连接断开","Bond fracture"],["review-frame","单帧定位","Find a frame"],["review-mill","装配全景","Full assembly"],["review-finish","镜头收尾","End frame"],["review-scrub","操作回放 · 拖动审片","Scrubbing a shot"]]],["表面检测","Surface checks",[["compare","亮度对照","Wipe comparison"],["heat","差异图","Difference map"],["control","未注入故障的对照组","Clean control"]]],["制作工坊","Production tools",[["workshop-director","摄影机与精修","Camera and finishing"],["workshop-drive","传动节圆","Pitch circles"],["workshop-mill","干矿分配","Ore distribution"],["workshop-heat","逆流换热","Counterflow exchanger"],["workshop-pump","泵与管网","Pump and piping"],["workshop-conveyor","输送工况","Belt conveyor"],["workshop-hydraulic","液压缸行程","Hydraulic cylinder stroke"],["workshop-rail","轨道运镜","Dolly motion"]]],["复验与交接","Engineering checks",[["engineering-alert","错机位注入 · 七帧串镜","Injected faults · seven wrong frames"],["stage-tour","操作回放 · 筛选与标记","Filter and mark"],["stage-coupling","流固耦合","Coupling checks"],["stage-precision","实体装配","Solid inspection"],["stage-playback","局部回剪","Media conform"],["stage-finish","切镜复验","Cut review"],["stage-pins","待复核清单","Review queue"],["engineering-assembly","装配核查","Assembly audit"],["engineering-delivery","差量交接","Incremental handoff"],["mobile-stage","420 px 窄屏模拟","420 px browser viewport"]]]];
const notes=[
["逐帧审阅上一版的公开教学片，演示 720 帧原片的定位与批注。","Frame stepping and annotation on the previous public 720-frame sample."],
["程序化法兰的静态故障注入与正常对照。变暗占比不代表模型准确率。","A static control and an injected fault. The pixel fraction is not classification accuracy."],
["七项工坊任务的实机运行记录，采用教学输入。","Seven workshop tasks run locally with illustrative inputs."],
["含七帧错机位注入及 420 px 浏览器模拟。目录中的版本号指开发目标。","Includes seven intentionally wrong frames and a 420 px simulated viewport. Version IDs here are engineering targets."]];
const $=id=>document.getElementById(id), video=document.querySelector('video'), modal=document.querySelector('dialog');
let lang=location.search.includes("lang=en")?1:0, film=0, group=0, current=0;
const copy=[...document.querySelectorAll("[data-en]")].map(el=>[el,el.textContent,el.dataset.en]);
function buttons(dest,items,i,select){
 $(dest).replaceChildren(...items.map((item,n)=>{
   const button=document.createElement("button");button.textContent=item[lang+(dest==="films"?1:0)];button.setAttribute("aria-pressed",String(n===i));
   button.onclick=()=>{select(n);$(dest).children[n].focus({preventScroll:true})};return button;
 }))
}
function pick(i,play=false){
 film=i;const f=films[i],base="media/"+f[0];
 if(play){video.pause();video.poster=base+".jpg";video.src=base+".mp4";video.play().catch(()=>{})}
 $("title").textContent=f[1+lang];$("caption").textContent=f[3+lang];
 for(const [k,s] of [["gif","gif"],["download","mp4"],["photo","jpg"]])$(k).href=base+"."+s;
 buttons("films",films,film,n=>pick(n,true));
}
function asset(id){return "media/"+id+(['review-scrub','stage-tour'].includes(id)?".gif":".png")}
function enlarge(n){
 const list=groups[group][2];current=(n+list.length)%list.length;
 const r=list[current];$("full").src=$("save").href=asset(r[0]);$("label").textContent=(current+1)+" / "+list.length+"　 "+r[1+lang];$("full").alt=r[1+lang];if(!modal.open)modal.showModal()
}
function show(i){
 group=i;buttons('filters',groups,group,show);$("desc").textContent=notes[i][lang];
 $("grid").replaceChildren(...groups[group][2].map((r,n)=>{
   const b=document.createElement("button"),img=new Image(),span=document.createElement("span"),typ=document.createElement("small");
   b.className="shot";img.loading="lazy";img.src=asset(r[0]);img.alt="";span.textContent=r[1+lang];typ.textContent=asset(r[0]).slice(-3).toUpperCase()+" ↗";span.append(typ);b.append(img,span);b.onclick=()=>enlarge(n);return b
 }))
}
function render(){
 document.documentElement.lang=lang?"en":"zh-CN";
 for(const [el,cn,en] of copy)el.textContent=lang?en:cn;
 $("lang").textContent=lang?"简体中文":"English";
 for(const [id,zh,en] of [["prev","上一张","Previous"],["next","下一张","Next"],["save","下载","Download"],["close","关闭","Close"]])$(id).setAttribute('aria-label',lang?en:zh);
 pick(film);show(group)
}
$("prev").onclick=()=>enlarge(current-1);$("next").onclick=()=>enlarge(current+1);$("close").onclick=()=>modal.close();
modal.onkeydown=e=>{if(e.key==="ArrowLeft")enlarge(current-1);if(e.key==="ArrowRight")enlarge(current+1)};
$("lang").onclick=()=>{lang=1-lang;render()};
render();

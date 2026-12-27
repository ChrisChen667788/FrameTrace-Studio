"""Offline linked, calibrated plan, front and right inspection."""

import base64
from io import BytesIO

from PIL import Image

from ..production import need, real
from .review import page


def mapping(raw, box, registration):
    if raw is None:
        need(registration == [], "未提供扫描图，配准框须为空")
        return None
    need(0 < len(raw) <= 6 * 1024 * 1024, "俯视扫描图限 6 MiB")
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            w, h = image.size
            need(
                w * h <= 8_000_000 and image.n_frames == 1,
                "俯视扫描图限 800 万像素静态 PNG",
            )
            image.verify()
    except OSError as exc:
        raise ValueError("PNG 校验失败") from exc
    need(
        type(registration) == list and len(registration) == 4,
        "需标明扫描图中的左、上、右、下像素位置",
    )
    x, y, r, b = [real(v, 0) for v in registration]
    need(
        x < r <= w and y < b <= h and min(r - x, b - y) >= 40, "配准框越界或不足 40 px"
    )
    need(
        abs((r - x) * (box[3] - box[1]) / (b - y) / (box[2] - box[0]) - 1) <= 0.005,
        "扫描图长宽比例相差超过 0.5%，请先校正",
    )
    return {"w": w, "h": h, "x": x, "y": y, "r": r, "b": b}


def render(ctx, data, raw):
    view = dict(data)
    if raw:
        view["png"] = base64.b64encode(raw).decode("ascii")
    page(
        ctx,
        "three-views.html",
        "曲边零件 · 三视图复核",
        view,
        r"""
<style>
section{min-width:0} #notes li{margin:5px 0} #memo{width:100%}
#s{background:#121923;cursor:crosshair;border-radius:6px}p{margin:12px 0}
#tree{overflow:auto;max-height:280px}#refs{color:#aabacb;overflow-wrap:anywhere}
#pick{border-top:1px solid #324256;padding-top:12px;font-variant-numeric:tabular-nums}
#save{margin-left:5px}#mark{border:1px solid #55d6cc}#scan{display:flex;align-items:center;gap:10px}
</style>
<main><section><svg id="s" viewBox="0 0 1000 730" aria-label="可框选俯视图和正侧孔底线"></svg>
<label id="scan">原扫描叠层 <input id="opacity" type="range" min="0" max="100" value="55"> <small>仅供目视，不作量具</small></label>
<p>在图中框选孔或槽，对照原件行号。可从右侧列表逐项选择。带标记的孔底线按投影范围绘制，非完整剖视图。</p>
<small id="hash"></small>
<label>读入复录差异 <input type="file" id="review" accept=".json" style="max-width:100%"></label>
<div id="delta" role="status" style="overflow-wrap:anywhere"></div></section><aside>
<b id="part"></b><p id="tree"></p><div id="pick"></div><p id="refs"></p>
<input id="memo" placeholder="记录差异或核对说明" maxlength="250" aria-label="批注">
<label><input type="checkbox" id="block"> 有未解决问题，阻断签认</label>
<button id="mark">加入批注</button><button id="save">导出 JSON</button>
<ol id="notes"></ol></aside></main>""",
        r"""
const {profile,header,features}=data.model, [left,bottom,right,topY]=profile.box;
const s=$('s'), w=right-left,h=topY-bottom,scale=Math.min(605/w,385/h,152/header.thickness);
const sx=x=>50+(x-left)*scale, sy=y=>454-(y-bottom)*scale;
const sz=z=>692-z*scale, ss=Math.min(210/h,152/header.thickness),side=y=>730+(y-bottom)*ss, notes=[];
const plan=p=>[sx(p[0]),sy(p[1])], start=performance.now();
let a=null,b=null,selected=[features[0].id], boxes=[];
$('part').textContent=header.part+'　REV '+header.revision+'　t '+header.thickness+' mm';
$('hash').textContent='候选 '+data.id.slice(0,16)+'　/　原件 '+data.source_sha256.slice(0,16);
$('opacity').oninput=draw;
if(!data.scan) $('scan').style.display='none';
function node(n,opts,txt=''){
 let el=document.createElementNS(s.namespaceURI,n);
 for(const [k,v] of Object.entries(opts))el.setAttribute(k,v);
 el.textContent=txt;s.append(el);return el;
}
function contour(obj,stroke,fill){
 let d='M '+plan(obj.edges[0].a).join(' ');
 for(const e of obj.edges)d+=(e.sweep?' A '+[scale*e.r,scale*e.r,0,+!!(Math.abs(e.sweep)>Math.PI),+(e.sweep<0)].join(' ')+' ':' L ')+plan(e.b).join(' ');
 node('path',{d:d+' Z',stroke,fill,'stroke-width':2});
}
function draw(){
 s.replaceChildren();boxes=[];
 for(const [name,x,y] of [['01　俯视 · XY',40,32],['02　正视 · XZ',40,508],['03　侧视 · YZ　独立比例',725,508]]){
   node('text',{x,y,fill:'#94acbf','font-size':16},name);
 }
 const selectedItem=features.find(f=>f.id===selected[0]);
 const info=selected.length===1?
   [selected[0]+'　'+(selectedItem.d?'圆孔':'异形槽'),['标称深度',selectedItem.through?'贯穿':selectedItem.depth+' mm'],['底面高度',+selectedItem.z.toFixed(6)+' mm'],['标注行',data.lines[selected[0]].label],['正视行',data.lines[selected[0]].FRONT],['侧视行',data.lines[selected[0]].RIGHT]]:
   ['选择 '+selected.length+' 项',['孔槽数量',features.length],['板厚',header.thickness+' mm'],['总宽',+w.toFixed(5)+' mm'],['总高',+h.toFixed(5)+' mm'],['检验特性',Object.keys(data.dimensions).length]];
 node('rect',{x:705,y:82,width:255,height:300,rx:8,stroke:'#28394b',fill:'#182331'});
 node('text',{x:725,y:121,fill:'#6effce','font-size':21},info[0]);
 info.slice(1).forEach(([k,v],j)=>{
  const y=170+j*42;
  node('text',{x:725,y,fill:'#94acbf','font-size':16},k);
  node('text',{x:940,y,fill:'#e6ebf4','font-size':16,'text-anchor':'end'},v);
 });
 if(data.scan){
  const t=data.scan,m=w*scale/(t.r-t.x),n=h*scale/(t.b-t.y);
  const clip=node('clipPath',{id:'plan-window'}),rect=node('rect',{x:50,y:sy(topY),width:w*scale,height:h*scale});clip.append(rect);
  node('image',{'clip-path':'url(#plan-window)',x:50-t.x*m,y:sy(topY)-t.y*n,width:t.w*m,height:t.h*n,preserveAspectRatio:'none',opacity:$('opacity').value/100,href:'data:image/png;base64,'+data.png});
 }
 contour(profile,'#a1b2c4',data.scan?'#2b405433':'#253444');
 for(const [x,width,sc] of [[50,w*scale,scale],[730,h*ss,ss]]) node('rect',{x,y:692-header.thickness*sc,width,height:header.thickness*sc,stroke:'#96aabc',fill:'#253444'});
 for(const f of [...features].sort((a,b)=>b.area-a.area)){
   const [x,y,r,t]=f.box,on=selected.includes(f.id),color=on?'#6effce':'#8496ad',fill=on?'#0b967288':'#0d142077';
   if(on&&selected.length===1)for(const col of [sx(x),sx(r)]){
    node('line',{x1:col,x2:col,y1:sy(y),y2:sz(f.z),stroke:'#6effce77','stroke-dasharray':'4 6'});
   }
   if(f.d)node('circle',{cx:sx(f.x),cy:sy(f.y),r:f.d*scale/2,stroke:color,fill,'stroke-width':on?3:2});
   else contour(f,color,fill);
   boxes.push([f.id,sx(x),sy(t),sx(r),sy(y)]);
   for(const [x1,x2,z] of [[sx(x),sx(r),sz(f.z)],[side(y),side(t),692-f.z*ss]]){
    node('line',{x1,x2,y1:z,y2:z,stroke:color,'stroke-width':on?5:2});
    boxes.push([f.id,x1,z-4,x2,z+4]);
   }
   if(on)node('text',{x:sx(r)+6,y:sy(t)-2,fill:color,'font-size':15},f.id);
 }
 if(a&&b)node('rect',{x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),width:Math.abs(a.x-b.x),height:Math.abs(a.y-b.y),stroke:'#6effce',fill:'#6effce24'});
}
function render(){
 draw();
 for(const f of features)$(f.id).setAttribute('aria-pressed',String(selected.includes(f.id)));
 $('pick').textContent=Object.entries(data.dimensions).filter(([k])=>selected.includes(k.split('.')[0])).map(([k,v])=>k+'　'+v.lower_mm+' … '+v.upper_mm+' mm').join('\n')||'整图';
 $('pick').style.whiteSpace='pre-line';
 $('refs').textContent=selected.map(k=>k+' 原件行　'+Object.values(data.lines[k]).flat().join(' · ')).join(' ／ ');
 for(const f of features)$(f.id).className=selected.includes(f.id)?'active':'';
}
for(const f of features){
 const el=document.createElement('button');el.id=f.id;
 el.textContent=f.id+'　'+(f.d?'Ø'+f.d+' '+f.fit:'槽 '+f.w.toFixed(2)+' × '+f.h.toFixed(2))+'　'+(f.through?'通孔':'深 '+f.depth);
 el.onclick=()=>{selected=[f.id];render()};$('tree').append(el);
}
$('review').onchange=async()=>{
 const f=$('review').files[0];if(!f)return;
 try{
  if(f.size>2e6)throw Error();
  const r=JSON.parse(await f.text());
  if(r.candidate!==data.id||!Array.isArray(r.differences)||!r.differences.every(k=>typeof k==='string'))throw Error();
  selected=features.filter(feat=>r.differences.some(path=>path.startsWith('/dimensions/'+feat.id+'.')||path.startsWith('/cuts/'+feat.id+'/'))).map(f=>f.id);
  $('delta').textContent=r.differences.length?('差异 '+r.differences.length+' 项　'+r.differences.slice(0,24).join(' ／ ')):'未发现已记录差异，仍需人工复核。';
  render();
 }catch(e){$('delta').textContent='请导入本候选件 x213 的 registered-review.json';}
};
const pt=e=>new DOMPoint(e.clientX,e.clientY).matrixTransform(s.getScreenCTM().inverse());
s.onpointerdown=e=>{s.setPointerCapture(e.pointerId);a=b=pt(e)};
s.onpointermove=e=>{if(a){b=pt(e);draw()}};
s.onpointercancel=()=>{a=b=null;draw()};
s.onpointerup=e=>{
 if(!a)return;b=pt(e);
 selected=[...new Set(boxes.filter(([k,x,y,r,t])=>Math.max(a.x,b.x)>=x&&Math.min(a.x,b.x)<=r&&Math.max(a.y,b.y)>=y&&Math.min(a.y,b.y)<=t).map(v=>v[0]))];
 a=b=null;render();
};
$('mark').onclick=()=>{
 const memo=$('memo').value.trim(); if(!memo)return;
 let block=$('block').checked,entry={features:[...selected],memo,block};notes.push(entry);
 const li=document.createElement('li');li.textContent=(block?'阻断 · ':'')+(selected.join(',')||'整图')+'　'+memo;
 const undo=document.createElement('button');undo.textContent='移除';undo.onclick=()=>{notes.splice(notes.indexOf(entry),1);li.remove()};
 li.append(undo);$('notes').append(li);$('memo').value='';
};
$('save').onclick=()=>{
 const el=document.createElement('a');
 el.href=URL.createObjectURL(new Blob([JSON.stringify({candidate:data.id,elapsed_s:(performance.now()-start)/1000,notes},null,2)],{type:'application/json'}));
 el.download='registered-notes.json';el.click();setTimeout(()=>URL.revokeObjectURL(el.href),1000);
};
render()
""",
    )

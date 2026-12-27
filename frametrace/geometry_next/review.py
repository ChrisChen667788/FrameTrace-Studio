"""Standalone internal review pages. User data is text, never script."""

import json


def page(ctx, name, title, data, body, script):
    payload = (
        json.dumps(data, ensure_ascii=False, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    (ctx.out / name).write_text(
        """<!doctype html><html lang="zh"><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>FrameTrace · """
        + title
        + """</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#10141b;color:#e6ebf4;font:14px/1.55 system-ui}
header{padding:18px 25px;border-bottom:1px solid #293440;font-weight:600}
main{display:grid;grid-template-columns:minmax(0,1fr) 334px;gap:16px;margin:20px}
aside{background:#17212d;padding:20px;border-radius:8px}
label{display:block;margin:12px 0} button,input,select{background:#222f40;color:inherit;border:1px solid #354757;border-radius:5px;padding:8px}
button{cursor:pointer}button:hover,button.active{background:#284e60;border-color:#55d6cc;color:#8cf8ee}
strong,b{color:#59d5cd}small{color:#aabacb}canvas,svg{width:100%;touch-action:none;display:block;border:1px solid #243143}
ol{padding-left:18px;word-break:break-word}#tree button{width:100%;margin:2px 0;text-align:left}
@media(max-width:830px){main{grid-template-columns:1fr}}
</style><header>FRAME<b>TRACE</b>　 /　"""
        + title
        + """</header>"""
        + body
        + "<script>const data="
        + payload
        + ", $=id=>document.getElementById(id);"
        + script
        + "</script></html>",
        encoding="utf8",
    )


def drawing(ctx, data):
    page(
        ctx,
        "review.html",
        "尺寸复核 · 图框与批注",
        data,
        """<main><section><svg id="drawing" viewBox="0 0 920 660"></svg>
<small>单击圆孔或在图中拖框，多选后可添加批注。坐标及尺寸单位为 mm。此页仅显示解析后的轮廓，原始引线及标题请核对 source.dxf。</small></section>
<aside><b id="part"></b><p id="tree"></p><p id="pick"></p>
<input id="memo" placeholder="填写复核理由" maxlength="180"> <button id="mark">批注</button><ol id="notes"></ol>
<button id="save">导出批注 JSON</button></aside></main>""",
        r"""
const {outline,features,header}=data.model,s=$('drawing'),xs=outline.map(p=>p[0]),ys=outline.map(p=>p[1]),left=Math.min(...xs),topY=Math.max(...ys),scale=Math.min(810/(Math.max(...xs)-left),540/(topY-Math.min(...ys))),xy=([x,y])=>[55+(x-left)*scale,60+(topY-y)*scale];
$('part').textContent=header.part+'　REV '+header.revision+'　t '+header.thickness+' mm';
const start=performance.now(),notes=[]; let a,b,selected=[];
function node(n,attrs,txt=''){let el=document.createElementNS(s.namespaceURI,n);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);el.textContent=txt;s.append(el);return el}
function render(){
 s.replaceChildren();$('tree').replaceChildren();node('polygon',{points:outline.map(xy).join(' '),fill:'#263546',stroke:'#8298ae','stroke-width':2});
 for(const f of features){const [x,y]=xy([f.x,f.y]),r=f.d*scale/2,on=selected.includes(f.id);
 node('circle',{cx:x,cy:y,r,fill:on?'#1e7b7a':'#10141b',stroke:on?'#69ebe1':'#a8bfd4','stroke-width':2});
 node('text',{x,y:y-r-8,fill:'white','text-anchor':'middle'},f.id);
 let e=document.createElement('button');e.className=on?'active':'';e.textContent=f.id+'　Ø'+f.d+' '+f.fit+' ±'+f.d_tol+'　'+(f.z?'深 '+f.depth:'通孔');e.onclick=()=>{selected=[f.id];render()};$('tree').append(e)}
 $('pick').textContent=selected.map(id=>id+' 原件行 '+data.lines[id].join(' / ')).join('，')||'整图';
 if(a&&b)node('rect',{x:Math.min(a[0],b[0]),y:Math.min(a[1],b[1]),width:Math.abs(a[0]-b[0]),height:Math.abs(a[1]-b[1]),fill:'#62d8c326',stroke:'#69ebe1'});
}
function point(e){let p=new DOMPoint(e.clientX,e.clientY).matrixTransform(s.getScreenCTM().inverse());return [p.x,p.y]}
s.onpointerdown=e=>{s.setPointerCapture(e.pointerId);a=point(e);b=a};
s.onpointermove=e=>{if(!a)return;b=point(e);render()};
s.onpointerup=e=>{if(!a)return;b=point(e);selected=features.filter(f=>{const [x,y]=xy([f.x,f.y]);return Math.hypot(...[x,y].map((v,i)=>Math.max(0,Math.min(a[i],b[i])-v,v-Math.max(a[i],b[i]))))<=f.d*scale/2}).map(f=>f.id);a=b=null;render()};
$('mark').onclick=()=>{let memo=$('memo').value.trim();if(!memo)return;notes.push({features:selected,memo});let li=document.createElement('li');li.textContent=(selected.join(', ')||'整图')+' · '+memo;$('notes').append(li);$('memo').value=''};
$('save').onclick=()=>{let e=document.createElement('a');e.href=URL.createObjectURL(new Blob([JSON.stringify({candidate:data.id,elapsed_s:(performance.now()-start)/1000,notes},null,2)],{type:'application/json'}));e.download='notes.json';e.click()};render()
""",
    )


def assembly(ctx, data):
    page(
        ctx,
        "assembly.html",
        "装配审查 · 拖动旋转 / 单击选件",
        data,
        """<main><section><canvas id="c" width="1280" height="880"></canvas>
<small>展示用三角网格 · 保持平行投影 · 拖动旋转，滚轮缩放。碰撞以原始 STEP 计算结果为准。</small></section>
<aside><b>结构与版本</b><div id="tree"></div><label><input type="checkbox" id="solo"> 仅显示选中件</label>
<label>姿态帧　<input type="range" min="0" value="0" id="frame"></label>
<label>爆炸量　<input type="range" min="0" max="170" value="0" id="explode"></label>
<button id="reset">复位</button> <button id="front">正视</button> <button id="plan">俯视</button>
<p id="info"></p></aside></main>""",
        r"""
const canvas=$('c'),ctx=canvas.getContext('2d'),{meshes,items,frames,bind}=data;
let focus=data.focus,az=-.42,el=1.05,zoom=1,faces=[],p;
const cross=(a,b)=>a.map((v,i)=>a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3]);
function world(v,q,xyz){const a=cross(q.slice(0,3),v),b=cross(q.slice(0,3),a);return v.map((u,i)=>u+xyz[i]+2*(q[3]*a[i]+b[i]))}
$('frame').max=frames.length-1;
function draw(){
 const f=frames[+$('frame').value],expand=1+$('explode').value/100;
 $('tree').replaceChildren();faces=[];
 let low=[Infinity,Infinity,Infinity],high=low.map(v=>-v);
 for(const it of items){
 let id=it.id,b=document.createElement('button');b.className=id===focus?'active':'';b.textContent=(it.parent?'└ ':'')+id+'　'+it.part+' / '+it.rev;b.onclick=()=>{focus=id;draw()};$('tree').append(b);
 const pose=f[id];if(focus===id)$('info').textContent='帧 '+(1+Number($('frame').value))+'　'+id+' · XYZ / mm  '+pose.xyz.map(v=>v.toFixed(2)).join('  ');
 if($('solo').checked&&id!==focus)continue;
 const mesh=meshes[bind[id]],vs=mesh.vertices.map(v=>{const [x,y,z]=world(v,pose.q,pose.xyz.map(w=>w*expand)),u=x*Math.sin(az)+y*Math.cos(az),r=[x*Math.cos(az)-y*Math.sin(az),u*Math.cos(el)+z*Math.sin(el),-u*Math.sin(el)+z*Math.cos(el)];for(let j=0;j<3;j++){low[j]=Math.min(low[j],r[j]);high[j]=Math.max(high[j],r[j])}return r});
 for(let t of mesh.faces){const [a,b,c]=t.map(i=>vs[i]);const n=cross(b.map((v,i)=>v-a[i]),c.map((v,i)=>v-a[i]));if(n[2]<0)continue;
 const l=Math.max(0,(n[2]+n[1]*.6-n[0]*.4)/Math.hypot(...n)/1.24);faces.push({id,verts:[a,b,c],depth:a[2]+b[2]+c[2],col:'hsl('+(focus===id?'171 56% ':'211 19% ')+(25+49*l)+'%)'})}
 }
 const scale=zoom*Math.min(1130/(high[0]-low[0]),740/(high[1]-low[1]));ctx.clearRect(0,0,1280,880);
 faces.sort((a,b)=>a.depth-b.depth);for(const obj of faces){let path=new Path2D();for(const [x,y] of obj.verts)path.lineTo(640+(x-(high[0]+low[0])/2)*scale,440-(y-(high[1]+low[1])/2)*scale);path.closePath();obj.path=path;ctx.fillStyle=ctx.strokeStyle=obj.col;ctx.lineWidth=.6;ctx.fill(path);ctx.stroke(path)}
}
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);p=[e.clientX,e.clientY,az,el]};
canvas.onpointermove=e=>{if(!p)return;az=p[2]+(e.clientX-p[0])*.01;el=p[3]+(e.clientY-p[1])*.01;draw()};
canvas.onpointerup=e=>{if(!p)return;if(Math.hypot(p[0]-e.clientX,p[1]-e.clientY)<4){let r=canvas.getBoundingClientRect();for(let i=faces.length-1;i>=0;i--){let o=faces[i];if(ctx.isPointInPath(o.path,(e.clientX-r.left)*1280/r.width,(e.clientY-r.top)*880/r.height)){focus=o.id;break}}}p=null;draw()};
canvas.onwheel=e=>{e.preventDefault();zoom=Math.min(8,Math.max(.25,zoom*(e.deltaY>0?.9:1.1)));draw()};
for(let k of ['frame','explode','solo'])$(k).oninput=draw;
$('reset').onclick=()=>{zoom=1;az=-.42;el=1.05;focus=data.focus;$('frame').value=$('explode').value=0;$('solo').checked=false;draw()};
$('front').onclick=()=>{az=0;el=Math.PI/2;draw()};$('plan').onclick=()=>{az=el=0;draw()};draw()
""",
    )

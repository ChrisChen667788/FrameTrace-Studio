"""Render an offline-only score sheet. No filenames or private slot permutation."""

from .scene import compact


def render(header, material):
    # Keep the exact JSON bytes that the workstation hashed. Never interpolate
    # user text as markup or JS. Embedded data contains only the public task
    # fields and three de-identified previews in this seat's order.
    import base64

    payload = base64.b64encode(compact(material).encode()).decode("ascii")
    return _PAGE.replace("@@HEADER@@", compact(header)).replace("@@MATERIAL@@", payload)


_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>镜证 · 匿名审片</title>
<style>
:root{color-scheme:dark;--edge:#36444b;--accent:#9decd8;--dim:#bdcbd1}
*{box-sizing:border-box}
body{margin:0;background:#101719;color:#eff8f7;font:15px/1.55 system-ui,sans-serif}
main{padding:22px clamp(16px,4vw,52px);max-width:1520px;margin:auto}
header,footer,.line,label{display:flex;align-items:center;justify-content:space-between;gap:10px}
header,footer{flex-wrap:wrap}
small,p{color:var(--dim)}
h1{font-size:clamp(22px,3vw,31px);line-height:1.25}
b,h2{color:var(--accent)}
h2{margin:0;font-size:19px}
p{margin:.55em 0}
section{border:1px solid var(--edge);border-radius:12px;padding:12px 18px;margin-bottom:16px}
section p{white-space:pre-wrap;overflow-wrap:anywhere}
#grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:20px 0}
article,dialog{background:#1a242a;border:1px solid var(--edge);border-radius:12px;padding:16px}
button,input{background:#101719;color:inherit;font:inherit;font-size:16px;border:1px solid #68787e;border-radius:7px;padding:9px 14px}
input{width:102px;font-variant-numeric:tabular-nums}
button{cursor:pointer}
button:hover{border-color:var(--accent)}
button:disabled{opacity:.52;cursor:default}
button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
label{margin-top:10px}
button[type=submit]{color:#10201e;background:var(--accent);font-weight:650}
.zoom{margin:12px 0;padding:0;width:100%;display:grid;place-items:center;overflow:hidden;background:#131719}
img{display:block;max-width:100%;object-fit:contain}
.zoom img{height:clamp(150px,21vw,320px)}
dialog{max-width:96vw}
dialog img{max-height:80vh;margin:12px auto}
dialog::backdrop{background:#000b}
@media(max-width:850px){#grid{grid-template-columns:1fr}.zoom img{height:230px}}
</style>
</head>
<body><main>
<header><b>镜证　/　匿名评图</b><small id="seat">仅限获准的内部评委</small></header>
<h1>逐张核对工程细节</h1>
<section id="brief" aria-label="同一题面"></section>
<p>评分取 0 至 100 的整数。保真低于 80 或总分低于 70 直接出局。孔位、标识、轴心或方向出错，请给工程保真低于 80 分。首位并列、分歧或证据不足时保留原稿。</p>
<p>点击图像可放大到预览尺寸。预览长边最多 1024 像素。无法判断时请暂停并联系主持人。请独立评图，不与他人交换席位文件。</p>
<form id="form">
<div id="grid"></div>
<footer><span id="msg" role="status">正在核对题面与图像…</span><button type="submit" disabled>下载评分票据</button></footer>
</form>
<p>本页离线运行。下载的 JSON 仅含图位评分与交接校验字段，请只交回主持人。关闭后未下载的评分不保留。</p>
<noscript>请在支持 JavaScript 的本机浏览器中打开。</noscript>
<dialog id="viewer"><div class="line"><h2></h2><button type="button">关闭</button></div><img alt="放大预览"></dialog>
<script>
"use strict";
const head=@@HEADER@@;
const encoded="@@MATERIAL@@";
const ui=id=>document.getElementById(id);
const msg=ui('msg'),form=ui('form'),save=form.querySelector('button'),viewer=ui('viewer');
const fields=[['fidelity','工程保真 · 40%'],['material','材质 · 25%'],['light','光照 · 20%'],['composition','构图 · 15%']];
const slots=['A','B','C'], inputs=[];
async function sha(bytes){
  const digest=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
}
function add(parent,kind,label=''){
  const el=document.createElement(kind);
  el.textContent=label;parent.appendChild(el);
  return el;
}
function sync(){
  const count=inputs.filter(i=>/^(?:100|[1-9]?[0-9])$/.test(i.value)).length;
  msg.textContent="已填 "+count+" / 12 项";
  save.disabled=count!==12;
}
async function prepare(){
  const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
  if(await sha(bytes)!==head.sheet)throw Error();
  const {brief,images}=JSON.parse(new TextDecoder().decode(bytes));
  const previews=images.map((src,i)=>{
     const image=new Image();image.src=src;image.alt='放大预览 '+slots[i];return image;
  });
  await Promise.all(previews.map(x=>x.decode()));
  ui('seat').textContent='内部席位 '+head.seat+'　·　'+head.sheet.slice(0,10);
  for(const [k,label] of [['prompt','场景'],['camera','机位'],['constraints','技术约束']])
     add(ui('brief'),'p',label+'　'+brief[k]);
  add(ui('brief'),'p','原图 '+brief.width+' × '+brief.height+(brief.protected.length?'　锁区 '+JSON.stringify(brief.protected):''));
  viewer.querySelector('button').onclick=()=>viewer.close();
  slots.forEach((id,i)=>{
    const card=add(ui('grid'),'article');
    add(card,'h2','图 '+id);
    const btn=add(card,'button');btn.className='zoom';btn.type='button';btn.appendChild(previews[i]);
    btn.onclick=()=>{
      viewer.querySelector('h2').textContent='图 '+id;
      viewer.querySelector('img').src=images[i];
      viewer.showModal();
    };
    for(const [key,label] of fields){
       const input=add(add(card,'label',label),'input');
       Object.assign(input,{type:'number',min:0,max:100,step:1,required:true,placeholder:'—',name:id+'-'+key,inputMode:'numeric'});
       input.setAttribute('aria-label',id+' '+label);
       input.addEventListener('input',sync);
       inputs.push(input);
    }
  });
  sync();
}
form.addEventListener('submit',async evt=>{
  evt.preventDefault();
  if(save.disabled)return;
  sync();if(save.disabled)return;
  const ratings={},values=[];
  for(const id of slots){
    ratings[id]={};const row=[];
    for(const [key] of fields){
      const value=Number(form.elements.namedItem(id+'-'+key).value);ratings[id][key]=value;row.push(value);
    }
    values.push(row);
  }
  try{
    const bytes=new TextEncoder().encode(JSON.stringify([head.schema,head.seat,head.ticket,head.sheet,values]));
    const check=await sha(bytes);
    const a=document.createElement('a');
    a.download='ballot-'+head.seat+'.json';
    a.href=URL.createObjectURL(new Blob([JSON.stringify({...head,ratings,check},null,2)],{type:'application/json'}));
    document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),60000);
    msg.textContent='已生成票据，请确认下载并交回主持人';
  }catch{msg.textContent='生成失败，请换用支持文件下载和完整性核验的浏览器。'}
});
prepare().catch(()=>{msg.textContent='无法核验评审页，请用新版浏览器重新打开原文件。';save.disabled=true;});
</script></main></body></html>"""

"""Generate a self-contained, offline review page for anonymous render folders."""

import argparse
import hashlib
import json
import secrets
import shutil
from pathlib import Path

from PIL import Image


def _sanitize_png(source, target):
    # Blender stores the absolute workstation path in its PNG File tag.
    with Image.open(source, formats=["PNG"]) as img:
        if (
            img.mode != "RGB"
            or img.width > 3840
            or img.height > 2160
            or img.n_frames != 1
        ):
            raise ValueError("需要单张 RGB 渲染图")
        clean = Image.frombytes("RGB", img.size, img.tobytes())
        clean.save(target, compress_level=1, icc_profile=img.info.get("icc_profile"))
        with Image.open(target) as check:
            if check.tobytes() != img.tobytes() or check.text or check.getexif():
                raise ValueError("导出像素或元数据校验失败")


def package(root, renders, movies=False):
    """Package our own renderer's outputs. Keep the identity key outside review/."""
    if not 2 <= len(renders) <= 5 or len({p.resolve() for p in renders}) != len(
        renders
    ):
        raise ValueError("需要 2–5 组不同的本地结果")
    controls = set()
    candidates = []
    for path in renders:
        report = path / "quality.json"
        if (
            path.is_symlink()
            or report.is_symlink()
            or not report.is_file()
            or report.stat().st_size > 2**20
        ):
            raise ValueError("需要本地渲染报告")
        info = json.loads(report.read_bytes())
        opts = info["settings"]
        assembly = info["step"] in ("turbine", "mill")
        if assembly and (
            info["hashes"]["source"] != opts["source_sha256"]
            or opts["kind"] != info["step"]
        ):
            raise ValueError("装配来源不一致")
        controls.add(
            (
                info["step"],
                info["hashes"]["source" if assembly else "part.step"],
                opts.get("drive", False) if assembly else None,
                opts["width"],
                opts["samples"],
                opts["device"],
                opts["film_width"] if movies else None,
                opts["film_samples"] if movies else None,
            )
        )
        files = {
            k + ".png": info["stills"][k]["sha256"] for k in ("start", "hero", "end")
        }
        if movies:
            files["film.mp4"] = info["video"]["sha256"]
        for name, digest in files.items():
            src = path / name
            if src.is_symlink() or not src.is_file():
                raise ValueError("请提供已渲染的本地文件")
            with src.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("素材与报告不符")
        candidates.append((path, files))
    if len(controls) != 1:
        raise ValueError("需同题、同一工件和相同渲染条件")
    secrets.SystemRandom().shuffle(candidates)
    root.mkdir(mode=0o700)
    public = root / "review"
    public.mkdir()
    mapping = {}
    for label, (path, files) in zip("ABCDE", candidates, strict=False):
        folder = public / label
        folder.mkdir()
        mapping[label] = {"folder": path.name, "sources": files}
        for name in files:
            if name.endswith(".png"):
                _sanitize_png(path / name, folder / name)
            else:
                shutil.copyfile(path / name, folder / name)
    (root / "private-map.json").write_text(
        json.dumps(mapping, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return build(public)


def build(root: Path):
    """Embed only neutral aliases, common media names and hashes in the page."""
    labels = [c for c in "ABCDE" if (root / c).is_dir()]
    if len(labels) < 2:
        raise ValueError("至少需要两个匿名组 A–E")
    assets = {}
    for label in labels:
        folder = root / label
        if folder.is_symlink():
            raise ValueError("不能使用链接目录")
        hashes = {}
        for filename in ("hero.png", "start.png", "end.png", "film.mp4"):
            file = folder / filename
            if file.is_symlink():
                raise ValueError("不能使用链接素材")
            if not file.exists() and filename != "hero.png":
                continue
            if not file.is_file() or not file.stat().st_size:
                raise ValueError(f"缺少有效素材 {label}/{filename}")
            if file.suffix == ".png":
                with Image.open(file, formats=["PNG"]) as img:
                    img.verify()
            with file.open("rb") as stream:
                hashes[filename] = hashlib.file_digest(stream, "sha256").hexdigest()
        assets[label] = hashes
    videos = ["film.mp4" in group for group in assets.values()]
    if any(videos) and not all(videos):
        raise ValueError("请为全部候选提供影片，或仅使用静帧")
    shared = set.intersection(*(set(g) for g in assets.values()))
    media = {k: {f: h for f, h in v.items() if f in shared} for k, v in assets.items()}
    output = root / "index.html"
    with output.open("x", encoding="utf-8") as handle:
        handle.write(PAGE.replace("__MEDIA__", json.dumps(media)))
    return output


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; media-src 'self' file:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>镜证 · 工业镜头盲评</title>
<style>
:root{color-scheme:dark;--ink:#eaf0f4;--muted:#aab6c1;--mint:#92ead4;--edge:#303943;--tile:#181e24}
*{box-sizing:border-box}
body{margin:0;background:#0e1216;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
main{width:min(94%,1620px);margin:auto;padding-bottom:42px}
header,nav,footer,.row,.tools,.segment{display:flex;gap:12px;align-items:center}
header,nav,footer,.row{justify-content:space-between}
header{padding:20px 0;border-bottom:1px solid var(--edge)}
header b{display:flex;align-items:center;gap:12px;font-size:18px}
svg{width:28px;color:var(--mint)}
header small{letter-spacing:.16em;font:600 12px ui-monospace,monospace}
header span{color:var(--mint)}
nav{padding:24px 0 18px;flex-wrap:wrap}
h1,h2,p{margin:0}h1{font-size:clamp(21px,2vw,30px);letter-spacing:.03em}
h2{font-size:18px;font-weight:600}
small,p,footer{font-size:13px;color:var(--muted)}
button,select,textarea{font:inherit;color:inherit;background:#222b33;border:1px solid #35414b;border-radius:7px;padding:7px 13px}
button,select{cursor:pointer;min-height:39px;font-weight:550;font-size:14px}
button:hover,select:hover{border-color:var(--mint);background:#273942}
button:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--mint);outline-offset:3px}
button:disabled,select:disabled{opacity:.55;cursor:default}
button[aria-pressed=true],.primary{background:var(--mint);color:#122620;border-color:var(--mint)}
.segment{gap:4px;background:var(--tile);padding:4px;border-radius:10px;flex-wrap:wrap}
.segment button{border:0;background:transparent;min-height:36px}
.segment button[aria-pressed=true]{background:#30483f;color:#acf7df}
.segment button:hover{background:#303942}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
article{border-radius:13px;border:1px solid var(--edge);background:var(--tile);overflow:hidden}
article .row{padding:10px 14px}
article select{border:none;color:var(--mint);font-weight:600}
.media{display:block;position:relative;width:100%;padding:0;background:#080b0d;border:none;border-radius:0;aspect-ratio:16/9;cursor:zoom-in}
img,video{display:block;width:100%;height:100%;object-fit:contain;aspect-ratio:16/9}
.media span{position:absolute;right:12px;bottom:12px;padding:5px 9px;background:#091016d9;color:#eff6fc;border:1px solid #ffffff38;border-radius:5px;font-size:12px}
.tools{margin:12px 0}
input[type=range]{flex:1;min-width:64px;accent-color:var(--mint)}
output{font:13px ui-monospace,monospace}
section{border-top:1px solid var(--edge);padding:18px 0;margin-top:20px}
#progress{color:var(--mint);font-size:14px}
table{border-collapse:collapse;width:100%;table-layout:fixed}
th,td{text-align:center;padding:9px 4px;border-bottom:1px solid #29323b}
th{color:#b8c6d2;font-weight:500;font-size:14px}
td:first-child{font-weight:650;color:var(--mint)}
td select{min-width:0;width:100%;max-width:180px;background:#171e24}
.opts{display:grid;grid-template-columns:1fr 2fr;gap:14px;margin:18px 0}
label{display:grid;gap:7px;font-size:14px;align-content:start}
textarea{resize:vertical;min-height:78px}
footer{flex-wrap:wrap;padding-top:16px;border-top:1px solid var(--edge)}
#status{color:#f9c78e}
dialog{max-width:98vw;max-height:96vh;padding:0;border:1px solid #4c5a64;border-radius:12px;background:#13191f}
dialog::backdrop{background:#030609ed}
dialog .row{padding:10px 14px}
#zoom{max-height:82vh;max-width:96vw;width:min(92vw,1700px);overflow:auto}
#zoom img,#zoom canvas{width:100%;height:auto;display:block}
#zoom.big img,#zoom.big canvas{width:200%;max-width:none}
[hidden]{display:none!important}
@media(max-width:760px){main{width:93%}.grid{grid-template-columns:1fr;gap:10px}.row{gap:5px}header small{display:none}nav{padding:16px 0}.segment{gap:1px}.segment button{padding:6px 10px}.tools{gap:6px;flex-wrap:wrap}.tools button{padding:6px 8px}article .row{padding:5px 10px}th,td{padding:7px 2px;font-size:12px}td select{padding:4px 0;font-size:13px}.opts{grid-template-columns:1fr}.score .row{flex-wrap:wrap}#zoom.big img,#zoom.big canvas{width:300%}footer button{width:100%}}
</style></head>
<body><main>
<header><b><svg viewBox="0 0 30 30" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3H3v9m15-9h9v9M3 18v9h9m15-9v9h-9M10 9v12l11-6Z"/></svg>镜证 <small>FRAMETRACE</small></b><span>离线盲评</span></header>
<nav><div><h1>工业镜头对照</h1><p id="note"></p></div><div class="segment" id="modes" role="group" aria-label="画面类型"></div></nav>
<div class="grid" id="views"></div>
<div id="player" class="tools" hidden><button id="play">同步播放</button><button id="prev">−0.1 秒</button><button id="next">+0.1 秒</button><input type="range" min="0" step=".001" value="0" id="time" aria-label="同步进度"><output id="clock"></output></div>
<p id="status" role="alert"></p>
<section class="score">
<div class="row"><h2>独立评分</h2><span id="progress" role="status"></span></div>
<p>1 分为明显不足，3 分为可用，5 分为出色。看不清或缺少依据时选“不可评”。各项分别记录。</p>
<table><thead><tr><th>方案</th><th>几何可读</th><th>金属质感</th><th>布光</th><th>构图</th><th>运镜</th></tr></thead><tbody id="marks"></tbody></table>
<div class="opts"><label>整体偏好<select id="pick"></select><small>完成各项评价后自行选择，允许平局。</small></label><label>审片备注<textarea maxlength="3000" id="comment" placeholder="可记录时间点、孔位遮挡、高光过曝或镜头跳动。"></textarea></label></div>
<footer><span>仅保留在当前页面。关闭前请下载评分，未完成的记录按草稿保存。</span><button class="primary" id="save">下载评分 JSON</button></footer>
</section>
</main>
<dialog id="detail"><div class="row"><strong id="caption"></strong><div class="tools"><button id="scale">放大</button><button id="close">关闭</button></div></div><div id="zoom"></div></dialog>
<script>
const assets=__MEDIA__, ids=Object.keys(assets), names={'start.png':'起幅','hero.png':'主画面','end.png':'落幅','film.mp4':'运镜'};
const $=id=>document.getElementById(id), film='film.mp4', hasFilm=film in assets[ids[0]], pair=ids.slice(0,2);
const el=(name,text)=>{const n=document.createElement(name);if(text!=null)n.textContent=text;return n};
const option=(node,value,text)=>node.add(new Option(text,value));
let mode='hero.png',epoch=0,vids=[],span=0;
$('note').textContent=ids.length+' 个匿名方案 · 点击画面查看细节'+(hasFilm?'，切换运镜可联动播放。':'，静帧组不评运镜。');
for(const m in names){if(!(m in assets[ids[0]]))continue;let b=el('button',names[m]);b.onclick=()=>show(m);b.dataset.mode=m;$('modes').append(b)}
const panels=pair.map((label,i)=>{
 const box=el('article'),bar=el('div'),sel=el('select'),btn=el('button');bar.className='row';btn.className='media';
 sel.ariaLabel=(i?'右':'左')+'侧方案';for(const id of ids)option(sel,id,'方案 '+id);sel.value=label;
 sel.onchange=()=>{if(sel.value===pair[1-i])pair[1-i]=pair[i];pair[i]=sel.value;show(mode)};
 btn.onclick=()=>inspect(i);bar.append(sel,el('small',i?'对照 02':'对照 01'));box.append(bar,btn);$('views').append(box);return {sel,btn}
});
function stop(){vids.forEach(v=>v.pause());$('play').textContent='同步播放'}
function tick(t){$('time').value=t;$('clock').textContent=t.toFixed(2)+' / '+span.toFixed(2)+' s'}
function seek(t){if(!span)return;stop();t=Math.max(0,Math.min(span,t));vids.forEach(v=>v.currentTime=t);tick(t)}
function show(m){
 const pos=mode===m&&vids.length?vids[0].currentTime:0;
 stop();mode=m;vids=[];span=0;const seq=++epoch;
 $('player').hidden=true;$('status').textContent='';
 for(const b of $('modes').children)b.setAttribute('aria-pressed',String(m===b.dataset.mode));
 panels.forEach(({sel,btn},i)=>{
   const id=pair[i],art=el(m===film?'video':'img');sel.value=id;
   if(m===film){art.muted=true;art.playsInline=true;art.preload='auto';vids.push(art);
    art.onloadedmetadata=()=>{
      if(seq!==epoch||vids.length!==2||!vids.every(v=>Number.isFinite(v.duration)&&v.duration>0))return;
      if(Math.abs(vids[0].duration-vids[1].duration)>.002){$('status').textContent='两段时长不一致，无法同步对比。';return}
      span=Math.min(...vids.map(v=>v.duration));$('time').max=span;$('player').hidden=false;seek(pos)
    }
    art.onended=()=>{if(seq===epoch){stop();tick(span)}};
   }else art.alt='方案 '+id+' · '+names[m];
   art.onerror=()=>{if(seq===epoch){stop();$('player').hidden=true;$('status').textContent='素材无法读取，请确认影片编码与相对路径。'}};
   art.src=id+'/'+m;btn.ariaLabel='放大方案 '+id;btn.replaceChildren(art,el('span','⤢  放大'));
 })
}
function sync(seq){
 if(seq!==epoch||!vids.length||vids[0].paused)return;
 const [a,b]=vids;if(Math.abs(a.currentTime-b.currentTime)>.045&&!b.seeking)b.currentTime=a.currentTime;
 tick(a.currentTime);requestAnimationFrame(()=>sync(seq))
}
$('play').onclick=async()=>{
 if(!vids[0].paused){seek(vids[0].currentTime);return}
 if(vids[0].currentTime>=span-.001)seek(0);
 const seq=epoch;
 try{await Promise.all(vids.map(v=>v.play()));if(seq===epoch){$('play').textContent='同步暂停';sync(seq)}}
 catch{if(seq===epoch){stop();$('status').textContent='同步播放失败，请检查影片。'}}
};
$('time').oninput=e=>seek(Number(e.target.value));$('prev').onclick=()=>seek(vids[0].currentTime-.1);$('next').onclick=()=>seek(vids[0].currentTime+.1);
function inspect(i){
 const art=panels[i].btn.firstChild;
 let detail;
 if(mode===film){if(art.readyState<2)return;stop();detail=el('canvas');detail.width=art.videoWidth;detail.height=art.videoHeight;detail.getContext('2d').drawImage(art,0,0);seek(art.currentTime)}
 else detail=art.cloneNode();
 $('caption').textContent='方案 '+pair[i]+' · '+names[mode]+(mode===film?' '+art.currentTime.toFixed(2)+' s':'');
 $('zoom').replaceChildren(detail);$('zoom').className='';$('scale').textContent='放大';$('detail').showModal()
}
$('close').onclick=()=>$('detail').close();
$('scale').onclick=()=>{$('scale').textContent=$('zoom').classList.toggle('big')?'适应窗口':'放大'};
show(mode);
const scores={},keys=['geometry','metal','lighting','composition','motion'],criteria=['几何可读','金属质感','布光','构图','运镜'];
for(const id of ids){
 scores[id]={};let tr=el('tr');tr.append(el('td',id));
 keys.forEach((key,i)=>{
  let td=el('td'),s=el('select');s.ariaLabel=id+' '+criteria[i];option(s,'','待评');
  for(let n=1;n<=5;n++)option(s,n,n+' 分');option(s,'na','不可评');
  if(!hasFilm&&key==='motion'){s.value='na';s.disabled=true}
  scores[id][key]=s;s.onchange=progress;td.append(s);tr.append(td)
 });$('marks').append(tr)
}
const pick=$('pick');option(pick,'','尚未选择');
for(const id of ids)option(pick,id,'方案 '+id);
option(pick,'tie','平局');option(pick,'na','不可评');
function progress(){
 const all=Object.values(scores).flatMap(r=>Object.values(r)).filter(s=>!s.disabled);
 const done=all.filter(s=>s.value).length;
 const rated=ids.every(id=>Object.values(scores[id]).some(s=>Number(s.value)>0));
 $('progress').textContent='已评 '+done+' / '+all.length;
 pick.disabled=done!==all.length;
 for(const opt of pick.options)opt.disabled=!rated&&opt.value!==''&&opt.value!=='na';
 if(pick.disabled||pick.selectedOptions[0]?.disabled)pick.value='';
}
progress();
$('save').onclick=()=>{
 progress();
 const values=Object.fromEntries(ids.map(id=>[id,Object.fromEntries(keys.map(key=>{const v=scores[id][key].value;return [key,v==='na'?v:v?Number(v):null]}))]));
 const data={schema:'frametrace.scene-review.v1',assets,ratings:values,preference:pick.value||null,comment:$('comment').value,stage:pick.value?'recorded':'draft'};
 const a=el('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
 a.download='scene-review-'+Date.now()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
};
</script></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--from-renders", type=Path, nargs="+", help="从同题渲染目录随机生成审片包"
    )
    parser.add_argument(
        "--movies", action="store_true", help="收录由镜证渲染器生成的无声短片"
    )
    args = parser.parse_args()
    if args.movies and not args.from_renders:
        parser.error("--movies 需要 --from-renders")
    try:
        print(
            package(args.root, args.from_renders, args.movies)
            if args.from_renders
            else build(args.root)
        )
    except FileExistsError:
        parser.exit(2, "已有 index.html，请选择新的审片目录。\n")
    except (
        OSError,
        ValueError,
        SyntaxError,
        KeyError,
        TypeError,
        RecursionError,
        Image.DecompressionBombError,
    ):
        parser.exit(2, "请检查目录、匿名组及素材，影片需要全部提供或全部省略。\n")


if __name__ == "__main__":
    main()

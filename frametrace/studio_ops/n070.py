from .n069 import *

SPEC = spec(
    "随片课堂与复播规则",
    "打包离线 HTML 与主附片。跳章不触发插播，顺播首次越过插入点时触发。可切换有无附片，缺件时保留主片。",
    toggle("insert", "打包附片", True),
    kind="film",
)


def playlist(doc, title, insert):
    buttons = "".join(
        f'<button data-t="{whole(n, 0, 86399)}">{escape(name)}</button>'
        for n, name in doc["chapters"]
    )
    point = whole(doc["at"], 1, 86399)
    token = fingerprint(doc)
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>镜证 · 审阅课堂</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:dark}body{margin:auto;max-width:1120px;padding:3vw;background:#11151a;color:#e9eff4;font:15px/1.6 system-ui}h1{font-size:24px}small{color:#84d6c8;font-size:12px;letter-spacing:.09em}
header,nav,footer{display:flex;gap:8px;flex-wrap:wrap;align-items:center}header{justify-content:space-between}video{width:100%;max-height:66vh;background:black;border-radius:8px}
button,select{padding:8px 14px;border-radius:6px;background:#202930;color:inherit;border:1px solid #394653;cursor:pointer;font:inherit}button:hover,button[aria-current=true]{background:#294a46;color:#95efda;border-color:#458d80}
button:focus-visible{outline:2px solid #e4b475}#status{color:#a8bac7;margin-right:auto}nav{margin-block:18px}footer{border-top:1px solid #323d43;padding-top:12px}#time{color:#d3e7f0;font-variant-numeric:tabular-nums}
</style><header><div><small>FRAMETRACE　/　内部课堂</small><h1>"""
        + escape(title)
        + """</h1></div><output id="time"></output></header>
<video id="base" src="movie.mp4" controls playsinline><track kind="subtitles" src="captions.vtt" srclang="zh" default></video>
<video id="extra" controls playsinline hidden>"""
        + (
            """<track kind="subtitles" src="extra.vtt" srclang="zh" default>"""
            if insert
            else ""
        )
        + """</video>
<footer><span role="status" id="status">"""
        + ("顺播首次插入，跳章不插播。" if insert else "仅主片 · 未含附片")
        + """</span><button id="resume" hidden>从上次继续</button><button id="again" hidden>回看附片</button><button id="skip" hidden>返回主片</button>
<select aria-label="倍速" id="speed"><option value=".75">0.75×</option><option value="1" selected>1×</option><option value="1.5">1.5×</option><option value="2">2×</option></select></footer>
<nav>"""
        + buttons
        + """</nav><script>
const $=id=>document.getElementById(id),main=$('base'),clip=$('extra'),skip=$('skip'),note=$('status'),again=$('again'),resume=$('resume'),speed=$('speed'),buttons=[...document.querySelectorAll('[data-t]')];
const at="""
        + str(point)
        + """/24,storage="ft.course."""
        + token
        + """";
let used=false,missing="""
        + ("false" if insert else "true")
        + """,prev=0,point=at,saved=null;
const play=v=>v.play().catch(()=>note.textContent='请点击播放继续');
function back(t){clip.pause();clip.hidden=skip.hidden=true;again.hidden=missing;main.hidden=false;main.currentTime=prev=t;note.textContent=missing?'仅播放主片':'已回到主片';play(main)}
function show(t){if(missing)return;used=true;point=t;main.pause();main.hidden=again.hidden=true;clip.hidden=skip.hidden=false;clip.currentTime=0;note.textContent='正在播放附片 · 播放完成后继续主片';play(clip)}
clip.onerror=()=>{missing=true;again.hidden=true;note.textContent='附片不可用，仅播放主片。';if(!clip.hidden)back(point)};
if(!missing){again.hidden=false;clip.src="extra.mp4"}
skip.onclick=clip.onended=()=>back(point);
again.onclick=()=>show(main.currentTime);
speed.onchange=()=>main.playbackRate=clip.playbackRate=Number(speed.value);
main.onseeked=()=>{prev=main.currentTime};
try{saved=JSON.parse(localStorage.getItem(storage));resume.hidden=!(saved&&Number.isFinite(saved.t)&&saved.t>.2)}catch{}
resume.onclick=()=>{used=!!saved.used;resume.hidden=true;back(saved.t)};
main.onplay=()=>resume.hidden=true;
function save(){try{if(main.ended)localStorage.removeItem(storage);else if(main.currentTime>.2)localStorage.setItem(storage,JSON.stringify({t:main.hidden?point:main.currentTime,used}))}catch{}}
main.addEventListener('timeupdate',save);addEventListener('pagehide',save);main.onended=save;
function tick(){
const t=main.currentTime;
if(!main.hidden&&!main.seeking&&!main.paused){
if(!used&&!missing&&prev<at&&t>=at)show(at);
prev=t;
}
const active=main.hidden?clip:main;
const fmt=t=>new Date(Math.max(0,t||0)*1000).toISOString().slice(11,19);
const next=(main.hidden?'附片 ':'主片 ')+fmt(active.currentTime)+' / '+fmt(active.duration);
if($('time').textContent!==next)$('time').textContent=next;
for(let i=0;i<buttons.length;i++){
const active=Number(buttons[i].dataset.t)<=t*24&&(i+1===buttons.length||Number(buttons[i+1].dataset.t)>t*24);
if(buttons[i].getAttribute('aria-current')!==String(active))buttons[i].setAttribute('aria-current',String(active))
}
requestAnimationFrame(tick)}
requestAnimationFrame(tick);
for(const b of buttons)b.onclick=()=>back(Number(b.dataset.t)/24);
</script></html>"""
    )


def lesson(ctx):
    doc = latest(ctx, "n069")
    need(doc["main"] == digest(source(ctx)), "主片已更新")
    return doc


def run(ctx, d):
    doc = lesson(ctx)
    ins = d["insert"]
    need(type(ins) == bool, "请选择附片策略")
    html = playlist(doc, ctx.project.title, ins)
    with zipfile.ZipFile(ctx.out / "player.zip", "w") as z:
        z.write(source(ctx), "movie.mp4")
        z.write(source(ctx, "captions.vtt"), "captions.vtt")
        z.writestr("index.html", html)
        z.write(ctx.file("n069", "map.json"), "map.json")
        if ins:
            z.write(ctx.file("n069", "extra.mp4"), "extra.mp4")
            z.writestr(
                "extra.vtt",
                "WEBVTT\n\n"
                + re.sub(
                    r"(\d\d:\d\d:\d\d),",
                    r"\1.",
                    ctx.file("n069", "extra.srt").read_text(),
                ),
            )
    return result(
        "离线播放器 · " + ("含附片" if ins else "仅主片"),
        warnings=["字幕轨可能受浏览器本地文件访问限制，建议经本机静态服务打开"],
        insert=ins,
        source=fingerprint(doc),
        sha256=digest(ctx.out / "player.zip"),
    )

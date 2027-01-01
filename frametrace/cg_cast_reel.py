"""Standalone dual-track listening sheet. Never sends votes or opens an order."""

import json

from .advisor.cases_core import digest, enum, integer, need, text
from .power_review.common import fields


def review_notes(reel, ballot):
    fields(ballot, "batch notes")
    need(ballot["batch"] == digest(reel), "记录来自其他批次")
    notes = ballot["notes"]
    need(
        type(notes) is list and 0 < len(notes) <= len(reel["rows"]), "需要实际复听记录"
    )
    reviewed = {}
    for record in notes:
        fields(record, "id heard decision note")
        n = integer(record["id"], 1, len(reel["rows"]))
        need(n not in reviewed, "同一句重复提交")
        heard = text(record["heard"], 200)
        decision = enum(
            record["decision"], ("原声清楚", "混音掩蔽", "建议补录", "仍有疑问")
        )
        note = record["note"]
        if isinstance(note, str):
            note = note.replace("\r", " ").replace("\n", " ")
        if note != "" or decision != "原声清楚":
            text(note, 400)
        reviewed[n] = {
            "heard": heard,
            "decision": decision,
            "note": note,
            "script": reel["rows"][n - 1]["text"],
        }
    return {
        "batch": digest(reel),
        "reviewed": {str(k): v for k, v in reviewed.items()},
        "untouched": [r["id"] for r in reel["rows"] if r["id"] not in reviewed],
        "follow_up": [n for n, r in reviewed.items() if r["decision"] != "原声清楚"],
        "source": "未核验身份的原声复听笔记",
        "winner": None,
        "signed_off": False,
    }


def page(reel):
    payload = json.dumps(
        {"rows": reel["rows"], "batch": digest(reel)}, ensure_ascii=False
    ).replace("<", r"\u003c")
    return _HTML.replace("<!--RECORD-->", payload).encode()


_HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src 'self' file:; base-uri 'none'; form-action 'none'">
<title>镜证 · 原声复听</title>
<style>
:root{color-scheme:dark;font:16px/1.65 system-ui;color:#f1f6fc;background:#10161e;accent-color:#77e1c5}
body{max-width:920px;margin:auto;padding:4vw}small,footer,p{color:#b6c5d5}
h1{font-size:clamp(22px,4vw,32px);margin:.4em 0}h2{font-size:21px;margin:0}
b{color:#88e8d5}nav,.pair,header{display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:space-between}
nav{margin:25px 0;display:grid;grid-template-columns:repeat(12,1fr)}
button,input,select,textarea{font:inherit;color:inherit;border:1px solid #526175;border-radius:8px;background:#16212e;padding:10px;box-sizing:border-box}
input,textarea,select{min-width:0;width:100%;margin:5px 0 16px}button{cursor:pointer}
button:hover{border-color:#83e8cb}button[aria-current=true],#save{background:#8de5cc;color:#06251e}
button[data-done=true]{box-shadow:inset 0 -4px #4baf98}
button:disabled{opacity:.6;cursor:default}
:focus-visible{outline:3px solid #ffda89;outline-offset:3px}
article,aside{border:1px solid #354153;border-radius:14px;padding:clamp(12px,3vw,32px);background:#19232f}
aside{margin:18px 0;background:#101923;padding:14px}aside p{margin:.35em 0}
.pair{margin:20px 0}.pair label{flex:1;min-width:250px}audio{display:block;margin-top:8px;width:100%}
footer{font-size:14px;margin:18px 0}#msg{color:#ffe49a}
@media(max-width:660px){nav{grid-template-columns:repeat(6,1fr)}}
</style>
<header><b>镜证　/　声音工坊</b><small>内部复听　·　48 kHz　·　24 fps</small></header>
<h1>球磨机工作原理 <small>原声复听</small></h1>
<p>先听干声和混音，写下听到的内容，再展开原稿。只记录原片问题，不参与四路候选排名。</p>
<nav id="nav" aria-label="选择句子"></nav>
<article><header><h2 id="label"></h2><small id="when"></small></header>
<div class="pair">
<label>旁白干声<audio controls preload="metadata" id="dry"></audio></label>
<label>环境声混音<audio controls preload="metadata" id="mix"></audio></label>
</div>
<label>听写<input maxlength="200" id="heard" placeholder="写下你听到的内容"></label>
<button id="reveal">对照原稿和机器转写</button>
<aside hidden id="info">
<b id="script"></b><p id="pinyin"></p><p id="asr"></p>
<small>拼音来自制作记录。请核对实际发音，同音字的转写差异不能证明错读。</small>
</aside>
<section hidden id="form">
<label>复听意见<select id="verdict"><option value="">请选择</option><option>原声清楚</option><option>混音掩蔽</option><option>建议补录</option><option>仍有疑问</option></select></label>
<label>问题位置和修改建议<textarea id="note" rows="2" maxlength="400"></textarea></label>
<button id="save">记录并继续</button></section>
<p id="msg" role="status"></p></article>
<div class="pair"><b id="count"></b><button id="download" disabled>导出已记录的复听意见</button></div>
<footer>仅供内部复核。切换句子会保留本页草稿，关闭前请导出。记录不构成商用授权或独立签收。</footer>
<script>
const {rows,batch}=<!--RECORD-->, $=s=>document.getElementById(s), drafts={},notes={}, k=n=>String(n).padStart(2,'0');
let current=0;
const stop=()=>[$('dry'),$('mix')].forEach(el=>el.pause());
function refresh(){
  const n=Object.keys(notes).length;
  $('count').textContent='已记录 '+n+' / '+rows.length+' 句';
  $('download').disabled=!n;
  [...$('nav').children].forEach((b,i)=>{b.dataset.done=!!notes[i+1];b.setAttribute('aria-current',String(current===i+1))});
}
function show(n){
  stop();current=n;const r=rows[n-1], d=drafts[n]||{};
  $('label').textContent='第 '+k(n)+' 句'+(r.matched?'':'　·　转写待核');
  $('when').textContent=r.window.map(s=>(s/48000).toFixed(3)+' s').join(' – ');
  $('dry').src=k(n)+'-narration.wav';$('mix').src=k(n)+'-mix.wav';
  $('heard').value=d.heard||'';$('note').value=d.note||'';$('verdict').value=d.decision||'';
  $('info').hidden=$('form').hidden=!d.shown;$('reveal').hidden=!!d.shown;
  $('heard').readOnly=!!d.shown;$('msg').textContent='';
  $('script').textContent=r.text;$('pinyin').textContent='制作拼音　'+r.pinyin;$('asr').textContent='混音转写　'+r.asr;
  refresh();
}
function remember(){
  drafts[current]={heard:$('heard').value.trim(),note:$('note').value.trim(),decision:$('verdict').value,shown:!$('info').hidden};
  delete notes[current];refresh()
}
['heard','verdict','note'].forEach(name=>$(name).oninput=remember);
$('dry').onplay=()=>$('mix').pause();$('mix').onplay=()=>$('dry').pause();
$('reveal').onclick=()=>{
 if(!$('heard').value.trim())return $('msg').textContent='请先写下听到的内容。';
 $('info').hidden=$('form').hidden=false;$('reveal').hidden=true;$('heard').readOnly=true;
 $('msg').textContent='';remember()
};
$('save').onclick=()=>{
 remember();const {heard,decision,note}=drafts[current];
 if(!decision||(decision!=='原声清楚'&&!note))return $('msg').textContent='请选择意见，有疑问时请说明原因。';
 notes[current]={id:current,heard,decision,note};refresh();
 const next=rows.find(r=>r.id>current&&!notes[r.id])||rows.find(r=>!notes[r.id]);
 if(next)show(next.id);else $('msg').textContent='已记录全部句子，请导出。'
};
$('download').onclick=()=>{
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify({batch,notes:Object.values(notes)},null,2)],{type:'application/json'}));
 a.href=url;a.download='listening-'+batch.slice(0,8)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),3000)
};
rows.forEach(r=>{const b=document.createElement('button');b.textContent=k(r.id);b.onclick=()=>show(r.id);$('nav').append(b)});
show((rows.find(r=>!r.matched)||rows[0]).id);
</script></html>"""

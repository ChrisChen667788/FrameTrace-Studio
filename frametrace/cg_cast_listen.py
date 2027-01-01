"""The evaluator gets a static, offline page and anonymized PCM files only."""

import json
from html import escape


def html(subject, forms):
    terms = "　".join(
        f"{m['term']} → {m['reading']} {m['note']}" for m in subject["matches"]
    )
    brief = [
        ("讲稿", subject["script"]),
        ("读法", subject["spoken"]),
        ("要求", subject["direction"]),
        ("术语", terms),
    ]
    description = "".join(f"<dt>{k}</dt><dd>{escape(v)}</dd>" for k, v in brief if v)
    seats = json.dumps(forms, ensure_ascii=True).replace("<", "\\u003c")
    return (START + description + CONTROLS + seats + LISTEN).encode()


START = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src 'self' file:; base-uri 'none'; form-action 'none'">
<title>镜证 · 配音盲听</title>
<style>
*{box-sizing:border-box}body{margin:auto;padding:clamp(16px,4vw,40px);max-width:1032px;background:#12171c;color:#e9edf1;font:16px/1.6 system-ui,sans-serif;color-scheme:dark}
p,dt{color:#b4c0cd}h1{margin:8px 0;font-size:26px}small,b,output{color:#79e8cb}
dt,dd{margin:0;overflow-wrap:anywhere}dl{display:grid;grid-template-columns:52px 1fr;gap:6px}
label{display:grid;gap:4px}fieldset,header{margin:0;padding:16px 0;display:flex;align-items:center;flex-wrap:wrap;border:0;border-bottom:1px solid #394049;gap:16px}
input,select,button{font:inherit;background:#1f2730;color:inherit;padding:8px;border-radius:6px;border:1px solid #627384}
input[type=number]{width:96px}audio{max-width:100%}.record{flex:1 1 210px;min-width:0}button{font-weight:bold;cursor:pointer;margin-top:16px;background:#79e8cb;color:#101a20}
:focus-visible{outline:3px solid #e5c97c;outline-offset:3px}output{display:block}
</style><main><small>镜证　/　离线审片</small><h1>配音盲听</h1><dl>"""
CONTROLS = """</dl><p>使用指定席位，按顺序听完四条干声。保持音量不变，记录错读、漏字或多字次数。清晰度和自然度从 1 分（较差）到 5 分（优秀）。</p>
<form><header><label>席位<select id="seat" required><option value="">请选择</option>
<option>1</option><option>2</option><option>3</option><option>4</option></select></label>
<label>匿名听评代号<input id="name" maxlength="64" required autocomplete="off" placeholder="例 R17"></label></header>
<section></section><button>导出选票</button><output role="status"></output></form>
<p>仅交回自己的 JSON 选票。页面不联网，关闭后不会保留评分。</p></main>
<script>
const templates="""
LISTEN = r""";
const el=s=>document.querySelector(s), area=el('section'), seat=el('#seat');
let ballot;
seat.onchange=()=>{
  area.replaceChildren(); el('output').textContent='';
  if(!seat.value){ballot=null;return}
  ballot=JSON.parse(JSON.stringify(templates[Number(seat.value)-1]));
  for(const [i,row] of ballot.scores.entries()){
    const line=document.createElement('fieldset');
    line.setAttribute('aria-label','干声 '+row.id);
    const box=document.createElement('div');box.className='record';
    const text=document.createElement('b');text.textContent=row.id+'　待试听';
    const track=document.createElement('audio');
    track.controls=true; track.src=row.id+'.wav'; track.setAttribute('aria-label','试听 '+row.id);
    track.onplay=()=>{
      if(i>0 && !ballot.scores[i-1].heard) {
        track.pause(); el('output').textContent='请依照页面顺序试听';return
      }
      document.querySelectorAll('audio').forEach(other=>{if(other!==track)other.pause()})
    };
    track.onended=()=>{
      if(track.played.length===1 && track.played.start(0)<0.05 && track.played.end(0)>track.duration-0.05){
        row.heard=true;text.textContent=row.id+'　已听完';el('output').textContent='';
      }else{el('output').textContent='请完整播放，避免跳过片段'}
    };
    track.onerror=()=>el('output').textContent='音频不可用，请核对同目录下的四个 WAV 文件';
    box.append(text,document.createElement('br'),track);line.append(box);
    for(const [key,title] of [['clarity','清晰度'],['natural','自然度'],['errors','错读次数']]){
      const label=document.createElement('label');label.textContent=title;
      const n=document.createElement('input');n.type='number';n.required=true;
      n.min=key==='errors'?0:1;n.max=key==='errors'?500:5;
      n.oninput=()=>row[key]=n.valueAsNumber;label.append(n);line.append(label)
    }
    area.append(line)
  }
};
el('form').onsubmit=e=>{
  e.preventDefault();
  if(!ballot || !ballot.scores.every(r=>r.heard)){
    el('output').textContent='请先完整试听四条干声';return
  }
  const name=el('#name').value.trim();
  if(!/^[\p{L}\p{N}_.-]{1,64}$/u.test(name)||name.startsWith('__')||['.','..','constructor','prototype'].includes(name)){
    el('output').textContent='请输入有效代号，仅使用字母、汉字、数字、下划线、短横线和点';return
  }
  ballot.reviewer=name;
  const url=URL.createObjectURL(new Blob([JSON.stringify(ballot)],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download='vote-'+ballot.seat+'.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
  el('output').textContent='已请求下载选票，请确认文件已保存。';
};
seat.value='';
</script></html>"""

"""Collect offline, plan-bound comments before full-film review. Never issue approvals."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from frametrace.cg_gate import HASH, ROLES, check, load_strict, role_review
from frametrace.cg_render import FPS, PRESETS, checked_volume, digest
from frametrace.fusion import CUTS, LENGTH, sha

TOPICS = {
    "director": (
        "导演",
        "六镜叙事与视线",
        "五个切点的黑闪、运动连续性",
        "景别、景深与光影",
    ),
    "industrial": (
        "工业专家",
        "设备尺寸、衬板与运行方向",
        "粒度分布、矿样与破碎试验",
        "流固耦合收敛与能量残差",
    ),
    "color": (
        "调色",
        "线性 EXR 与色彩变换",
        "高光截断与暗部细节",
        "逐镜匹配与校准监看",
    ),
    "sound": (
        "声音",
        "四路同稿盲听与发音",
        "音色授权及商用范围",
        "画面对位、响度与混音",
    ),
    "customer": (
        "客户",
        "工艺表述与业务准确性",
        "品牌、传播范围与授权",
        "最终交付规格与复开",
    ),
}
GAPS = {
    "director": "需全片封装与逐帧复核，逐一核查 240、480、720、960、1200 帧及其相邻帧，复查补渲结果。",
    "industrial": "需设备实测、同步测速、同批筛析、落锤留样与流固收敛报告。设计值、代理画面和数值自检不能代替实测。",
    "color": "需真实逐帧线性 EXR、校准监看和调色师签批。传输试样仅用于测试读写。",
    "sound": "需四路授权录音、真人盲听、逐句发音及最终混音复核。",
    "customer": "需绑定完整成片及交付清单，核对权利和项目授权。导演、工业专家、客户须另走独立签署。",
}
SCHEMA = "ft.handoff.plan.1"
NOTE = "ft.handoff.comment.1"


def baseline(plan):
    data = load_strict(plan)
    job = data.pop("job")
    check(
        job == digest(data)
        and data["schema"] == 1
        and data["fps"] == FPS
        and data["preset"] in PRESETS
        and PRESETS[data["preset"]] == (data["width"], data["spp"]),
        "作业摘要、规格或帧率不符",
    )
    check(
        all(HASH.fullmatch(data[key]) for key in ("blend", "map", "physics", "driver")),
        "输入摘要无效",
    )
    last = 0
    for a, b in data["ranges"]:
        check(
            type(a) is type(b) is int
            and a == last + 1
            and a <= b <= min(a + 23, LENGTH)
            and (a - 1) // 240 == (b - 1) // 240,
            "分段有间断或跨镜",
        )
        last = b
    check(last == LENGTH, "仅支持全片计划")
    return {
        "job": job,
        "plan_sha256": sha(plan),
        "width": data["width"],
        "fps": FPS,
        "total": LENGTH,
    }


def observations(lab):
    if not lab:
        return {}
    info = {}

    def add(name, relative):
        p = lab / relative
        if not p.exists():
            return None
        check(p.resolve().is_relative_to(lab.resolve()), "证据越界")
        item = load_strict(p)
        check(
            item.get("signed_off", item.get("independent_acceptance")) is False,
            "预检资料不接受签收声明",
        )
        info[name] = {"sha256": sha(p)}
        return item

    if add("industrial", "flow/full/summary.json"):
        info["industrial"]["fact"] = "流固数值试验记录，仍需核查能量残差和实测代表性。"
    if d := add("field", "field/observed/motion.json"):
        check(
            d["scope"] == "cached_screen_motion_only"
            and d["rpm"] is None
            and type(d["frame_count"]) is int,
            "现场记录无效",
        )
        info["field"]["fact"] = (
            f"现场影像缓存 {d['frame_count']} 帧，仅供画面运动对照。"
        )
    if d := add("color", "reel/decoded.json"):
        check(
            d["rendered_master"] is False and d["length"] == len(d["frames"]) == LENGTH,
            "须为全长传输测试",
        )
        info["color"]["fact"] = f"EXR 传输测试 {LENGTH} 帧，未绑定真实渲染母版。"
    if d := add("sound", "voice/summary.json"):
        eligible = d["eligible"]
        check(
            set(eligible) == {"moss_api", "moss_local", "minimax", "jimeng"}
            and all(type(n) is int and 0 <= n <= 12 for n in eligible.values()),
            "配音候选数异常",
        )
        info["sound"]["fact"] = (
            f"四路配音预检 {sum(eligible.values())}/48 份，真人盲评另验。"
        )
    return info


def snapshot(plan, lab=None):
    base = baseline(plan)
    state = load_strict(plan.with_name("status.json"))
    n = state["verified"]
    check(
        state["job"] == base["job"]
        and state["signed_off"] is False
        and state["requested"] == LENGTH
        and type(n) is int
        and n in {0, *[b for _, b in load_strict(plan)["ranges"]]},
        "队列状态与计划不符",
    )
    doc = dict(
        schema=SCHEMA,
        **base,
        verified_at_snapshot=n,
        queue_updated_utc=datetime.fromtimestamp(state["updated"], UTC).isoformat(),
        pending=GAPS,
        topics={r: list(t) for r, t in TOPICS.items()},
        cuts=[f - 1 for f in CUTS[1:]],
        observations=observations(lab),
        signed_off=False,
        movie_sha256=None,
    )
    return {**doc, "id": digest(doc)}


def validate(note, scope):
    check(
        scope["signed_off"] is False
        and scope["movie_sha256"] is None
        and scope["pending"] == GAPS
        and scope["schema"] == SCHEMA,
        "本工具仅供计划意见",
    )
    check(
        type(note) is dict
        and set(note)
        == {
            "schema",
            "packet",
            "role",
            "reviewer",
            "decision",
            "topic",
            "notes",
            "frames",
            "signed_off",
        }
        and note["schema"] == NOTE
        and note["signed_off"] is False,
        "意见单字段或状态错误",
    )
    role = note["role"]
    check(
        type(role) is str
        and role in TOPICS
        and note["topic"] in TOPICS[role][1:]
        and note["decision"] in ("hold", "revise"),
        "职责或意见类型错误",
    )
    review = {
        k: note[k]
        for k in ("role", "reviewer", "packet", "decision", "frames", "notes")
    }
    # Share the existing validation contract for the three signing roles only.
    if role in ROLES:
        role_review(
            review,
            {"id": scope["id"], "frame_count": LENGTH, "pending": list(GAPS.values())},
            role,
        )
    else:
        from frametrace.cg_gate import CODE

        check(
            note["packet"] == scope["id"]
            and type(note["reviewer"]) is str
            and CODE.fullmatch(note["reviewer"])
            and type(note["notes"]) is str
            and 0 < len(note["notes"].strip()) <= 3000,
            "错版或意见缺失",
        )
        check(
            type(note["frames"]) is list
            and len(note["frames"]) <= LENGTH
            and all(
                type(row) is dict
                and set(row) == {"frame", "note"}
                and type(row["note"]) is str
                and type(row["frame"]) is int
                and 1 <= row["frame"] <= LENGTH
                and 0 < len(row["note"].strip()) <= 240
                for row in note["frames"]
            ),
            "帧号或说明不符",
        )
    check(
        len({row["frame"] for row in note["frames"]}) == len(note["frames"]), "重复帧"
    )
    return role


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2).encode()


def files(doc):
    payload = json.dumps(doc, ensure_ascii=True, allow_nan=False).replace(
        "<", r"\u003c"
    )
    lines = [
        "# 计划待补清单",
        "",
        f"计划摘要 `{doc['plan_sha256']}`",
        f"队列记录时间 {doc['queue_updated_utc']}，当时已核对 {doc['verified_at_snapshot']}/{LENGTH} 帧。未绑定成片。",
        "",
    ]
    lines.extend(f"- [ ] {TOPICS[k][0]} · {v}" for k, v in GAPS.items())
    lines.extend(
        [
            "",
            "## 关联资料快照",
            "",
            *(
                f"- {item['fact']} `{item['sha256']}`"
                for item in doc["observations"].values()
            ),
            "",
            "本页只收集待补或修订意见。独立验收须在全片取证后另建正式复核包，意见不能转换为回执。",
        ]
    )
    return {
        "scope.json": encode(doc),
        "pending.md": "\n".join(lines).encode(),
        "index.html": PAGE.replace("__DATA__", payload).encode(),
    }


def build(plan, out, lab=None):
    obj = snapshot(plan, lab)
    data = files(obj)
    out.mkdir(mode=0o700)
    for name, raw in data.items():
        with (out / name).open("xb") as f:
            f.write(raw)
    return obj["id"]


def verify(plan, out, note=None, *, lab=None):
    obj = load_strict(out / "scope.json")
    check(
        obj["id"] == digest({k: v for k, v in obj.items() if k != "id"})
        and all(obj[k] == v for k, v in baseline(plan).items())
        and obj["pending"] == GAPS
        and obj["schema"] == SCHEMA
        and obj["topics"] == {k: list(v) for k, v in TOPICS.items()}
        and obj["cuts"] == [f - 1 for f in CUTS[1:]]
        and type(obj["verified_at_snapshot"]) is int
        and obj["verified_at_snapshot"]
        in {0, *[b for _, b in load_strict(plan)["ranges"]]}
        and obj["movie_sha256"] is None
        and obj["signed_off"] is False,
        "计划或意见包发生变化",
    )
    if lab is not None:
        check(
            observations(lab) == obj["observations"], "相关预检资料已变更，请另建意见包"
        )
    for name, raw in files(obj).items():
        path = out / name
        check(
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size == len(raw)
            and path.read_bytes() == raw,
            "资料变化",
        )
    return {
        "id": obj["id"],
        "comment_role": validate(load_strict(note), obj) if note else None,
        "signed_off": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["build", "verify"])
    p.add_argument("plan", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--lab", type=Path)
    p.add_argument("--note", type=Path)
    a = p.parse_args()
    try:
        root = checked_volume()
        check(
            not a.out.is_symlink()
            and (
                not root
                or a.out.parent.resolve(strict=True).is_relative_to(root / "projects")
            ),
            "请使用项目盘",
        )
        if a.action == "build":
            check(not a.note, "新建不接受意见")
            print(build(a.plan, a.out, a.lab))
        else:
            print(json.dumps(verify(a.plan, a.out, a.note, lab=a.lab)))
    except (
        OSError,
        KeyError,
        AttributeError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
    ) as exc:
        p.exit(2, f"交接资料校验失败 · {type(exc).__name__}\n")


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>镜证 · 计划预审</title>
<style>
*{box-sizing:border-box}body{background:#101318;color:#e7edf4;font:15px/1.65 system-ui;margin:0;font-variant-numeric:tabular-nums}main{max-width:1130px;margin:auto;padding:30px 24px}
header,nav,.line{display:flex;gap:12px;align-items:center;flex-wrap:wrap}header{justify-content:space-between}header strong{letter-spacing:.08em}
h1{font-size:clamp(24px,4vw,34px);margin:20px 0 0}h2{font-size:18px;margin:0 0 9px}p{margin:8px 0 14px}p,small,li,summary{color:#bdc7d6}small{font-size:13px}a,time,#clock,header strong{color:#80dfcd}a{text-underline-offset:4px}span.tag{color:#ffd293;background:#38291b;border-radius:6px;padding:4px 10px}
nav{gap:5px;margin:24px 0 14px}button,select,textarea,input{font:inherit;color:inherit;border:1px solid #405063;background:#11161d;border-radius:7px;min-height:42px;padding:8px 12px;max-width:100%}
button,select,summary{cursor:pointer}button:hover{background:#243444}button[aria-pressed=true]{background:#1c413d;color:#a8f1de;border-color:#55bca5}button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible,a:focus-visible{outline:3px solid #a5dfff;outline-offset:3px}
.grid{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:16px;align-items:start}
article,aside{border:1px solid #2d3848;background:#1a2029;border-radius:13px;padding:21px;min-width:0}.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}label{display:block;color:#dce6f2;margin-bottom:12px}input,select,textarea{display:block;width:100%;margin-top:5px}textarea{min-height:104px;resize:vertical}.line label{margin:0}.line input{width:114px}#clock{font:16px ui-monospace,monospace}
#cuts{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}#cuts button{min-height:37px;font-size:13px;padding:5px 10px}#mark{flex:1;min-width:155px;margin:0}#marks{margin:12px 0 0;padding:0;list-style:none}#marks li{display:flex;gap:8px;align-items:center;margin:7px 0}#marks li span{flex:1;overflow-wrap:anywhere}
hr{border:none;border-top:1px solid #344151;margin:18px 0}#export{background:#8ee2cc;border-color:#8ee2cc;color:#0b2a27;font-weight:650}#export:hover{background:#acf4e1}
#message{color:#ffda9c;min-height:25px;margin-bottom:0}ul{padding-left:19px}li{margin-bottom:9px}code{display:block;font:13px/1.5 ui-monospace,monospace;color:#a6bacc;overflow-wrap:anywhere;padding:8px 0}#remaining{color:#e4eaf1;border-left:3px solid #ffce86;padding-left:12px}
@media(max-width:800px){.grid{grid-template-columns:1fr}main{padding:20px 14px}}@media(max-width:530px){.pair{grid-template-columns:1fr;gap:0}article,aside{padding:16px}nav button{padding:8px 10px}#mark{flex-basis:100%}}
</style></head>
<body><main>
<header><strong>镜证　/　工业影像</strong><a href="pending.md">查看待补清单</a><span class="tag">待验计划 · 禁止签收</span></header>
<h1>全片交接预审</h1>
<p id="progress"></p>
<small>仅关联渲染计划，未绑定影片。帧号用于指定复查位置。每位审阅人单独导出意见，关页后草稿清空。</small>
<nav id="roles" aria-label="审阅职责"></nav>
<div class="grid">
<article>
<h2 id="heading"></h2>
<p id="remaining"></p>
<div class="pair"><label>审阅人代号<input id="reviewer" maxlength="64" placeholder="字母、数字或 . _ -" autocomplete="off" spellcheck="false"></label>
<label>建议<select id="decision"><option value="hold">暂缓，待补证据</option><option value="revise">需要修订</option></select></label></div>
<label>审阅主题<select id="topic"></select></label>
<label>具体意见<textarea id="notes" maxlength="3000" placeholder="写明发现、依据和需要补充的资料，避免填写私人信息"></textarea></label>
<hr><h2>计划帧定位</h2>
<div class="line"><label>帧号 1–1440<input id="frame" type="number" step="1" min="1" max="1440"></label><div><div id="clock"></div><small id="shot"></small></div></div>
<div id="cuts" aria-label="定位各镜末帧"></div>
<div class="line"><input id="mark" maxlength="240" placeholder="该帧需要核查什么？" aria-label="帧意见"><button id="add">添加标记</button></div>
<ul id="marks"></ul><hr>
<div class="line"><button id="export">导出意见 JSON</button><small>仅存本机 · 无签署效力</small></div>
<p id="message" role="status"></p>
</article>
<aside>
<h2>待补证据</h2><ul id="gaps"></ul>
<hr><h2>资料快照</h2><ul id="materials"></ul>
<details><summary>核对作业与文件摘要</summary><div id="hashes"></div></details>
<hr><small>完成精渲、纠错及交付件复核后，需另建正式审片包。调色与声音为专项意见，导演、工业专家和客户仍须分别独立核签。</small>
</aside></div></main>
<script>
"use strict";
const pack=__DATA__, $=id=>document.getElementById(id), make=(tag,text)=>{const e=document.createElement(tag); e.textContent=text;return e};
const drafts={},fields=["reviewer","decision","topic","notes","frame","mark"],pad=n=>String(n).padStart(2,"0");
let role="";
function message(msg){$("message").textContent=msg}
function save(){
 if(role)for(const id of fields)drafts[role][id]=$(id).value;
}
function locate(){
 const f=Number($("frame").value)-1;
 if(!Number.isInteger(f)||f<0||f>=pack.total){$("clock").textContent="帧号越界";$("shot").textContent="";return false}
 const seconds=Math.floor(f/pack.fps);
 $("clock").textContent="00:"+pad(Math.floor(seconds/60))+":"+pad(seconds%60)+":"+pad(f%pack.fps);
 $("shot").textContent="镜头 "+pad(1+Math.floor(f/240))+" · "+(f>=pack.verified_at_snapshot?"快照未覆盖":"队列已有记录，待看片");
 return true
}
function render(){
 const list=$("marks"); list.replaceChildren();
 for(const row of drafts[role].frames){
  const li=make("li",""),jump=make("button","F"+row.frame),remove=make("button","删除");
  jump.onclick=()=>{$("frame").value=row.frame;locate()};
  remove.setAttribute("aria-label","删除帧 "+row.frame+" 的意见");
  remove.onclick=()=>{drafts[role].frames=drafts[role].frames.filter(m=>m!==row);render();message("已删除第 "+row.frame+" 帧标记")};
  li.append(jump,make("span",row.note),remove);list.append(li)
 }
}
function choose(key){
 save();role=key; const [title,...topics]=pack.topics[key];
 drafts[key]??={reviewer:"",decision:"hold",topic:topics[0],notes:"",frame:pack.cuts[0],mark:"",frames:[]};
 for(const b of $("roles").children)b.setAttribute("aria-pressed",b.dataset.role===key);
 $("heading").textContent=title+"意见";$("remaining").textContent=pack.pending[key];
 $("topic").replaceChildren(...topics.map(t=>new Option(t,t)));
 for(const id of fields)$(id).value=drafts[key][id];
 message("");locate();render()
}
for(const key in pack.topics){
 const b=make("button",pack.topics[key][0]);b.dataset.role=key;b.onclick=()=>choose(key);$("roles").append(b);
 $("gaps").append(make("li",b.textContent+" · "+pack.pending[key]))
}
function hash(title,value){$("hashes").append(make("small",title),make("code",value))}
hash("作业",pack.job);hash("计划",pack.plan_sha256);hash("意见包",pack.id);
for(const item of Object.values(pack.observations)){$("materials").append(make("li",item.fact));hash(item.fact,item.sha256)}
if(!$("materials").children.length)$("materials").append(make("li","无附加资料"));
$("progress").textContent="60 秒 · "+pack.fps+" fps · 队列快照 "+pack.verified_at_snapshot+"/"+pack.total+" 帧 · "+new Date(pack.queue_updated_utc).toLocaleString("zh-CN",{hour12:false});
for(const f of pack.cuts){const b=make("button","F"+f+" / "+(f+1));b.onclick=()=>{$("frame").value=f;locate()};$("cuts").append(b)}
$("frame").oninput=locate;
$("add").onclick=()=>{
 const frame=Number($("frame").value),note=$("mark").value.trim(),rows=drafts[role].frames;
 if(!locate()||!note)return message("请输入有效帧号和非空帧说明。");
 if(rows.some(row=>row.frame===frame))return message("该帧已有标记，请先删除旧标记。");
 rows.push({frame,note});rows.sort((a,b)=>a.frame-b.frame);$("mark").value="";render();message("已记下第 "+frame+" 帧。")
};
$("export").onclick=()=>{
 save();const {reviewer,decision,topic,notes,frames,mark}=drafts[role];
 if(!/^[a-zA-Z0-9_.-]{1,64}$/.test(reviewer)||!notes.trim())return message("请填写有效代号和具体意见。");
 if(mark.trim())return message("请先添加帧标记或清空帧意见。");
 if(!["hold","revise"].includes(decision)||!pack.topics[role].slice(1).includes(topic))return message("禁止签收或跨职责提交。");
 const result={schema:"ft.handoff.comment.1",packet:pack.id,role,reviewer,decision,topic,notes,frames,signed_off:false};
 const a=document.createElement("a");
 a.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));
 a.download="comment-"+role+"-"+pack.id.slice(0,10)+".json";document.body.append(a);a.click();a.remove();
 setTimeout(()=>URL.revokeObjectURL(a.href),30000);message("已请求下载 "+frames.length+" 条帧标记及总体意见，请核对本地文件。")
};
choose("director");
</script></body></html>"""


if __name__ == "__main__":
    main()

"""Offline, observer-operated C12 timing sheet. No remote calls or automatic approvals."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

from frametrace import blend_bundle as bundle
from frametrace.blend_bundle import MIB, digest, encode
from frametrace.blend_takeover import (
    check_scene,
    compare,
    validate_label,
)
from frametrace.blend_texture import check_receipt
from frametrace.blend_texture import plan as plan_surface
from frametrace.production import need
from tools.reopen_blend import load

SCHEMA = "frametrace.c12/1"
MAX_EVIDENCE = 128 * MIB
STAGES = ("rebuild", "derive")
STATES = ("work", "wait", "pause")


def decode(raw):
    def unique(pairs):
        values = dict(pairs)
        need(len(values) == len(pairs), "记录存在重复字段")
        return values

    obj = json.loads(raw, object_pairs_hook=unique)
    need(type(obj) is dict, "记录应为对象")
    return obj


def check_package(raw, receipt, anchor):
    """Static consistency check. Never run the package or trust its own claims."""
    files, audit, _ = bundle.read(raw, anchor)
    scene = decode(files["scene.json"])
    need(
        audit["ok"]
        and receipt.get("manifest_sha256") == anchor
        and receipt.get("archive_sha256") == digest(raw)
        and receipt.get("restored") == [],
        "交接回执不完整或与工程不匹配",
    )
    check_receipt(files, receipt)
    check_scene(scene, files)
    return files


def freeze(source, receipt, brief, label, texture, baseline=None):
    origin = decode(receipt)
    files = check_package(source, origin, origin["manifest_sha256"])
    validate_label(label, files)
    need(label != origin["label"], "需要新的派生标签")
    plan_surface(files, texture)
    need(brief.decode("utf8").strip(), "请提供两组共用的任务书")
    need(baseline is None or baseline != source, "对照实物与原包不能相同")
    return {
        "schema": SCHEMA,
        "source": digest(source),
        "manifest": origin["manifest_sha256"],
        "receipt": digest(receipt),
        "brief": digest(brief),
        "label": label,
        "texture": digest(texture),
        "baseline": digest(baseline) if baseline else None,
    }


def replay(events):
    """Recompute hands-on time independently of browser counters, including failed attempts."""
    need(type(events) is list and 2 <= len(events) <= 2000, "缺少完整事件序列")
    stages = {
        key: {"work_ms": 0, "wait_ms": 0, "pause_ms": 0, "retries": 0} for key in STAGES
    }
    stage = "rebuild"
    state = "work"
    prev = 0
    for i, row in enumerate(events):
        need(type(row) is list and len(row) == 3, "无效计时事件")
        kind, elapsed, wall = row
        need(
            type(elapsed) is int
            and type(wall) is int
            and 0 <= elapsed <= 86_400_000
            and 0 < wall < 10**13,
            "时间须为毫秒整数，单次上限 24 小时",
        )
        if not i:
            need(kind == "start" and elapsed == 0, "计时须从零开始")
            origin = wall
            continue
        need(
            elapsed > prev
            and wall > events[i - 1][2]
            and abs(wall - origin - elapsed) <= 2000,
            "时间倒退、系统休眠或时钟偏差超过两秒，请保留异常记录",
        )
        current = stages[stage]
        current[state + "_ms"] += elapsed - prev
        prev = elapsed
        if kind == "abort":
            need(i == len(events) - 1, "中止后不能续写时间")
            return {"stages": stages, "complete": False, "wall_ms": elapsed}
        if state != "work":
            need(kind == "work", "等待或暂停结束后须先恢复人工计时")
            state = "work"
        elif kind in ("pause", "wait"):
            state = kind
        elif kind == "retry":
            current["retries"] += 1
        elif kind == "rebuilt" and stage == "rebuild":
            stage = "derive"
        elif kind == "derived" and stage == "derive":
            need(i == len(events) - 1, "完成后不能续写时间")
            return {
                "stages": stages,
                "complete": True,
                "wall_ms": elapsed,
                **{
                    k + "_ms": sum(s[k + "_ms"] for s in stages.values())
                    for k in STATES
                },
            }
        else:
            raise ValueError("事件顺序与复建、派生流程不一致")
    raise ValueError("计时尚未结束")


def check_chain(plan, folder):
    raw = load(folder / "handoff.zip", bundle.LIMIT)
    receipt_raw = load(folder / "receipt.json", 256 * 1024)
    need(
        digest(raw) == plan["source"] and digest(receipt_raw) == plan["receipt"],
        "原件或回执与冻结记录不同",
    )
    origin = decode(receipt_raw)
    source = check_package(raw, origin, plan["manifest"])
    opened = load(folder / "reopen" / "receipt.json", 256 * 1024)
    check_package(raw, decode(opened), plan["manifest"])
    parent = origin
    previous = source
    for name in ("label-copy", "texture-copy"):
        path = folder / name
        derivative = load(path / "handoff.zip", bundle.LIMIT)
        child = decode(load(path / "receipt.json", 256 * 1024))
        need(
            child.get("parent_manifest_sha256") == parent["manifest_sha256"]
            and child.get("source_archive_sha256") == parent["archive_sha256"]
            and child.get("label") == plan["label"],
            "核对派生标签、父清单及来源包",
        )
        files = check_package(derivative, child, child["manifest_sha256"])
        changed = {
            key
            for key in previous.keys() | files.keys()
            if previous.get(key) != files.get(key)
        }
        expected = {bundle.ROOT, "scene.json"}
        if name == "label-copy":
            compare(
                decode(source["scene.json"]), decode(files["scene.json"]), plan["label"]
            )
        else:
            expected.add("surface.png")
            before, change = plan_surface(previous, files["surface.png"])
            need(
                encode(change) == encode(child.get("texture_change"))
                and change["to_sha256"] == plan["texture"],
                "贴图更换回执与题面不一致",
            )
            compare(before, decode(files["scene.json"]), plan["label"])
        need(changed == expected, "应只修改标签或指定贴图")
        parent, previous = child, files
    return previous[bundle.ROOT], digest(opened), parent["archive_sha256"]


def verify(plan_raw, run_raw, folder):
    plan, run = decode(plan_raw), decode(run_raw)
    keys = {
        "schema",
        "plan",
        "participant",
        "device",
        "arm",
        "mode",
        "events",
        "lesson",
        "rebuilt",
    }
    need(
        set(run) == keys
        and run["schema"] == plan["schema"] == SCHEMA
        and run["plan"] == digest(plan_raw),
        "记录与冻结题面不匹配",
    )
    for field, prefix in (("participant", "P"), ("device", "D")):
        need(
            type(run[field]) is str and re.fullmatch(prefix + r"[0-9]{3}", run[field]),
            "仅限三位数字代号",
        )
    arm = run["arm"]
    need(
        arm in ("source", "baseline")
        and plan[arm]
        and run["mode"] in ("practice", "observed"),
        "没有该组冻结实物或记录类型无效",
    )
    timing = replay(run["events"])
    report = {
        **{key: run[key] for key in ("participant", "device", "mode", "arm", "plan")},
        "run_sha256": digest(run_raw),
        "start_ms": run["events"][0][2],
        "end_ms": run["events"][-1][2],
        "timing": timing,
        "independent_acceptance": False,
        "human_verified": False,
        "cross_device_verified": False,
        "state": "review" if timing["complete"] else "aborted",
    }
    if not timing["complete"]:
        need(
            run["lesson"] is None and run["rebuilt"] is None, "中止记录不能充当完成记录"
        )
        return report
    need(
        digest(load(folder / "任务书.txt", 16384)) == plan["brief"]
        and digest(load(folder / "replacement.png", 6 * MIB)) == plan["texture"],
        "任务书或贴图与冻结记录不一致",
    )
    lesson = load(folder / "lesson.zip", MAX_EVIDENCE)
    need(
        run["lesson"] == digest(lesson)
        and run["lesson"] not in (plan[arm], run["rebuilt"]),
        "请核对新课成品",
    )
    if arm == "source":
        native, opened, final = check_chain(plan, folder)
        if run["mode"] == "observed":
            receipt = load(folder / "reopen" / "receipt.json", 256 * 1024)
            stamp = decode(receipt).get("observation")
            rebuilt = next(t for kind, _, t in run["events"] if kind == "rebuilt")
            need(
                type(stamp) is dict
                and digest(receipt) == opened
                and opened != plan["receipt"]
                and stamp.get("plan") == run["plan"]
                and type(stamp.get("started_ms")) is int
                and type(stamp.get("finished_ms")) is int
                and report["start_ms"]
                <= stamp["started_ms"]
                <= stamp["finished_ms"]
                <= rebuilt,
                "需要本次计时窗口内由 01 生成的复开回执，不能使用出包回执",
            )
            report["reopen_window"] = stamp
        need(
            run["rebuilt"] == opened and run["lesson"] != final,
            "请核对首次复建回执和派生课",
        )
        items = bundle.members(lesson)
        need(
            set(items) == {bundle.ROOT, "新课.txt"}
            and items[bundle.ROOT] == native
            and len(items["新课.txt"]) <= 16384,
            "新课须包含最终工程及两行讲稿",
        )
        lines = items["新课.txt"].decode("utf8").splitlines()
        need(
            len(lines) == 2
            and plan["label"] in lines[0]
            and all(
                line.isprintable() and 0 < len(line.strip()) <= 240 for line in lines
            ),
            "请分两行填写两句新课讲稿",
        )
        report["derived_archive"] = final
    else:
        need(
            digest(load(folder / "baseline.zip", MAX_EVIDENCE)) == plan["baseline"]
            and run["rebuilt"] == digest(load(folder / "rebuild.zip", MAX_EVIDENCE))
            and run["rebuilt"] != plan[arm],
            "对照原件或复建件与记录不匹配",
        )
    report.update(lesson=run["lesson"], rebuilt=run["rebuilt"])
    return report


def paired(a, b):
    need(
        a["arm"] == "source"
        and b["arm"] == "baseline"
        and a["state"] == b["state"] == "review"
        and a["plan"] == b["plan"]
        and a["mode"] == b["mode"] == "observed"
        and a["participant"] != b["participant"]
        and a["device"] == b["device"]
        and (a["end_ms"] <= b["start_ms"] or b["end_ms"] <= a["start_ms"])
        and a["lesson"] != b["lesson"],
        "需同题同设备两名不同接手人的首次现场记录。练习、中止和重复成品不做对比。",
    )
    base = b["timing"]["work_ms"]
    return {
        "source": a,
        "baseline": b,
        "observed_saving_pct": round(100 * (base - a["timing"]["work_ms"]) / base, 3),
        "independent_acceptance": False,
        "state": "review",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    p = sub.add_parser("freeze", help="按同一任务书生成离线计时页")
    for key in ("source", "receipt", "texture", "brief", "baseline", "out"):
        p.add_argument("--" + key, required=key != "baseline", type=Path)
    p.add_argument("--label", required=True)
    p = sub.add_parser("verify", help="从原始事件复算并回读本地证据")
    for key in ("plan", "run", "folder", "control-run", "control-folder"):
        p.add_argument("--" + key, required=not key.startswith("control"), type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "freeze":
            brief = load(args.brief, 16384)
            plan = freeze(
                load(args.source, bundle.LIMIT),
                load(args.receipt, 256 * 1024),
                brief,
                args.label,
                load(args.texture, 6 * MIB),
                load(args.baseline, MAX_EVIDENCE) if args.baseline else None,
            )
            raw = encode(plan)
            page = render(plan, brief.decode("utf8"))
            args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = args.out / "接手计时.html"
            need(not path.exists() and not path.is_symlink(), "请在新目录生成计时页")
            for name, data in (("plan.json", raw), ("接手计时.html", page.encode())):
                with (args.out / name).open("xb") as stream:
                    stream.write(data)
            result = {"plan_sha256": digest(raw), "page_sha256": digest(page.encode())}
        else:
            need(
                bool(args.control_folder) == bool(args.control_run),
                "请同时提供对照计时和证据目录",
            )
            plan = load(args.plan, 64 * 1024)
            result = verify(plan, load(args.run, 256 * 1024), args.folder)
            if args.control_run:
                result = paired(
                    result,
                    verify(
                        plan, load(args.control_run, 256 * 1024), args.control_folder
                    ),
                )
        print(encode(result).decode())
        return 0
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RecursionError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "文件无效、已存在或不可用。请检查原件、记录和目录。",
            file=sys.stderr,
        )
        return 1


def render(plan, brief):
    # The task and label are text nodes. Never embed user text as code.
    return (
        PAGE.replace("{{hash}}", digest(encode(plan)))
        .replace("{{source}}", plan["source"])
        .replace("{{baseline}}", plan["baseline"] or "")
        .replace("{{disabled}}", "" if plan["baseline"] else "disabled")
        .replace(
            "{{status}}",
            "对照已冻结，须独立复核同题性。"
            if plan["baseline"]
            else "尚无对照实物。只记录单次耗时，不计算节省比例。",
        )
        .replace("{{brief}}", html.escape(brief))
    )


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>接手计时 · 镜证</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#eff3f6;color:#1b2c40;font:16px/1.58 system-ui,sans-serif}
main{width:min(760px,94vw);margin:28px auto;padding-bottom:24px}
section,details{background:white;border:1px solid #cfd8e0;padding:clamp(15px,3vw,26px);border-radius:14px;margin-top:14px}
h1{font-size:29px;letter-spacing:-.03em;margin:5px 0}h2{font-size:19px;margin:0 0 10px}
summary,button{cursor:pointer;font-weight:600}small,p{color:#445770}p{margin:6px 0}
code{overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
label{display:block;margin-bottom:8px}input,select,button{font:inherit;max-width:100%;border:1px solid #8191a3;background:white;color:#15273e;padding:8px 12px;border-radius:8px}
select,input:not([type=checkbox]){display:block;width:100%;margin-top:5px;min-width:0}
input[type=checkbox]{width:18px;height:18px;vertical-align:middle}
.row{display:grid;gap:12px;grid-template-columns:repeat(2,minmax(0,1fr))}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}
.primary{border-color:#044e53;background:#075f60;color:white}#abort{color:#932b2b}
button:disabled{opacity:.52;cursor:default}button:hover:enabled{box-shadow:0 0 0 2px #69b7af}
:focus-visible{outline:3px solid #005fcc;outline-offset:3px}#error{color:#942921;font-weight:650}
#elapsed{font-size:clamp(32px,6vw,50px);font-weight:600;line-height:1.25;font-variant-numeric:tabular-nums;color:#075f60}
#summary{font-variant-numeric:tabular-nums}#step{font-size:18px;font-weight:600;color:#075f60}
@media(max-width:540px){.row{grid-template-columns:1fr;gap:0}}
</style>
<main><small>镜证　/　原生工程交接　·　C12</small>
<h1>首次复建与新课派生</h1>
<p>{{status}}</p>
<details open><summary>两步任务与计时规则</summary>
<pre>{{brief}}</pre>
<p>读完任务书再开始。按顺序完成两步，失败时计入人工时间并点「记录重试」。纯机器运行点「等待机器」，离席点「暂停」，回来先点「恢复人工」。等待期间若继续操作，请切回人工。完成后再选文件，不计整理证据的时间。</p>
<p>请保持页面开启，避免系统睡眠。无法继续时点「中止并留档」。页面不联网，不记录真实姓名、路径或机器序列号。</p>
</details>
<section id="setup">
<h2>开始前核对</h2>
<div class="row"><label>接手人代号（如 P001）<input id="person" placeholder="P001" autocomplete="off" maxlength="4"></label>
<label>设备代号（如 D001）<input id="machine" placeholder="D001" autocomplete="off" maxlength="4"></label>
<label>类型<select id="mode"><option value="practice">练习 · 排除比较</option><option value="observed">真人首次接手 · 待复核</option></select></label>
<label>组别<select id="arm"><option value="source">镜证</option><option value="baseline" {{disabled}}>对照</option></select></label></div>
<label>选择原始交接包 <span id="srcName">handoff.zip</span><input type="file" id="sourceFile" accept=".zip"></label>
<label><input id="confirm" type="checkbox"> 已核对题面、代号和内部使用授权。若选择真人，确认本人首次实际操作。</label>
<button id="start" class="primary">核对原件并开始</button>
</section>
<section id="timer" hidden>
<h2 id="headline" tabindex="-1">正在计时</h2>
<div id="elapsed"></div><div id="summary"></div>
<p id="step" role="status"></p>
<div id="active">
<div class="actions"><button id="advance" class="primary"></button><button id="wait">等待机器</button><button id="pause">暂停</button><button id="work">恢复人工</button></div>
<div class="actions"><button id="retry">记录重试</button><button id="abort">中止并留档</button></div>
</div></section>
<section id="finish" hidden><h2 id="savedTitle" tabindex="-1">保存计时记录</h2>
<div id="outputs"><p>请选择刚生成的两项证据。文件只在本地计算摘要。</p>
<label id="rt">① <span id="openedName">reopen 文件夹中的 receipt.json</span><input type="file" id="opened"></label>
<label>② 新课成品 lesson.zip<input type="file" id="lesson" accept=".zip"></label></div>
<button id="save" class="primary">下载 run.json</button>
<p>将下载的 run.json 与原件、回执和成品一起保留在本次目录，交由独立人员核验。计时记录不能单独证明跨设备、真人身份或讲解质量。</p>
</section>
<p role="alert" id="error"></p>
<details><summary>核验本次任务</summary><p>题面 SHA-256</p><code>{{hash}}</code><p>镜证原件 SHA-256</p><code>{{source}}</code></details>
</main>
<script>
"use strict";
const el=id=>document.getElementById(id);
const statusName={work:"人工操作",wait:"等待机器",pause:"暂停"};
const sources={source:"{{source}}",baseline:"{{baseline}}"};
let t0,t1,log,stage,state,ended,clock,totals,attempts;
function elapsed(){return Math.round(performance.now()-t0)}
function duration(n){return String(Math.floor(n/3600000)).padStart(2,"0")+":"+String(Math.floor(n/60000)%60).padStart(2,"0")+":"+String(Math.floor(n/1000)%60).padStart(2,"0")}
function paint(){
 const now=ended?t1:elapsed(), counts={...totals};
 counts[state]+=now-t1;
 el("elapsed").textContent=duration(now);
 el("summary").textContent="人工 "+duration(counts.work)+"　等待 "+duration(counts.wait)+"　暂停 "+duration(counts.pause)+"　重试 "+attempts+" 次";
}
function show(){
 paint();
 el("step").textContent=ended?(ended==="abort"?"已中止，请保留原始记录。":"两项操作已记录，待复核。"):statusName[state]+" · "+(stage===1?"第一步　复建八机位工程":"第二步　改标签、换贴图并派生新课");
 for (const id of ["advance","wait","pause","retry"]) el(id).hidden=state!=="work";
 el("work").hidden=state==="work";
 el("advance").textContent=stage===1?"首次复建成功，开始派生":"新课打包成功，停止计时";
}
function record(kind){
 if(!log||ended)return;
 const now=elapsed(), wall=Date.now();
 if(now<=t1||wall<=log.events[log.events.length-1][2]){el("error").textContent="时钟异常，请检查后重试。";return}
 log.events.push([kind,now,wall]);totals[state]+=now-t1;t1=now;
 if(kind==="retry")attempts++;
 else if(kind==="rebuilt")stage=2;
 else if(kind==="abort"||kind==="derived"){
  clearInterval(clock);ended=kind;el("active").hidden=true;
  el("headline").textContent="总耗时"; el("finish").hidden=false;
  el("outputs").hidden=kind==="abort";el("savedTitle").focus();
 } else state=kind;
 show();
 if(Math.abs(wall-log.events[0][2]-now)>2000)el("error").textContent="系统时钟偏差，请留档并单独复核。";
}
async function fileHash(id){
 const f=el(id).files[0];
 if(!f||!f.size||f.size>134217728)throw Error("请选择相应文件，大小应在 128 MiB 以内。");
 if(!window.crypto?.subtle)throw Error("此浏览器不支持本地摘要，请在新版浏览器打开。");
 const data=await crypto.subtle.digest("SHA-256",await f.arrayBuffer());
 return [...new Uint8Array(data)].map(n=>n.toString(16).padStart(2,"0")).join("");
}
el("arm").onchange=()=>{
 el("sourceFile").value="";
 el("srcName").textContent=el("arm").value==="source"?"handoff.zip":"baseline.zip";
};
el("start").onclick=async()=>{
 el("error").textContent="";el("start").disabled=true;
 try{
 const participant=el("person").value,device=el("machine").value,arm=el("arm").value,mode=el("mode").value;
 if(!/^P[0-9]{3}$/.test(participant)||!/^D[0-9]{3}$/.test(device))throw Error("请输入 P 和 D 开头的三位数字代号。");
 if(!el("confirm").checked)throw Error("请先核对题面、代号和使用授权。");
 if(await fileHash("sourceFile")!==sources[arm])throw Error("交接包与冻结任务不符，请重新选择。");
 el("setup").hidden=true;el("timer").hidden=false;
 el("openedName").textContent=arm==="source"?"reopen 文件夹中的 receipt.json":"对照复建件 rebuild.zip";
 t0=performance.now();t1=0;state="work";stage=1;attempts=0;totals={work:0,wait:0,pause:0};
 log={schema:"frametrace.c12/1",plan:"{{hash}}",participant,device,arm,mode,events:[["start",0,Date.now()]],lesson:null,rebuilt:null};
 clock=setInterval(paint,250);show();el("headline").focus();
 }catch(e){el("error").textContent=e.message;el("start").disabled=false}
};
for(const id of ["wait","pause","work","retry","abort"])el(id).onclick=()=>record(id);
el("advance").onclick=()=>record(stage===1?"rebuilt":"derived");
el("save").onclick=async()=>{
 el("error").textContent="";
 try{
 if(ended==="derived"){
  log.rebuilt=await fileHash("opened");log.lesson=await fileHash("lesson");
  if(log.rebuilt===log.lesson||log.lesson===sources[log.arm])throw Error("请分别选择复建凭证和新课成品。");
 }
 const link=document.createElement("a");
 link.href=URL.createObjectURL(new Blob([JSON.stringify(log,null,2)],{type:"application/json"}));
 link.download="run.json";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
 el("save").textContent="再次下载 run.json";
 }catch(e){el("error").textContent=e.message}
};
</script></html>"""


if __name__ == "__main__":
    sys.exit(main())

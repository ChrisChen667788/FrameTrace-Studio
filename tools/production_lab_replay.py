"""Build a local-only evidence book from the bundled examples; never read user projects."""

from __future__ import annotations

import argparse
import json
import sys
from html import escape
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frametrace.production_lab.__main__ import package, verify
from frametrace.production_lab.core import GROUPS, registry, revision

STYLE = """
*{box-sizing:border-box}body{background:#10151d;color:#e6edf5;margin:0;font:15px/1.65 -apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif}
main{max-width:1120px;padding:36px 24px 80px;margin:auto}h1{font-size:clamp(23px,4vw,38px);letter-spacing:.02em;margin:.3em 0}
header small, b{color:#84dfce}p{margin:6px 0 14px}header p,article small{color:#bdcadb}
nav{display:flex;flex-wrap:wrap;gap:10px;align-items:center;position:sticky;top:0;background:#10151dfa;padding:14px 0;z-index:1}
input,select{border-radius:7px;padding:10px;border:1px solid #46566d;background:#182230;color:inherit;font:inherit;max-width:100%}input{flex:1}
a{color:#8ccafa;text-underline-offset:.23em}a:hover{color:#b8fff5}article{border:1px solid #334253;background:#18212c;border-radius:10px;margin:10px 0;padding:17px 22px;overflow-wrap:anywhere}
article:hover{border-color:#4d6885}h2{margin:0;font-size:18px}summary{cursor:pointer;color:#c1cedc}details{margin-top:10px}details p{margin:6px 0}div{display:flex;flex-wrap:wrap;gap:6px 20px}
code{color:#9aacbf;font-size:13px}input:focus-visible,select:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid #7edac5;outline-offset:3px}
@media(max-width:640px){main{padding:20px 12px}article{padding:14px}nav{gap:6px}input{min-width:100%}select{flex:1}}
"""
SCRIPT = """
const q=document.querySelector('input'),g=document.querySelector('select'),n=document.querySelector('output')
function filter(){
 const words=q.value.toLowerCase().normalize('NFKC').trim().split(/\\s+/)
 let total=0
 for(const card of document.querySelectorAll('article')){
 const body=card.textContent.toLowerCase().normalize('NFKC')
 card.hidden=!!(g.value&&g.value!==card.dataset.group)||!words.every(w=>body.includes(w))
 if(!card.hidden)total++
 }
 n.textContent=total?'显示 '+total+' 项':'没有匹配项，请更换条件'
}
q.oninput=g.onchange=filter
filter()
"""


def card(item, report, recorded):
    desc = item.describe()
    step = item.step
    group = escape(desc["group"])
    files = [f["name"] for f in report["files"]]
    labels = {"input.json": "输入", "result.json": "完整结果", "manifest.json": "清单"}
    links = "".join(
        f'<a href="cases/{step}/{name}">{escape(labels.get(name, name))}</a>'
        for name in [*labels, *files]
    )
    warnings = "".join(f"<p>提醒　{escape(text)}</p>" for text in report["warnings"])
    return f"""<article data-group="{group}" id="n{step}">
<small>#{step}　·　{escape(desc["target"])}　/　{group}</small>
<h2>{escape(item.title)}</h2>
<p>{escape(report["summary"])}</p>
<div>{links}</div>
<details><summary>查看操作、验收条件和反例</summary>
<p>任务　{escape(item.goal)}</p><p>核对　{escape(item.acceptance)}</p>
<p>反例　{escape(item.negative)}</p>{warnings}
<code>manifest SHA-256　{recorded["manifest_sha256"]}</code>
</details></article>"""


def build(folder):
    rows, cards = [], []
    ordered = registry()
    folder.mkdir(mode=0o700, exist_ok=False)
    (folder / "cases").mkdir()
    for step, item in ordered.items():
        target = folder / "cases" / str(step)
        run = package(item, item.example, target)
        checked = verify(target, run["manifest_sha256"])
        if checked["step"] != step or not checked["catalog_matches"]:
            raise ValueError("回读来源不同")
        report = json.loads((target / "result.json").read_bytes())
        rows.append({**run, **checked})
        cards.append(card(item, report, run))
    count = sum(r["artifacts"] for r in rows)
    file_jobs = sum(r["artifacts"] > 0 for r in rows)
    result = {
        "catalog": revision(),
        "targets": len(rows),
        "attachments": count,
        "with_files": file_jobs,
        "verified_files": sum(r["files_verified"] for r in rows),
        "independent_acceptance": False,
    }
    (folder / "inventory.json").write_text(
        json.dumps({**result, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    groups = "".join(f"<option>{escape(g)}</option>" for g in GROUPS)
    html = f"""<!doctype html><html lang="zh-Hans"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'">
<title>镜证 · 制作样例与复核</title><style>{STYLE}</style><main>
<header><small>FRAMETRACE　/　本机样例复核</small><h1>工业资产、技术视频与交付</h1>
<p><b>{len(rows)} 项</b> 已执行并复开。{file_jobs} 项生成 {count} 份附件，其余 {len(rows) - file_jobs} 项给出结构化结果。</p>
<p>仅使用内置示例。计划版本待独立验收，不作为客户、制造或上线凭据。<a href="inventory.json">查看总清单</a></p></header>
<nav><input type="search" placeholder="输入编号、工具或文件名" aria-label="搜索样例"><select aria-label="工序"><option value="">全部工序</option>{groups}</select><output aria-live="polite"></output></nav>
{"".join(cards)}</main><script>{SCRIPT}</script></html>"""
    # Index appears only after every case has survived the independent file read.
    (folder / "index.html").write_text(html, encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="指定新的本机目录")
    try:
        print(json.dumps(build(parser.parse_args().out), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))

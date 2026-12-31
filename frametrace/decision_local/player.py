"""Self-contained offline audition index. No automatic ballots or external requests."""

from html import escape

from .files import digest


def build(folder, report):
    seen = set()

    def player(item, selected=True):
        name = escape(item["file"])
        html = f'<audio controls preload="none" src="{name}"></audio>'
        if selected and name not in seen:
            seen.add(name)
            html += f'<select aria-label="{name}" data-name="{name}" required><option value="">待听辨</option><option value="yes">读音通过</option><option value="no">需要重配</option></select>'
        return html

    body = []
    for line in report["lines"]:
        block = [f"<section><h2>第 {line['line']} 句 · {escape(line['locale'])}</h2>"]
        block.append(
            player(line)
            if "file" in line
            else "<p>读法冲突，需指定 choice 重新生成。</p>"
        )
        for part in line["terms"]:
            position = (
                f" · {part['start'] / report['rate']:.3f} 至 {part['end'] / report['rate']:.3f} 秒"
                if "start" in part
                else ""
            )
            block.append(f"<h3>{escape(part['alias'])}{position}</h3>")
            for opt in part["options"]:
                selected = opt["term"] == part["choice"]
                status = "已选" if selected else "候选"
                block.append(
                    f"<p>{status} · {escape(opt['term'])} · {escape(opt['reading'])} · {escape(opt['phonetic'])}</p>"
                )
                block.append(player(opt, selected))
        body.append("".join(block) + "</section>")
    disabled = "disabled" if report["unresolved"] else ""
    page = (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src 'self' file:">
<title>术语与整句预听</title><style>
body{font:16px/1.5 system-ui;background:#eff3f7;color:#17334d;margin:2em auto;width:min(90%,48rem)}
section{margin:1em auto;background:white;border:1px solid #d2dce5;padding:1.2em;border-radius:12px}
audio{width:min(100%,26rem);vertical-align:middle}select,input,button{font:inherit;margin:.5em;padding:.4em}
h2,h3{font-size:1.1rem}h3{border-top:1px solid #d2dce5;padding-top:1em}button{background:#17334d;color:white}
</style><h1>术语与整句预听</h1><p>逐项听辨并选择结果。重复术语只记录首次选择。若有冲突，请在原稿指定读法后重新生成。</p>
<form>"""
        + "".join(body)
        + f"""
<label>听审代号<input name="reviewer" maxlength="80" required></label>
<label>轮次<select name="round"><option>1</option><option>2</option></select></label>
<button {disabled}>下载本轮记录</button></form>
<script>
const manifest = "{digest(folder / "listen.json")}";
"""
        + """
document.querySelector("form").addEventListener("submit",event=>{
  event.preventDefault();
  const form = new FormData(event.target);
  const votes = Object.fromEntries(Array.from(document.querySelectorAll("[data-name]"), item=>[item.dataset.name,item.value==="yes"]));
  const round = Number(form.get("round"));
  const data = {manifest,round,reviewer:form.get("reviewer").trim(),votes};
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:"application/json"}));
  link.download="ballot-"+round+".json";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
});
</script></html>"""
    )
    (folder / "listen.html").write_text(page, encoding="utf-8")

"""Read-only production workshop entry & form audit. Never submit or store user inputs."""

import argparse
import json
import time
import urllib.request
from collections import Counter
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

# Only sample the failed locator after measuring it. Never retain DOM content,
# input values, URLs, or Playwright's exception message in the audit.
OPEN_STATE = """
nodes => {
  const state = {matches:nodes.length, taps:window.__entryAudit.taps};
  if (nodes.length !== 1) return state;
  const n = nodes[0], r = n.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  return {...state, disabled:n.matches(':disabled'),
    visible:r.width > 0 && r.height > 0 && getComputedStyle(n).visibility === 'visible',
    inViewport:x >= 0 && x < innerWidth && y >= 0 && y < innerHeight,
    centerHit:n.contains(document.elementFromPoint(x,y))};
}
"""

CHECK = r"""
(t) => {
  const q = (s,e=document)=>e.querySelector(s);
  const a = (s,e=document)=>Array.from(e.querySelectorAll(s));
  const out={issues:[],fields:0, controls:0, focusable:0, hit:0, capture:0, overflow:[],types:{}};
  const seen = new Set(t.alreadyChecked||[]);
  const issue = (what,n)=>out.issues.push(what+(n===undefined?'':'#'+n));
  const normalize = s=>String(s).trim().replace(/\s/g,'');
  const same = (node,text)=>node && normalize(node.textContent)===normalize(text);
  const form=q('.wswork form');
  if(!form){issue('form');return out;}
  if(!same(q('.wsconfig h3'),t.title))issue('title');
  if(!same(q('.wsconfig > p'),t.hint))issue('hint');
  if(!q('.wsid')?.textContent.startsWith(t.version))issue('version');
  if(!same(q('.wslist button[aria-pressed=true] span'),t.title))issue('selection');
  if(!q('.wsout[role=region] select[aria-label]'))issue('result-history');
  if(q('.wsRecover,.wsgo .wserr,.wswork [role=alert]'))issue('visible-error');
  if(!q('fieldset',form))issue('fieldset');
  const reachable=(el,n)=>{
    if(!el){issue('missing',n);return}
    out.controls++;
    if(el.matches(':disabled')||el.tabIndex<0){issue('disabled',n);return}
    el.scrollIntoView({behavior:'instant',block:'center',inline:'nearest'});
    el.focus({preventScroll:true});
    if(document.activeElement===el)out.focusable++;else issue('focus',n);
    const r=el.getBoundingClientRect();
    const top=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
    if(r.width>0&&r.height>0&&top&&el.contains(top))out.hit++;
    else issue('hit',n);
  };
  const seq=a('.wsParam',form);
  let j=0;
  t.fields.forEach((f,i)=>{
    if(['v513','v514'].includes(t.id)&&f.key==='events'){
      const ctl=q('.tl8-capture .tl8-begin',form);
      if(ctl){out.capture++;reachable(ctl,i)}else issue('capture',i);
      return;
    }
    const wrap=seq[j++];
    if(!wrap){issue('missing-field',i);return}
    if(seen.has(f.key))return;
    out.fields++;
    const inputs=a('input,select,textarea',wrap), first=inputs[0];
    if(!first){issue('empty-field',i);return}
    const label=q('.wsgrid > .wsline b,.wsfield > span,.wscheck',wrap);
    if(!label || !normalize(label.textContent).startsWith(normalize(f.label)))issue('label',i);
    const type=q('.wsgrid',wrap)?'json':(first.tagName==='INPUT'?(first.type==='checkbox'?'bool':first.type):first.tagName.toLowerCase());
    if(f.type!==type)issue('type',i);
    out.types[type]=(out.types[type]||0)+1;
    if(type==='file'&&first.accept!==(f.accept||''))issue('accept',i);
    if(type==='select'&&JSON.stringify(Array.from(first.options,x=>x.value))!==JSON.stringify(f.options.map(String)))issue('options',i);
    if(type==='number'&&['min','max','step'].some(k=>first[k]!==String(f[k]??(k==='step'?'any':''))))issue('range',i);
    for(const el of inputs){
      if(!el.labels?.length&&!el.getAttribute('aria-label'))issue('unlabelled',i);
      reachable(el,i);
    }
  });
  if(seq.length!==j)issue('count');
  if(j>=5&&q('.wsLocator select')?.options.length!==j+1)issue('quick-locator');
  if(!t.fields.length&&!q('fieldset > p',form))issue('empty-help');
  if(t.id==='v512')reachable(q('.tl8-capture .tl8-begin',form),'capture');
  if(!seen.size)reachable(q('.wsgo button[type=submit]',form),'submit');
  for(const name of ['body','.ws','.wsbody','.wsnav','.wswork','.wsconfig','.wsgo','.wsout','fieldset','.wsParam'])
    for(const el of a(name)){
      const excess=el.scrollWidth-el.clientWidth;
      if(el.clientWidth&&excess>2)out.overflow.push([name,excess]);
    }
  return out;
}
"""


def run(args):
    base = f"http://127.0.0.1:{args.port}"
    fetch = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def read(name):
        with fetch.open(base + "/api/" + name, timeout=8) as r:
            return json.load(r)

    catalog = read("studio/catalog")
    projects = read("projects")
    tools = catalog["tools"]
    assert len({t["id"] for t in tools}) == len(tools)
    out = {
        "version": catalog["version"],
        "expected": len(tools),
        "byKind": dict(Counter(t["kind"] for t in tools)),
        "width": args.width,
        "height": args.height,
        "deviceScaleFactor": args.scale,
        "touchEmulation": args.touch,
        "generalProject": args.general_project,
        "excludedChecked": 0,
        "unexpectedEntries": [],
        "blocked": 0,
        "contexts": [],
        "requestMethods": {},
        "errors": [],
        "rows": [],
    }
    args.out.mkdir(parents=True, exist_ok=True)

    def save():
        rows = out["rows"]
        out["summary"] = {
            "opened": sum("fields" in r for r in rows),
            "clean": sum(not r["issues"] and not r.get("overflow") for r in rows),
            "issues": sum(bool(r["issues"]) for r in rows),
            "overflow": sum(bool(r.get("overflow")) for r in rows),
            **{
                k: sum(r.get(k, 0) for r in rows)
                for k in ("fields", "controls", "hit", "focusable", "capture")
            },
        }
        tmp = args.out / "entry.tmp"
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2))
        tmp.replace(args.out / "entry.json")

    current = "startup"

    def record(code):
        out["errors"].append([current, code])

    def route(r):
        req = r.request
        out["requestMethods"][req.method] = out["requestMethods"].get(req.method, 0) + 1
        if req.method in ("GET", "HEAD") and req.url.startswith(base + "/"):
            r.continue_()
        else:
            out["blocked"] += 1
            r.abort()

    with sync_playwright() as pw:
        b = pw.chromium.launch(
            executable_path=args.chrome,
            args=["--no-proxy-server", "--disable-background-networking"],
        )
        out["chrome"] = b.version
        try:
            for kind in ["cad", "film"]:
                pid = next(
                    x["pid"]
                    for x in projects
                    if x["kind"] == kind and not x["archived"]
                )
                ctx = b.new_context(
                    viewport={"width": args.width, "height": args.height},
                    service_workers="block",
                    has_touch=args.touch,
                    is_mobile=args.touch,
                    device_scale_factor=args.scale,
                    accept_downloads=False,
                )
                ctx.add_init_script("localStorage.ftLast=" + json.dumps(pid))
                ctx.add_init_script("""
                    window.__entryAudit = {taps:0,submits:0};
                    document.addEventListener('touchstart',()=>window.__entryAudit.taps++,true);
                    document.addEventListener('submit',e=>{
                        window.__entryAudit.submits++;
                        e.preventDefault();
                        e.stopImmediatePropagation();
                    },true);
                """)
                ctx.route("**/*", route)
                p = ctx.new_page()
                p.on("pageerror", lambda e: record("pageerror"))
                p.on(
                    "console",
                    lambda m: record("console") if m.type == "error" else None,
                )
                p.on(
                    "response",
                    lambda r: record(r.status) if r.status >= 400 else None,
                )
                p.set_default_timeout(12000)
                p.goto(base)
                launch = (
                    p.locator(
                        ".studio-switch button:visible,.compactNav button:visible"
                    )
                    .filter(has_text="专业工坊")
                    .first
                )
                if args.touch:
                    launch.tap()
                else:
                    launch.click()
                search = p.locator(".wsnav input[type=search]")
                search.wait_for()
                p.set_default_timeout(2200)
                startup_taps = p.evaluate("window.__entryAudit.taps")
                for t in tools:
                    if t["kind"] == "all" and kind != args.general_project:
                        continue
                    if t["kind"] not in ("all", kind):
                        current = t["id"]
                        search.fill(current)
                        if (
                            p.locator(".wslist button")
                            .filter(has=p.get_by_text(t["title"], exact=True))
                            .count()
                        ):
                            out["unexpectedEntries"].append(current)
                        out["excludedChecked"] += 1
                        continue
                    current = t["id"]
                    start = time.monotonic()
                    row = {
                        "id": current,
                        "kind": t["kind"],
                        "project": kind,
                        "expected": len(t["fields"]),
                        "issues": [],
                    }
                    stage = "search"
                    try:
                        search.fill(current)
                        stage = "open"
                        match = p.locator(".wslist button").filter(
                            has=p.get_by_text(t["title"], exact=True)
                        )
                        if args.touch:
                            match.tap()
                        else:
                            match.click()
                        stage = "read"
                        p.wait_for_function(
                            """title=>document.querySelector('.wsconfig h3')?.textContent===title && document.querySelector('.wsconfig fieldset,.wsRecover')!==null""",
                            arg=t["title"],
                            polling=12,
                        )
                        if current == "x209":
                            stage = "markers-to-scale"
                            mode = p.locator(".wsconfig fieldset select").first
                            grid = p.locator(".wsconfig .wsgrid")
                            grid.wait_for(state="detached")
                            mode.select_option(index=2)
                            grid.wait_for(state="visible")
                        if current == "x204":
                            stage = "entity-to-winding"
                            source = p.locator(".wsconfig fieldset select").first
                            upload = p.locator('.wsconfig fieldset input[type="file"]')
                            upload.wait_for(state="detached")
                            source.select_option(index=2)
                            upload.wait_for(state="attached")
                        stage = "audit"
                        if current == "x209":
                            scale = [
                                f
                                for f in t["fields"]
                                if f["key"] not in {"geometry", "pixels"}
                            ]
                            row.update(p.evaluate(CHECK, dict(t, fields=scale)))
                            stage = "scale-to-six-views"
                            mode.select_option(index=4)
                            grid.wait_for(state="detached")
                            datum = [f for f in t["fields"] if f["key"] != "axes"]
                            follow = p.evaluate(CHECK, dict(t, fields=datum))
                            stage = "six-views-to-markers"
                            mode.select_option(index=0)
                            common = [
                                f for f in t["fields"] if not f.get("visibleWhen")
                            ]
                            baseline = p.evaluate(CHECK, dict(t, fields=common))
                            row["six_view_check"] = follow
                            row["marker_check"] = baseline
                            for probe in (follow, baseline):
                                row["issues"].extend(probe["issues"])
                                row["overflow"].extend(probe["overflow"])
                            # All three modes have the same core fields and submit button.
                            for key in ("fields", "controls", "hit", "focusable"):
                                row[key] += follow[key] - baseline[key]
                            row["types"] = dict(
                                Counter(row["types"])
                                + Counter(follow["types"])
                                - Counter(baseline["types"])
                            )
                        elif current == "v301":
                            mode = p.locator(".wsconfig fieldset select").first
                            visited = set()
                            reports = []
                            for idx, action in enumerate(t["fields"][0]["options"]):
                                stage = f"handoff-mode-{idx}"
                                mode.select_option(index=idx)
                                fields = [
                                    f
                                    for f in t["fields"]
                                    if "visibleWhen" not in f
                                    or action in f["visibleWhen"]["value"]
                                ]
                                probe = p.evaluate(
                                    CHECK,
                                    dict(
                                        t, fields=fields, alreadyChecked=sorted(visited)
                                    ),
                                )
                                visited.update(f["key"] for f in fields)
                                reports.append(probe)
                            mode.select_option(index=0)
                            row["handoff_modes"] = reports
                            row["types"] = dict(
                                sum((Counter(r["types"]) for r in reports), Counter())
                            )
                            for key in (
                                "fields",
                                "controls",
                                "hit",
                                "focusable",
                                "capture",
                            ):
                                row[key] = sum(r[key] for r in reports)
                            for key in ("issues", "overflow"):
                                row[key] = [issue for r in reports for issue in r[key]]
                            if len(visited) != len(t["fields"]):
                                row["issues"].append("unreachable-field")
                        else:
                            row.update(p.evaluate(CHECK, t))
                        if current == "x204":
                            stage = "winding-to-entity"
                            source.select_option(index=0)
                            upload.wait_for(state="detached")
                    except PlaywrightError as exc:
                        row["issues"].append(stage + "-" + type(exc).__name__)
                    row["elapsedMs"] = round((time.monotonic() - start) * 1000, 1)
                    if stage == "open" and row["issues"]:
                        try:
                            row["afterFailure"] = match.evaluate_all(OPEN_STATE)
                        except PlaywrightError:
                            row["afterFailure"] = {"unavailable": True}
                    out["rows"].append(row)
                    if row["issues"] or row.get("overflow"):
                        print(
                            current,
                            row["issues"][:3],
                            row.get("overflow", [])[:2],
                            flush=True,
                        )
                    if len(out["rows"]) % 12 == 0 or len(out["rows"]) == 1:
                        save()
                        print(len(out["rows"]), out["summary"], flush=True)
                observed = p.evaluate(
                    "()=>({...window.__entryAudit,width:innerWidth,height:innerHeight,scale:devicePixelRatio,points:navigator.maxTouchPoints})"
                )
                observed["project"] = kind
                observed["startupTaps"] = startup_taps
                out["contexts"].append(observed)
                if observed["submits"] or (
                    args.touch
                    and observed["taps"] - startup_taps
                    < sum(x["project"] == kind for x in out["rows"])
                ):
                    out["errors"].append([f"project:{kind}", "unexpected-input"])
                ctx.close()
        finally:
            save()
            b.close()
    print(out["summary"], len(out["errors"]), out["blocked"], flush=True)
    if (
        out["summary"]["clean"] != len(tools)
        or out["errors"]
        or out["blocked"]
        or out["unexpectedEntries"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--chrome")
    ap.add_argument("--port", type=int, default=8849)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--touch", action="store_true")
    ap.add_argument("--general-project", choices=["cad", "film"], default="cad")
    run(ap.parse_args())

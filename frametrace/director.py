"""Project-scoped draft director and art review. Import and preview never submit an order."""

import hashlib
import threading

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import desk
from .advisor import policy
from .advisor.catalog import DOMAINS, RULES, registry, validate_object
from .advisor.router import decide
from .production import need
from .projects import Project, validate_change
from .studio_ops.v102 import permission

CASES = {
    "plant": (
        "矿业",
        "滤盘的滤扇旋转跟拍",
        "八个滤扇等距排布，先标记第一块。\n逆时针旋转 45° 后停稳，再检查标记是否连续。",
    ),
    "power": (
        "电力",
        "复算净用电与购电敞口",
        "本期用电 120 MWh，其中自发自用 20 MWh，净购电需求为 100 MWh。\n合同已锁定 75 MWh，剩余购电敞口为 25 MWh。",
    ),
    "bank": (
        "金融",
        "标出客服回执和跨日状态回放",
        "申请于 23:58 受理，次日 00:01 完成。\n客服在 00:03 收到回执，收到前不能确认完成。",
    ),
    "film": (
        "大模型",
        "核对模型评测正确率和覆盖率",
        "10 道题中已判 9 道，覆盖率为 90%。\n其中答对 8 道，已判正确率约为 88.9%。",
    ),
}
GUARD = threading.RLock()
TEXT_FIELDS = ("task", "prompt", "camera", "constraints")


def require_current(store, pid, version):
    with store.tx() as db:
        desk.current(db, pid, version)
        need(
            not db.execute(
                "select 1 from desk_archive where pid=? and archived=1", (pid,)
            ).fetchone(),
            "归档项目请先恢复",
        )
    return store.root / pid / "art-review" / str(version)


def brief(store, pid, v, body):
    from .brief_evidence import anchors, compare_shot

    validate_object(body)
    need(
        set(body) <= {"task", "case", "source", "delivery", "audience", "drafts"},
        "委托中存在未知字段",
    )
    kind = body.get("delivery", "both")
    audience = body.get("audience", "general")
    need(
        kind in ("film", "asset", "both")
        and audience in ("general", "procurement", "maintenance"),
        "请选择有效交付类型和受众",
    )
    case = body.get("case")
    if case:
        need(
            isinstance(case, str)
            and case in CASES
            and not any(body.get(k) for k in ("task", "source", "drafts")),
            "示例与自有资料须分开",
        )
        _, task, source = CASES[case]
    else:
        task, source = body.get("task", ""), body.get("source", "")
    need(
        type(task) is str and type(source) is str and len(source) <= 12000,
        "请提供不超过 12000 字的材料",
    )
    _, p = store.read(pid, v)
    with store.tx() as db:
        pref = policy.read(db, pid, v)
    result = decide(task, p.kind, "" if case else p.title, pref)
    catalog = registry()

    def action(a):
        ref = catalog[a["id"]]
        return {
            "id": a["id"],
            "label": ref["title"],
            "hint": ref["hint"],
            "domain": DOMAINS[ref["domain"]],
            "basis": a["signals"],
            "required": ref["requires"],
        }

    steps = [action(a) for a in result["steps"]]
    domains = {catalog[a["id"]]["domain"] for a in steps}
    shots = []
    if result["status"] == "matched":
        for i, line in enumerate(source.splitlines(), 1):
            if not line.strip():
                continue
            need(len(line) <= 300, "每行最多 300 字，请按讲解单元换行")
            quantities = anchors(line)
            facts = [item["text"] for item in quantities]
            lead = {
                "general": "",
                "procurement": "核对采购口径。",
                "maintenance": "现场复核条件。",
            }[audience]
            shots.append(
                {
                    "line": i,
                    "quote": line,
                    "narration": lead + line.strip(),
                    "facts": facts,
                    "anchors": quantities,
                }
            )
        need(len(shots) <= 24, "每批最多 24 个讲解单元")
    drafts = body.get("drafts", {})
    need(
        isinstance(drafts, dict) and set(drafts) <= {"codex", "claude"},
        "可选对照稿仅支持 Codex 和 Claude",
    )
    changes = {}
    for provider, rows in drafts.items():
        need(
            type(rows) is list
            and len(rows) == len(shots)
            and all(type(x) is str and len(x) <= 500 for x in rows),
            f"{provider} 对照稿请提供 {len(shots)} 行，每行最多 500 字。缺稿请保留对应空行。",
        )
        changes[provider] = [compare_shot(s, line) for s, line in zip(shots, rows)]
    reason = result["reason"]
    if result["status"] == "blocked":
        state = "blocked"
    elif result["status"] != "matched":
        state = "clarify"
    elif not shots:
        state = "materials"
        reason = "请补充原文，每行一个讲解单元"
    else:
        state = "draft"
        reason = "仅本机编排，技术事实待复核"
    outputs = []
    if kind != "film":
        outputs += ["可编辑工程", "原件与声明依据", "模型与机位清单"]
    if kind != "asset":
        outputs += ["成片", "字幕", "解说分轨"]
    alternatives = [
        action(a) for a in result["options"] if a["id"] not in {x["id"] for x in steps}
    ]
    if state == "clarify":
        from .advisor.router import task_hash
        from .advisor.semantic import suggest

        blocked = set(result["excluded"]) | set(
            pref.get("avoid", {}).get(task_hash(task), [])
        )
        suggestions = [
            action({"id": x["id"], "signals": ["本机语义候选，仅供复核"]})
            for x in suggest(task)
            if x["id"] in catalog and x["id"] not in blocked
        ]
        alternatives = suggestions + [
            a for a in alternatives if a["id"] not in {c["id"] for c in suggestions}
        ]
    return dict(
        state=state,
        reason=reason,
        task=task,
        source=source,
        sample=bool(case),
        delivery=kind,
        outputs=outputs,
        domains=[{"name": DOMAINS[k], "rule": RULES[k]} for k in sorted(domains)],
        steps=steps,
        **(
            {"suggested_batches": result["suggested_batches"]}
            if "suggested_batches" in result
            else {}
        ),
        alternatives=alternatives,
        excluded=[catalog[k]["title"] for k in result["excluded"] if k in catalog],
        units=shots,
        comparisons=changes,
        sent=False,
    )


def check_rights(store, pid, sha, external=False):
    if not sha:
        return
    with store.tx() as db:
        state = permission(db, sha)
        need(state not in ("已撤回", "已过期"), "素材许可已撤回或过期")
        if external:
            own = db.execute(
                "SELECT pid FROM rights_log WHERE sha=? ORDER BY id DESC LIMIT 1",
                (sha,),
            ).fetchone()
            need(
                state == "允许展示" and own and own[0] == pid,
                "参考图须在本项目登记有效许可，并另外确认允许发送给三家服务",
            )


def mint_plan(store, pid, v, body):
    from . import art_review as art
    from .pipeline_registry import Registry

    path = require_current(store, pid, v)
    validate_object({k: body[k] for k in TEXT_FIELDS if k in body})
    registry = Registry(store.root)
    config = registry.view(pid)
    estimate = art.plan(path, body)
    check = registry.preview(
        pid,
        {
            "revision": config["revision"],
            "catalog_revision": config["catalog_revision"],
            "instruction": "，".join(body.get(k, "") for k in TEXT_FIELDS),
        },
    )
    check_rights(store, pid, estimate["referenceSha256"])
    estimate["fingerprint"] = config["fingerprint"]
    estimate["permission"] = check["art_dispatch"]
    return estimate


def dispatch(store, pid, v, body):
    from . import art_review as art
    from .enterprise8 import meter
    from .pipeline_registry import Registry

    path = require_current(store, pid, v)
    args = dict(body)
    fingerprint = args.pop("fingerprint", None)
    need(
        args.get("approved") is True and args.pop("allowSharing", False) is True,
        "请明确确认三家同题的资料范围及费用上限",
    )
    scene = {
        k: x for k, x in args.items() if k not in ("approved", "planId", "maxCents")
    }
    approved = mint_plan(store, pid, v, scene)
    need(
        approved["ready"]
        and args.get("planId") == approved["planId"]
        and type(args.get("maxCents")) is int
        and args["maxCents"] == approved["maxCents"],
        "服务、价格或场景有变化，请重新预检",
    )

    def check_send():
        require_current(store, pid, v)
        Registry(store.root).authorize_art(
            pid,
            fingerprint=fingerprint,
            approved=True,
            scope="image",
            instruction="，".join(scene.get(k, "") for k in TEXT_FIELDS),
        )
        check_rights(store, pid, approved["referenceSha256"], True)

    check_send()
    quotes = {x["id"]: x["maxCents"] for x in approved["providers"]}
    record = None

    def hold():
        nonlocal record
        check_send()
        if not args["maxCents"]:
            return {}
        limits = meter.art_limits(store, pid)
        cap, slots = limits or (args["maxCents"], 3)
        record = meter.reserve_art(
            store,
            pid,
            v,
            scene_digest=approved["contract"],
            round_no=1,
            authorization="art-" + approved["planId"][:40],
            plan_id=approved["planId"],
            quotes=quotes,
            cap=cap,
            slots=slots,
        )
        return meter.art_callbacks(store, pid, v, record["batch_id"])

    result = art.dispatch(path, args, on_new=hold, check_send=check_send)
    if record:
        released = meter.release_unsent(store, pid, v, record["batch_id"])
        return {
            **result,
            "reservation": record["batch_id"],
            "reservedCents": sum(quotes.values()) - released,
            "releasedCents": released,
        }
    return result


def mount(app, get_store):
    from . import art_review as art
    from .art_review.panel import mount as mount_panel
    from .art_review.panel import operate as panel_operation
    from .pipeline_registry import Registry

    prefix = "/api/director/{pid}/{v}"
    mount_panel(app, get_store, prefix)

    @app.get(prefix + "/catalog")
    def read_catalog(pid: str, v: int):
        store = get_store()
        require_current(store, pid, v)
        return Registry(store.root).catalog()

    @app.post(prefix + "/transfer")
    async def transfer_preview(pid: str, v: int, request: Request):
        from .pipeline_registry.transfer import MAX_ENVELOPE, preview

        need(
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            == "application/json",
            "请输入 JSON 检查单",
        )
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_ENVELOPE:
                return JSONResponse(
                    {"detail": "含附件的检查单不能超过 4 MiB"}, status_code=413
                )
            data.extend(chunk)

        def review():
            store = get_store()
            require_current(store, pid, v)
            return preview(Registry(store.root), pid, bytes(data))

        return await run_in_threadpool(review)

    @app.get(prefix + "/diagnostics")
    def download_diagnostics(pid: str, v: int):
        from .pipeline_registry.transfer import diagnostics

        store = get_store()
        require_current(store, pid, v)
        return JSONResponse(
            diagnostics(Registry(store.root).view(pid)),
            headers={
                "Content-Disposition": 'attachment; filename="frametrace-diagnostics.json"'
            },
        )

    @app.get(prefix + "/settings")
    def view(pid: str, v: int):
        store = get_store()
        require_current(store, pid, v)
        return Registry(store.root).view(pid)

    @app.post(prefix + "/preview")
    def preview(pid: str, v: int, body: dict):
        store = get_store()
        require_current(store, pid, v)
        return Registry(store.root).preview(pid, body)

    @app.put(prefix + "/settings")
    def save(pid: str, v: int, body: dict):
        with GUARD:
            store = get_store()
            require_current(store, pid, v)
            return Registry(store.root).save(pid, body)

    @app.post(prefix + "/brief")
    def plan_brief(pid: str, v: int, body: dict):
        store = get_store()
        require_current(store, pid, v)
        return brief(store, pid, v, body)

    def checked_path(store, pid, v, batch):
        path = require_current(store, pid, v)
        if "panel" in art.get_review(path, batch):
            # Recalculate the blind result and permissions before display or use.
            panel_operation(store, pid, v, "resume", {"batch": batch})
            return path
        for h in art.source_hashes(path, batch):
            check_rights(store, pid, h)
        return path

    @app.get(prefix + "/latest")
    def latest(pid: str, v: int):
        store = get_store()
        latest = art.latest(require_current(store, pid, v))
        for k in ("last", "lastWinner"):
            if latest.get(k):
                try:
                    checked_path(store, pid, v, latest[k]["batch"])
                except ValueError:
                    latest[k] = None
                    latest["restricted"] = True
        return latest

    @app.post(prefix + "/sheet")
    def local_sheet(pid: str, v: int, body: dict):
        from .art_review.sheet import prepare

        store = get_store()
        require_current(store, pid, v)
        validate_object({k: body[k] for k in TEXT_FIELDS if k in body})
        sheet = prepare(body)
        check_rights(store, pid, sheet["referenceSha256"])
        return sheet

    @app.post(prefix + "/plan")
    def plan(pid: str, v: int, body: dict):
        return mint_plan(get_store(), pid, v, body)

    @app.post(prefix + "/dispatch")
    def generate(pid: str, v: int, body: dict):
        store = get_store()
        result = dispatch(store, pid, v, body)
        checked_path(store, pid, v, result["batch"])
        return result

    @app.post(prefix + "/analyze")
    def analyze(pid: str, v: int, body: dict):
        store = get_store()
        validate_object({k: body[k] for k in TEXT_FIELDS if k in body})
        path = require_current(store, pid, v)
        for value in [
            body.get("reference"),
            *(body["images"].values() if isinstance(body.get("images"), dict) else []),
        ]:
            if value:
                check_rights(store, pid, hashlib.sha256(art_bytes(value)).hexdigest())
        return art.analyze(path, body)

    @app.post(prefix + "/select")
    def select(pid: str, v: int, body: dict):
        return art.select(checked_path(get_store(), pid, v, body.get("batch")), body)

    def selected(store, pid, v, batch):
        data = art.selected_image(checked_path(store, pid, v, batch), batch)
        check_rights(store, pid, hashlib.sha256(data).hexdigest())
        return data

    @app.get(prefix + "/selected/{batch}")
    def download(pid: str, v: int, batch: str):
        return Response(
            selected(get_store(), pid, v, batch),
            media_type="image/png",
            headers={"Content-Disposition": 'attachment; filename="scene.png"'},
        )

    @app.post(prefix + "/apply")
    def apply(pid: str, v: int, body: dict):
        store = get_store()
        _, original = store.read(pid, v)
        need(original.kind == "film" and not original.heat, "请选择可编辑的普通影片")
        updated = original.model_copy(deep=True)
        shot = next((s for s in updated.shots if s.id == body.get("shot")), None)
        need(shot and not shot.locked, "请选择未锁定的镜头")
        need(
            shot.motion == "auto" and not shot.in_frame,
            "请先关闭分步动效或清除视频入点，原镜头设置已保留",
        )
        buf = selected(store, pid, v, body.get("batch"))
        shot.asset = hashlib.sha256(buf).hexdigest() + ".png"
        folder = store.root / pid / "assets"
        folder.mkdir(exist_ok=True, parents=True)
        target = folder / shot.asset
        if not target.exists():
            try:
                with target.open("xb") as out:
                    out.write(buf)
            except FileExistsError:
                pass
        need(
            hashlib.sha256(target.read_bytes()).hexdigest() == shot.asset[:-4],
            "已有素材摘要不符",
        )
        sources = art.selected_sources(require_current(store, pid, v), body["batch"])
        with store.tx() as db:
            db.execute(
                "create table if not exists art_sources(pid text, asset text, source text, batch text, primary key(pid,asset,source,batch))"
            )
            for source in sources:
                need(
                    permission(db, source) not in ("已撤回", "已过期"),
                    "图像来源许可更新，请重新复核",
                )
                db.execute(
                    "insert or ignore into art_sources values(?,?,?,?)",
                    (pid, shot.asset[:64], source, body["batch"]),
                )
            store.save_tx(
                db,
                pid,
                v,
                validate_change(original, Project.model_validate(updated.model_dump())),
                f"{shot.id} 采用同题评选图",
            )
        return store.view(pid)


def art_bytes(value):
    from .art_review.scene import unbox

    return unbox(value)[1]

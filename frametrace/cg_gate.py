"""Review packet, not a route for creating customer approvals."""

import base64
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .cg_render import digest, read
from .fusion import LENGTH, sha

ROLES = ("director", "industrial", "customer")
MODULES = ("optics", "physics", "exr", "voice")
CODE = re.compile("[a-zA-Z0-9_.-]{1,64}")
HASH = re.compile("[0-9a-f]{64}")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "重复字段")
    return obj


def load_strict(path):
    check(
        path.is_file()
        and not path.is_symlink()
        and 0 < path.stat().st_size <= 2 * 1024 * 1024,
        "请提供本地原件",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def stage(doc):
    check(
        type(doc) is dict
        and doc.get("signed_off") is False
        and type(doc.get("pending")) is list,
        "不能导入自签结论",
    )
    check(
        isinstance(doc.get("title"), str)
        and 0 < len(doc["title"]) < 100
        and type(doc.get("metrics")) is dict
        and 0 < len(doc["metrics"]) <= 32,
        "模块缺失",
    )
    check(
        all(
            isinstance(k, str)
            and len(k) < 100
            and type(v) in (str, float, int)
            and len(str(v)) <= 200
            for k, v in doc["metrics"].items()
        ),
        "指标越界",
    )
    check(
        all(type(v) is str and v.strip() and len(v) < 360 for v in doc["pending"]),
        "缺口格式有误",
    )
    return {k: doc[k] for k in ("title", "metrics", "pending")}


def packet(root, proof_dir, plan, native=None):
    proof = read(proof_dir / "proof.json")
    n = proof["sealed"]
    check(
        proof["schema"] == "ft.cycles.proof.1"
        and proof["signed_off"] is False
        and proof["job"] == plan["job"]
        and type(n) is int
        and 0 < n <= LENGTH
        and proof["total"] == LENGTH
        and len(proof["frames"]) == n
        and [r["frame"] for r in proof["frames"]] == list(range(1, n + 1)),
        "帧表和工程不一致",
    )
    check(
        proof["proxy"]["decoded"] == n
        and sha(proof_dir / "cycles.mp4") == proof["proxy"]["sha256"],
        "审片视频已改变",
    )
    checks = {}
    sources = {}
    for key in MODULES:
        path = root / key / "summary.json"
        doc = load_strict(path)
        checks[key] = stage(doc)
        sources[key] = digest(doc)
    native = native or []
    check(
        all(type(x["frame"]) is int and 1 < x["frame"] <= n for x in native),
        "切点超出复核范围",
    )
    issues = sorted(
        {r["frame"] for r in proof["frames"] if r["flags"]}
        | {x["frame"] for x in native if x["review"]}
    )

    check(
        len(proof["shots"]) == 6
        and [s["count"] for s in proof["shots"]]
        == [min(240, max(n - i * 240, 0)) for i in range(6)],
        "镜头统计不一致",
    )
    pending = list(
        dict.fromkeys(
            (["全片未齐"] if n != LENGTH else [])
            + (["逐帧警报待处置"] if issues else [])
            + proof["pending"]
            + [issue for doc in checks.values() for issue in doc["pending"]]
        )
    )
    scope = {
        "schema": "ft.review.v2",
        "job": proof["job"],
        "frame_count": n,
        "total": LENGTH,
        "fps": 24,
        "source_hashes": sources,
        "native": native,
        "proof": digest(proof),
        "movie": proof["proxy"]["sha256"],
    }
    scope.update(modules=checks, issues=issues, signed_off=False, pending=pending)
    return {**scope, "id": digest(scope)}


def envelope(bundle, proof):
    def canonical(doc):
        return json.dumps(doc, sort_keys=True, allow_nan=False, separators=(",", ":"))

    scope = {k: v for k, v in bundle.items() if k != "id"}
    check(
        digest(scope) == bundle["id"] and digest(proof) == scope["proof"],
        "审片对象已变化",
    )
    return {"id": bundle["id"], "scope": canonical(scope), "report": canonical(proof)}


def role_review(rev, packet, role):
    check(
        role in ROLES
        and type(rev) is dict
        and set(rev) == {"packet", "role", "reviewer", "decision", "notes", "frames"},
        "角色或字段错误",
    )
    check(
        rev["role"] == role
        and rev["packet"] == packet["id"]
        and type(rev["reviewer"]) is str
        and CODE.fullmatch(rev["reviewer"]),
        "错人或过期审片单",
    )
    check(
        rev["decision"] in ["approve", "revise", "hold"]
        and type(rev["notes"]) is str
        and 1 <= len(rev["notes"].strip()) <= 3000,
        "请给出结论与理由",
    )
    marks = rev["frames"]
    check(
        type(marks) is list
        and len(marks) <= LENGTH
        and all(
            type(x) is dict
            and set(x) == {"frame", "note"}
            and type(x["frame"]) is int
            and 1 <= x["frame"] <= packet["frame_count"]
            and type(x["note"]) is str
            and 0 < len(x["note"].strip()) <= 240
            for x in marks
        ),
        "越界帧或空意见",
    )
    check(
        rev["decision"] != "approve"
        or (not packet["pending"] and packet["frame_count"] == LENGTH),
        "缺证时只能提意见或暂缓",
    )
    return rev


def verify_reviews(packet, folder, roster):
    """Verify detached signatures over exact JSON bytes against separately provisioned keys."""
    check(set(roster) == set(ROLES), "三类审核人须预先登记")
    people = set()
    keys = set()
    accepted = {}
    absent = []
    for role in ROLES:
        item = roster[role]
        check(
            type(item) is dict
            and set(item) == {"reviewer", "key"}
            and type(item["reviewer"]) is str
            and CODE.fullmatch(item["reviewer"]),
            "审核人登记异常",
        )
        k = base64.b64decode(item["key"], validate=True)
        check(
            len(k) == 32 and k not in keys and item["reviewer"] not in people,
            "三方不可兼任",
        )
        keys.add(k)
        people.add(item["reviewer"])
        path = folder / (role + ".json")
        sig = folder / (role + ".sig")
        if not path.exists() and not sig.exists():
            absent.append(role)
            continue
        check(
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size <= 2 * 1024 * 1024
            and not sig.is_symlink()
            and sig.is_file()
            and sig.stat().st_size == 64,
            "回执或签名缺失",
        )
        raw = path.read_bytes()
        try:
            Ed25519PublicKey.from_public_bytes(k).verify(sig.read_bytes(), raw)
        except InvalidSignature as err:
            raise ValueError("原件签名不符") from err
        rev = role_review(json.loads(raw, object_pairs_hook=unique), packet, role)
        check(rev["reviewer"] == item["reviewer"], "登记身份不符")
        accepted[role] = rev["decision"]
    return {
        "id": packet["id"],
        "absent": absent,
        "decisions": accepted,
        "all_three_approved": not absent
        and not packet["pending"]
        and all(x == "approve" for x in accepted.values()),
        "signed_off": False,
        "release": "manual_only",
    }

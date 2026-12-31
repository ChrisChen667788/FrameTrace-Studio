"""Validate a preview receipt and compare declared rights. Never signs or releases media."""

from ..advisor.datafilm import check, checksum, integer
from ..pipeline_registry.catalog import ACE
from ..power_review.common import fields
from .weights import REVISION


def validate(receipt):
    fields(
        receipt,
        "schema model weight_revision request_id seconds music_sha256 music_pcm_sha256 "
        "dialogue_sha256 mix_sha256 mix_pcm_sha256 plan_sha256 independent_acceptance",
    )
    check(
        receipt["schema"] == "frametrace.score.preview/1"
        and receipt["model"] == ACE
        and receipt["weight_revision"] == REVISION
        and receipt["independent_acceptance"] is False,
        "不是本版 ACE 试听回执",
    )
    seconds = integer(receipt["seconds"], 10, 180)
    for key in (
        "request_id",
        "plan_sha256",
        "dialogue_sha256",
        "music_sha256",
        "music_pcm_sha256",
        "mix_sha256",
        "mix_pcm_sha256",
    ):
        checksum(receipt[key])
    return seconds


def rights_issues(data, permits, assets):
    """Bind the two grants to one mix and a common set of review dates."""
    fields(data, "score_receipt permits assets")
    receipt = data["score_receipt"]
    validate(receipt)
    check(
        set(assets) == {"music", "voice"} and len(permits) == 2,
        "需分别核对配乐与旁白许可",
    )
    stages = ("region", "queue", "review", "export")
    check(
        all(assets["music"][k] == assets["voice"][k] for k in stages),
        "请统一两条轨道的使用地区与核验时点",
    )
    problems = []
    recheck = {}
    for kind, label, key in (
        ("music", "配乐", "music_sha256"),
        ("voice", "旁白", "dialogue_sha256"),
    ):
        asset = fields(
            assets[kind], "id kind license region queue review export outputs"
        )
        permit = fields(
            permits[asset["license"]],
            "id kind sha256 regions revoked export track from days",
        )
        check(kind == asset["kind"] == permit["kind"], "许可与轨道种类不匹配")
        check(
            asset["region"] != "待核" and "待核" not in permit["regions"],
            "请填写项目许可地区",
        )
        check(type(permit["track"]) is bool, "请明确独立轨授权")
        outputs = asset["outputs"]
        check(
            type(outputs) is list
            and "mix" in outputs
            and set(outputs) <= {"mix", kind},
            "请指定混音，可另选对应的独立轨",
        )
        if checksum(permit["sha256"]) != receipt[key]:
            problems.append(label + "许可摘要与回执不符")
            for target in outputs:
                recheck.setdefault(target, []).append(kind)
        if kind in outputs and not permit["track"]:
            problems.append(label + "缺少独立轨许可")
            recheck[kind] = [kind]
    return problems, recheck


def manifest(data):
    """#97 checks a list of hashes, never bundles songs, credentials or a demo movie."""
    from ..decision_next import expiry
    from ..pipeline_registry.guard import digest

    fields(data, "score_rights mix_pcm_sha256")
    rights = fields(data["score_rights"], "score_receipt permits assets")
    checks = expiry(rights)
    receipt = rights["score_receipt"]
    issues = checks["issues"]
    if checksum(data["mix_pcm_sha256"]) != receipt["mix_pcm_sha256"]:
        issues.append("第 69 项回读样点与混音回执不一致")
    candidates = {}
    if not issues:
        candidates["mix"] = receipt["mix_sha256"]
        for asset in rights["assets"]:
            kind = asset["kind"]
            if kind in asset["outputs"]:
                candidates[kind] = receipt[
                    "music_sha256" if kind == "music" else "dialogue_sha256"
                ]
    return {
        "scope": "仅按申报的许可及成片回读比对音频摘要，不打包、不授予权限",
        "state": "blocked" if issues else "review",
        "issues": issues,
        "recheck": checks["recheck"],
        "declaration_sha256": digest(data),
        "candidates": candidates,
        "independent_acceptance": False,
        "dispatched": False,
    }

"""Optional repeat on local candidate MP4s + sidecar digests and one reference GLB.

The separate workspace is destroyed even on failure. Only receipts survive.
"""

import argparse
import json
import re
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.vault import restore

from .workshop_probe import MARKER, Studio, check, digest, save


def run(out, films, model):
    check((out / ".workshop").read_text() == MARKER, "仅可继续隔离演练")
    log = []
    with tempfile.TemporaryDirectory(dir=out) as td:
        root = Path(td) / "review"
        restore(out / "seed.zip", root)
        with TestClient(create_app(root)) as api:
            studio = Studio(api, root)

            def test(key, case, values, files, negative=False):
                item = {
                    "id": key,
                    "case": case,
                    "material": "negative_control" if negative else "local_candidate",
                    "state": "failed",
                }
                try:
                    studio.run(key, item, (values, files))
                    if negative:
                        check(
                            item["state"] == "rejected"
                            and item["http"] == 422
                            and "摘要不符" in item["reason"],
                            "未能拦截错误摘要",
                        )
                        item.update(state="expected_rejection")
                    if key == "v504" and not negative and item["state"] == "verified":
                        check(
                            digest(studio.artifact(key, "delivery.mp4").read_bytes())
                            == values["sha"],
                            "回片复制件不一致",
                        )
                except Exception as e:  # noqa: BLE001 - isolate a failed probe, continue the remaining catalog
                    item.update(state="failed", reason=type(e).__name__)
                log.append(item)
                print(key, case, item["state"], item.get("reason", ""), flush=True)

            for index, film in enumerate(films, 1):
                check(
                    not film.is_symlink() and 0 < film.stat().st_size < 40 * 1024**2,
                    "视频超出范围",
                )
                raw = film.read_bytes()
                prior = json.loads(
                    film.with_name(film.stem + "-check.json").read_text()
                )
                expected = prior["sha"]
                seconds = float(
                    next(
                        t
                        for t in prior["probe"]["streams"]
                        if t["codec_type"] == "video"
                    )["duration"]
                )
                check(
                    re.fullmatch("[a-f0-9]{64}", expected) and expected == digest(raw),
                    "独立清单摘要不匹配",
                )
                case = "review-" + str(index)
                source = ("review.mp4", raw)
                test("v101", case, {}, {"source": source})
                test(
                    "v504",
                    case,
                    {"sha": expected, "seconds": seconds},
                    {"movie": source},
                )
                test(
                    "n019",
                    case,
                    {"start": min((index - 1) * 4, seconds - 4)},
                    {"video": source},
                )
                test(
                    "v504",
                    case,
                    {"sha": "f" * 64, "seconds": seconds},
                    {"movie": source},
                    True,
                )
                check(digest(film.read_bytes()) == expected, "原片发生变化")
            if model:
                check(
                    not model.is_symlink() and 0 < model.stat().st_size <= 32000000,
                    "参考模型超出范围",
                )
                raw = model.read_bytes()
                if re.fullmatch("[a-f0-9]{64}", model.stem):
                    check(model.stem == digest(raw), "模型库摘要不匹配")
                source = ("reference.glb", raw)
                test("v101", "glb", {}, {"source": source})
                test("v208", "glb", {}, {"model": source})
                check(digest(model.read_bytes()) == digest(raw), "模型发生变化")
    save(
        out / "candidate-checks.json",
        {
            "scope": "历史候选片及参考模型。本机复验，不作为客户授权、交付验收或计量证明。无外发。",
            "records": log,
        },
    )
    return all(item["state"] in {"verified", "expected_rejection"} for item in log)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--films", type=Path, nargs="+", required=True)
    ap.add_argument("--model", type=Path)
    args = ap.parse_args()
    if not run(args.out, args.films, args.model):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

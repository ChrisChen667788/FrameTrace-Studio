"""Prepare blank site forms or check operator records against one study. No solver writes."""

import argparse
import csv
import json
from pathlib import Path

from frametrace.cg_field import Source, code, digest, require
from frametrace.cg_field_samples import COLUMNS
from frametrace.cg_similarity import compare
from frametrace.storage_profile import storage_root

GUIDE = """# 现场采集表

本目录是空白底稿，不含测量结论。复制后填写，保留原始仪器记录、校准单和取样人复核。

- survey.json 填衬板内工作直径，单位 mm。tachometer.json 填筒轴转速，单位 rpm。两单须为同一设备、同一工况时窗。只有确已量到衬板内壁和筒轴才分别将 inside_liner、drum_shaft 填 true。observer、unit、window 用英文或数字起始的唯一编号，可含 . _ -，长度不超过 64。编号对应的人员、机组和时间保留在现场原件。
- 干筛 CSV 每份单样一表。前七列在每行重复填写。lot、run、sample 对应批次、工况、样号。stage 分别为 feed、product、overflow 或 drop。window 用带时区的 ISO 8601 起止时间，以 / 隔开。method 填 dry_sieve。initial_g 为初始干重，aperture_um 为筛孔微米数，按从大到小排列，最后一行 0 为底盘。retained_g 为本层筛余克数。
- drop.json 对应一份落锤试验记录，必须与筛样匹配。协议、原始粒径、锤重、高度、样重和实际次数都从原件取值。仅支持单次落锤且具备十分之一粒径实测筛孔的记录。按试验编号保留训练组及独立留样，不能从仿真回填。
- 相似性命令只读取两份设备单。筛析和落锤数据使用工具 cg_field 独立复核。摄影测量另附同平面标尺、相机原片与标定记录。任何一张表都不授予制造或商业验收。
"""


def prepare(folder, case):
    code(case)
    folder.mkdir(mode=0o700)
    for label in ("feed", "product", "overflow", "drop"):
        with (folder / (label + ".csv")).open(
            "x", newline="", encoding="utf-8-sig"
        ) as out:
            csv.writer(out).writerow(COLUMNS)
    doc = {
        k: None
        for k in (
            "lot",
            "run",
            "sample",
            "window",
            "protocol",
            "top_size_um",
            "hammer_kg",
            "height_m",
            "dry_mass_g",
            "drops",
        )
    }
    (folder / "drop.json").write_text(json.dumps(doc, indent=2))
    for kind, qty, flag in (
        ("survey", "working_diameter_mm", "inside_liner"),
        ("tachometer", "measured_rpm", "drum_shaft"),
    ):
        row = {
            "kind": kind,
            "observer": None,
            "facts": {
                "case": case,
                "unit": None,
                "window": None,
                qty: None,
                flag: None,
            },
        }
        (folder / (kind + ".json")).write_text(json.dumps(row, indent=2))
    (folder / "填写说明.md").write_text(GUIDE)


def evidence(folder, study, simulation):
    require(
        not folder.is_symlink() and folder.resolve() == folder.absolute(),
        "不接受链接目录",
    )

    def record(kind):
        path = folder / (kind + ".json")
        require(
            not path.is_symlink()
            and path.is_file()
            and 0 < path.stat().st_size < 16384,
            "需要设备原始单据",
        )
        src = Source(kind, kind, path, digest(path)).check()
        row = json.loads(path.read_bytes())
        require(type(row) is dict and isinstance(row.get("facts"), dict), "无效记录")
        return src, row["facts"]

    survey, a = record("survey")
    meter, b = record("tachometer")
    proof = {
        "unit": a.get("unit"),
        "window": a.get("window"),
        "diameter_mm": a.get("working_diameter_mm"),
        "rpm": b.get("measured_rpm"),
        "survey": survey,
        "meter": meter,
    }
    return compare(study, simulation, proof=proof)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("blank", "check"))
    p.add_argument("field", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--physics", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    root = storage_root()
    out = args.folder if args.action == "blank" else args.out
    if not out or (root and root / "projects" not in out.resolve().parents):
        p.error("需要工作盘内的新输出路径")
    study = json.loads(args.field.read_bytes())
    if args.action == "blank":
        prepare(args.folder, study["case"])
        return
    if not args.physics:
        p.error("缺少算例")
    result = evidence(args.folder, study, json.loads(args.physics.read_bytes()))
    with out.open("x") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()

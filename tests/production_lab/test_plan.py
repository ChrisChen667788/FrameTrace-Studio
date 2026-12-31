"""Exercise the generated plan, not a second list of planned version labels."""

import ast
import re

import pytest

from tools import production_lab_plan as plan


def test_registered_targets_and_local_artifacts_match_checked_plan():
    assert plan.main(["--check"]) == 0
    doc = plan.PLAN.read_text(encoding="utf-8")
    rows = [line for line in doc.splitlines() if re.match(r"^\| \d{3} · ", line)]
    assert len(rows) == 150
    for row, f in zip(rows, plan.registry().values(), strict=True):
        assert row.startswith(f"| {f.step} · `{f.target}`")
        assert row.count("|") == 5
        assert plan.cell(f.goal) in row and plan.cell(f.title) in row
        assert plan.cell(f.acceptance) in row and plan.cell(f.negative) in row
        for key, (label, _) in f.fields.items():
            assert f"`{key}` {plan.cell(label)}" in row
    assert "仅结构化结果" in rows[0]
    assert all(
        file in rows[19]
        for file in ("front.svg", "part.glb", "part.step", "parameters.json")
    )
    assert "edit.otio" in rows[59] and "mix.wav" in rows[99]
    assert "missing.csv" in rows[-1]
    assert "正式独立签收与公开发布均待核验" in doc
    assert str(plan.ROOT) not in doc
    assert "base64," not in doc


def test_group_test_links_resolve_to_actual_test_functions():
    doc = plan.PLAN.read_text(encoding="utf-8")
    for text, expected in (
        ("**撤回**", 15),
        ("**外部待验**", 15),
        ("**反例**", 150),
        ("[业务回归]", 15),
        ("<a id=", 15),
    ):
        assert doc.count(text) == expected
    for i, (name, item) in enumerate(plan.REVIEWS.items()):
        start = 101 + i * 10
        assert f"[{name}](#group-{start})" in doc
        assert f'<a id="group-{start}">' in doc
        path = f"tests/production_lab/test_{plan.FAMILIES[i // 5]}.py"
        assert f"{path}::{item.test}" in doc
        tree = ast.parse((plan.ROOT / path).read_text(encoding="utf-8"))
        assert item.test in {
            n.name for n in tree.body if isinstance(n, ast.FunctionDef)
        }


def test_check_only_detects_missing_and_edited_plan_without_writes(
    tmp_path, monkeypatch
):
    assert (
        plan.PLAN.relative_to(plan.ROOT).as_posix() == "docs/production-lab/版本计划.md"
    )
    old = tmp_path / "roadmap-revision" / plan.PLAN.name
    old.parent.mkdir()
    old.write_bytes(b"1-100")
    target = tmp_path / "production-lab" / plan.PLAN.name
    monkeypatch.setattr(plan, "PLAN", target)
    monkeypatch.setattr(plan, "render", lambda: "修订内容\n")
    assert plan.main(["--check"]) == 1 and not target.parent.exists()
    assert plan.main([]) == 0 and target.read_bytes() == "修订内容\n".encode()
    target.write_bytes(b"edited")
    assert plan.main(["--check"]) == 1 and target.read_bytes() == b"edited"
    assert plan.main([]) == 0 and plan.main(["--check"]) == 0
    target.unlink()
    target.symlink_to(old)
    with pytest.raises(ValueError, match="符号链接"):
        plan.main([])
    assert old.read_bytes() == b"1-100"


def test_field_markup_cannot_break_table_rows():
    assert plan.cell("a|b\n`<c>") == "a&#124;b &#96;&lt;c&gt;"

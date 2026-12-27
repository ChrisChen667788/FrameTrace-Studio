import pytest
from frametrace.studio_ops import v417 as m
import json
from frametrace.projects import sample


def test_quiz(fake_ctx):
    c = fake_ctx
    c.project = sample("heat")
    d = dict(
        questions=[dict(id="x", shot="S02", question="哪一项？", answer="不可泄漏")]
    )
    m.run(c, d)
    assert (
        "不可泄漏" not in (c.out / "student.html").read_text()
        and "不可泄漏" in (c.out / "teacher.html").read_text()
    )
    rows = json.loads((c.out / "quiz.json").read_bytes())
    rows[0]["answer"] = "新答案"
    with pytest.raises(ValueError):
        m.run(c, {"questions": rows})
    with pytest.raises(ValueError):
        m.run(c, {"questions": rows * 2})

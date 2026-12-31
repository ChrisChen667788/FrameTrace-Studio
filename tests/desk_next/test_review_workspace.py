import json

import pytest

from frametrace.desk_next import examples, run
from frametrace.review_cli import main


def sample(n):
    return examples()[n]


def test_91_increment():
    d = sample(91)
    r = run(91, d)["panels"][0]
    assert r["screen"] == "main" and r["x"] == 0 and r["draft"] == "A1"


def test_91_negative():
    with pytest.raises(ValueError):
        run(91, dict(sample(91), dirty=True))


def test_91_rollback():
    d = sample(91)
    d["permission"] = True
    for i in range(10):
        d["screens"].append(
            {"id": "removed", "x": -1920, "y": 0, "width": 1920, "height": 1080}
        )
        assert run(91, d)["panels"][0]["x"] == -1440
        d["screens"].pop()
        assert run(91, d)["panels"][0]["focus"] == "track"


def test_92_increment():
    for domain, n in [("mechanical", 19), ("power", 31), ("bank", 41), ("film", 51)]:
        assert run(92, dict(sample(92), domain=domain))["target"] == n


def test_92_negative():
    with pytest.raises(ValueError):
        run(92, dict(sample(92), customer="xxx"))


def test_92_rollback():
    from base64 import b64decode

    a = run(92, {"mode": "copy", "domain": "power"})
    content = b64decode(a["artifacts"][0]["base64"]).decode()
    assert "园区" not in content and json.loads(content)["sources"][0]["value"] == 0


def test_94_increment(capsys):
    for i in range(19, 79):
        assert main([str(i), "--example"]) == 0
        x = capsys.readouterr().out
        assert not run(94, {"form": x, "api": json.dumps(json.loads(x)), "cli": x})[
            "issues"
        ]


def test_94_negative(tmp_path):
    with pytest.raises(ValueError):
        run(94, dict(sample(94), api='{"k":2,"k":3}'))
    path = tmp_path / "bad.json"
    path.write_bytes(b"[]")
    assert (
        main(["20", "--input", str(path), "--project", "0" * 32, "--revision", "1"])
        == 2
    )


def test_94_rollback():
    d = sample(94)
    assert (
        run(94, dict(d, cli='{"frame": "19"}'))["issues"] and not run(94, d)["issues"]
    )


def test_95_increment():
    assert [m["ms"] for m in run(95, sample(95))["markers"]] == [0, 1001, 2002]


def test_95_negative():
    d = sample(95)
    d["annotations"][1]["frame"] = 72
    with pytest.raises(ValueError):
        run(95, d)


def test_95_rollback():
    d = sample(95)
    d["annotations"].reverse()
    assert run(95, d)["markers"][0]["frame"] == 0


def test_96_increment():
    assert run(96, sample(96))["controls"][0]["contrast"] > 4.5


def test_96_negative():
    d = sample(96)
    d["controls"][0].update(bg="#102522", keyboard=False, width=36)
    assert len(run(96, d)["issues"]) == 3


def test_96_rollback():
    d = sample(96)
    d["controls"][0].update(label="")
    assert run(96, d)["state"] == "blocked" and not run(96, sample(96))["issues"]

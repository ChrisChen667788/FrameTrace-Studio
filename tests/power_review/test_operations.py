"""Local fixtures, never sign-off or a claim of voice/plant authenticity."""

import base64
import io
import json
import zipfile
from copy import deepcopy
from fractions import Fraction

import pytest

from frametrace.advisor.cases_core import digest
from frametrace.power_review import examples, run
from frametrace.power_review.common import pixels, sha256, wave_data
from frametrace.power_review.energy import read_numbers


def case(k):
    return examples()[k]


def unbox(result, i=0):
    return base64.b64decode(result["artifacts"][i]["base64"])


def voice(line):
    test_wave = base64.b64encode(wave_data(b"\x01\x00" * 512, 16000)).decode()
    return {"wave": test_wave, "license": "test", "spoken_sha256": digest(line)}


@pytest.mark.parametrize("n", range(31, 41))
def test_roundtrip(n):
    d = case(n)
    prev = deepcopy(d)
    r = json.loads(json.dumps(run(n, d), allow_nan=False))
    assert r["state"] != "blocked" and r["independent_acceptance"] is False
    assert d == prev


def test_31_increment():
    d = case(31)
    for i in range(20):
        s = d["sources"][0]
        s["page"] = i + 1
        d["shots"][0]["pinned"] = digest(s)
        result = run(31, d)
        assert result["counts"] == {"assumed": 2}
        assert result["subjects"]["园区甲"][0]["anchor"] == f"P{i + 1} L3"
        assert len(result["subjects"]) == 2


def test_31_negative():
    d = case(31)
    d["shots"][0]["source"] = "M2"
    with pytest.raises(ValueError):
        run(31, d)
    d = case(31)
    d["sources"][0]["kind"] = "measured"
    with pytest.raises(ValueError):
        run(31, d)
    d = case(31)
    d["sources"][0]["quote"] = "净用电量 191 MWh"
    with pytest.raises(ValueError):
        run(31, d)


def test_31_rollback():
    d = case(31)
    old = run(31, d)
    d["sources"][0]["line"] += 1
    r = run(31, d)
    assert r["state"] == "blocked" and list(r["subjects"]) == ["园区乙"]
    d["sources"][0]["line"] -= 1
    assert run(31, d) == old


def test_32_increment():
    d = case(32)
    d["meter"].update(basis="gross", self_used="4.5", load=100)
    r = run(32, d)
    assert r["exposure"] == "21.25" and r["orders"][1]["unfilled"] == "10"
    assert r["net"] == "95.5" and r["locked"] == "74.25"
    assert "二十一点二五" in r["spoken"]


def test_32_negative():
    for part, bad in (
        ("meter", {"self_used": 0}),
        ("plans", {"site": "其他"}),
        ("deals", {"filled": 46000}),
        ("deals", {"date": "2026-02-29"}),
    ):
        d = case(32)
        (d[part] if part == "meter" else d[part][0]).update(**bad)
        with pytest.raises(ValueError):
            run(32, d)


def test_32_rollback():
    d = case(32)
    old = run(32, d)
    for n in range(10):
        d["deals"][1]["filled"] = n
        assert Fraction(run(32, d)["exposure"]) == Fraction(205, 4) - n
        d["deals"][1]["filled"] = 30
        assert run(32, d) == old


def curve():
    return {
        **case(33),
        "scenarios": [
            {"id": f"stress{x}", "price": 300 + x, "exposure": "51.25", "unit": "MWh"}
            for x in range(1, 101)
        ],
    }


def test_33_increment():
    d = curve()
    r = run(33, d)
    for n, row in enumerate(r["scenarios"], 1):
        assert Fraction(row["extra_cny"]) == n * Fraction(205, 4)
        assert Fraction(row["max_open_mwh"]) == Fraction(1800 // n, 2)
    assert "教学假设" in unbox(r).decode()
    d.update(unit="CNY/kWh", forecast="0.3")
    for obj in d["scenarios"]:
        obj["price"] = "0." + str(obj["price"])
    assert run(33, d) == r


def test_33_negative():
    for invalid in ({"unit": "CNY/MW"}, {"step_mwh": 0}, {"forecast": 320}):
        with pytest.raises(ValueError):
            run(33, {**case(33), **invalid})


def test_33_rollback():
    d = case(33)
    before = run(33, d)
    d["budget_cny"] = 0
    assert run(33, d)["scenarios"][1]["gap_mwh"] == "21.25"
    d["budget_cny"] = 900
    assert run(33, d) == before


def test_34_increment():
    pairs = {
        "0": "零",
        "01": "一",
        "10": "十",
        "11": "十一",
        "20": "二十",
        "100": "一百",
        "109": "一百零九",
        "110": "一百一十",
        "1002": "一千零二",
        "10000": "一万",
        "100000007": "一亿零七",
        "21.05": "二十一点零五",
        "20%": "百分之二十",
        "°C": "摄氏度",
        "MW": "兆瓦",
        "kW": "千瓦",
        "kWh": "千瓦时",
        "MWh": "兆瓦时",
        "CNY": "元",
        "CNY/kWh": "元每千瓦时",
        "÷": "除以",
        "×": "乘以",
        "≤": "小于等于",
        "≥": "大于等于",
        "±": "正负",
        "−": "减",
        "=": "等于",
        "+": "加",
        "≥20%": "大于等于百分之二十",
        "0.05%": "百分之零点零五",
    }
    assert len(pairs) == 30 and all(read_numbers(k) == v for k, v in pairs.items())
    d = case(34)
    cuts = run(34, d)["cuts"]
    assert "二十一点二五" in cuts[-1]["spoken"]
    r = run(
        34,
        {**d, "engine": "approved", "recordings": [voice(c["spoken"]) for c in cuts]},
    )
    assert len(r["artifacts"]) == 5 and not r["voice_verified"]


def test_34_negative():
    d = case(34)
    with pytest.raises(ValueError):
        run(34, {**d, "engine": "approved"})
    with pytest.raises(ValueError):
        run(34, {**d, "engine": "approved", "recordings": [voice("旧稿")] * 5})
    with pytest.raises(ValueError):
        run(34, {**d, "frames": 1})


def test_34_rollback():
    d = case(34)
    a = run(34, d)
    assert (
        run(34, {**d, "filled": 0, "price": None, "engine": "moss"})["remaining"]
        == "51.25"
    )
    assert run(34, d) == a


def test_35_increment():
    d = case(35)
    preview = run(35, {**d, "action": "preview"})
    assert not preview["artifacts"]
    d["next_audio"] = voice(preview["proposed_claims"]["spoken"])
    r = run(35, d)
    a, b, c = r["courses"].values()
    assert a["first"] == b["first"] and a["second"] == c["second"]
    s = a["second"]
    assert "三十五摄氏度" in s["spoken"]
    assert s["curve"]["cold_out_c"] == "35" and s["quiz"]["answer"] == "35°C"
    assert s["subtitle"] == s["script"] and "35°C" in s["subtitle"]
    assert b["second"]["quiz"]["answer"] == "40°C"
    assert not s["needs_recording"] and sha256(unbox(r, 2)) == s["frame_sha256"]


def test_35_negative():
    d = case(35)
    assert run(35, {**d, "locked": ["S2.script"]})["state"] == "blocked"
    with pytest.raises(ValueError):
        run(35, {**d, "next_cold_kw_k": "0.1"})
    d["courses"][1]["original"] = "0" * 64
    with pytest.raises(ValueError):
        run(35, d)


def test_35_rollback():
    d = case(35)
    d["before_audio"] = voice("介绍换热器入口与流向。")
    a = run(35, d)
    b = run(35, {**d, "action": "restore"})
    assert unbox(a) == unbox(b)
    assert b["courses"]["A"]["first"] == a["courses"]["A"]["first"]
    assert b["courses"]["A"]["second"] == a["courses"]["B"]["second"]
    assert "proposed_claims" not in b


def test_36_increment():
    d = case(36)
    d["chapters"] = [dict(c, id=f"C{i}") for i, c in enumerate(d["chapters"] * 15)]
    r = run(36, d)
    assert len(r["timings"]) == 30 and unbox(r).count(b"-->") == 30
    for i, (c, t) in enumerate(zip(r["chapters"], r["timings"], strict=True)):
        assert c["start_frame"] == i * 30 and c["end_frame"] == i * 30 + 30
        assert 0 <= Fraction(c["tail_padding_s"]) < Fraction(1001, 30000)
        assert t["words"][0]["frames"] == [i * 30, i * 30 + 10]
    assert Fraction(r["container_duration_s"]) == Fraction(3003, 100)


def test_36_negative():
    d = case(36)
    d["chapters"][0]["cues"][0]["words"][0]["end"] = 44101
    with pytest.raises(ValueError):
        run(36, d)
    with pytest.raises(ValueError):
        run(36, {**case(36), "fps": "0/1"})


def test_36_rollback():
    d = case(36)
    a = run(36, d)
    d["chapters"][1]["append_to"] = "C1"
    b = run(36, {**d, "separate": True})
    assert len(b["artifacts"]) == 4 and b"00:00:00,000" in unbox(b, 3)
    del d["chapters"][1]["append_to"]
    assert run(36, d) == a


def test_37_increment():
    d = case(37)
    d.update(
        chapters=[{"id": f"C{i}", "frames": 450} for i in range(240)],
        seeks=[(137 + 5279 * i) % 108000 for i in range(24)],
        decoded_samples=172800000,
        container_ms=3600000,
        video={"timebase": "1/30", "packets": [{"pts": 0, "duration": 108000}]},
        audio={"timebase": "1/48000", "packets": [{"pts": 0, "duration": 172800000}]},
    )
    r = run(37, d)
    assert r["drift_frames"] == "0" and r["ok"]
    for n, s in zip(d["seeks"], r["seeks"], strict=True):
        assert s["source_sample"] == 1600 * n and s["chapter"] == f"C{n // 450}"
    assert b"onseeked" in unbox(r)


def test_37_negative():
    d = case(37)
    d["audio"]["packets"][1]["pts"] = 1
    r = run(37, d)
    assert r["audio_discontinuities"] and not r["artifacts"]
    with pytest.raises(ValueError):
        run(37, {**d, "seeks": [30]})


def test_37_rollback():
    d = case(37)
    raw = b"\x03\x00" * 48000
    d.update(
        wav_parts=[base64.b64encode(wave_data(raw, 48000)).decode()],
        joined_pcm=sha256(raw),
    )
    assert run(37, d)["state"] == "blocked"
    d.update(original_pcm=sha256(raw))
    assert run(37, d)["ok"]


def sequence():
    d = case(38)
    ops = []
    for i in range(25):
        ops.extend(
            [
                {**d["operations"][0], "delta": 1 if i % 2 == 0 else -1},
                {**d["operations"][1], "value": i},
                {
                    "kind": "speed",
                    "track": "t3",
                    "clip": "t3c0",
                    "speed": "1" if i % 2 else "1/2",
                },
                {
                    "kind": "dissolve",
                    "track": "t1",
                    "clip": "t1c1",
                    "frames": 6 if i % 2 else 4,
                },
            ]
        )
    return {**d, "operations": ops}


def test_38_increment():
    d = sequence()
    r = run(38, d)
    assert len(d["operations"]) == 100
    assert r["document"]["tracks"][7] == d["document"]["tracks"][7]
    assert r["preview"][2]["key_value"] == 24
    assert r["document"]["tracks"][0]["clips"][1]["at"] == 51


def test_38_negative():
    d = case(38)
    d["document"]["tracks"][0]["locks"] = [[20, 22]]
    with pytest.raises(ValueError):
        run(38, {**d, "operations": d["operations"][1:]})
    with pytest.raises(ValueError):
        run(
            38,
            {
                **case(38),
                "operations": [
                    {"kind": "dissolve", "track": "t1", "clip": "t1c1", "frames": 42}
                ],
            },
        )


def test_38_rollback():
    d = sequence()
    a = run(38, d)
    undo = {k: a[k] for k in ("document", "undo")}
    assert run(38, undo)["document"] == d["document"]
    undo["document"]["frames"] += 1
    with pytest.raises(ValueError):
        run(38, undo)


def test_39_increment():
    d = case(39)
    d["audio"] = dict.fromkeys(("incremental", "cold"), voice("test")["wave"])
    d["captions"] = {
        k: [{"start": 0, "end": 2, "text": "核对"}] for k in ("incremental", "cold")
    }
    r = run(39, d)
    assert r["changed"] == 1 and r["ok"] and len(r["checked_layers"]) == 3
    assert pixels(unbox(r)).getpixel((0, 0)) == (217, 42, 0)


def test_39_negative():
    d = case(39)
    d["patch"][0] = d["patch"][1]
    r = run(39, {**d, "first_frame": 150})
    assert r["first_bad"] == 150 and r["counts"]["outside"] == 1 and not r["ok"]
    assert not run(39, {**case(39), "codec": "lossy"})["ok"]


def test_39_rollback():
    d = case(39)
    r = run(39, d)
    d["patch"][1] = d["source"][1]
    assert run(39, d)["counts"]["missed"] == 1
    d["patch"][1] = case(39)["patch"][1]
    assert run(39, d) == r


def test_40_increment():
    d = case(40)
    d["chapters"].append(dict(d["chapters"][0], id="C2", return_to=1))
    a = run(40, d)
    b = run(40, {**d, "mode": "verify", "archive": a["artifacts"][1]["base64"]})
    assert b["verified_members"] == 6
    assert "园区甲" not in unbox(a).decode() and b"95.5" not in unbox(a)
    with zipfile.ZipFile(io.BytesIO(unbox(a, 1))) as f:
        assert b"#c1" in f.read("index.html")
        assert b"21.25" in f.read("rules.json")


def test_40_negative():
    d = case(40)
    buf = io.BytesIO(unbox(run(40, d), 1))
    with zipfile.ZipFile(buf, "a") as f:
        f.writestr("../bad", "bad")
    with pytest.raises(ValueError):
        run(
            40,
            {
                **d,
                "mode": "verify",
                "archive": base64.b64encode(buf.getvalue()).decode(),
            },
        )
    d["chapters"][0]["grant"]["revoked"] = True
    with pytest.raises(ValueError):
        run(40, d)


def test_40_rollback():
    d = case(40)
    a = run(40, d)
    d.update(mode="verify", archive=a["artifacts"][1]["base64"], title="错误标题")
    with pytest.raises(ValueError):
        run(40, d)
    d["title"] = case(40)["title"]
    assert run(40, d)["course"] == a["course"]

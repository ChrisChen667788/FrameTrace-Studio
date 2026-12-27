from pathlib import Path
import subprocess, json
import pytest
from frametrace.paired86 import enroll, seal, unblind, hashfile, fingerprint, write


def test_blind_escrow_no_provider(tmp_path):
    frozen = tmp_path / "frozen"
    enroll(Path(__file__).resolve().parents[2] / "docs/paired86.json", frozen)
    p = json.loads(frozen.read_text())
    records = {}
    for i, (idx, spec) in enumerate(p["plan"]["tests"].items()):
        records[idx] = {}
        for side, color in zip(("local", "volcano"), ("navy", "orange")):
            item = dict(
                input=fingerprint(spec),
                cap=spec["cap"],
                paid=0,
                minutes=0,
                attempts=1,
                ok=True,
                receipt="fixture",
            )
            records[idx][side] = item
            if i == 2 and side == "local":
                item.update(ok=False, reason="未交付")
                continue
            f = tmp_path / (color + str(i) + ".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s=64x64:d=0.12",
                    "-c:v",
                    "libx264",
                    f,
                ],
                check=True,
            )
            item.update(file=f.name, sha=hashfile(f))
    manifest = tmp_path / "cases"
    write(manifest, dict(digest=p["digest"], results=records))
    folder = tmp_path / "sealed"
    key = seal(frozen, manifest, folder)
    import zipfile

    with zipfile.ZipFile(folder / "review.zip") as z:
        assert "host.json" not in z.namelist()
        sheet = json.loads(z.read("score.json"))
        assert len(sheet["answers"]) == 2
    for row in sheet["answers"].values():
        row.update(A=74, B=80, reason="仅验算")
    a, b = tmp_path / "one", tmp_path / "two"
    write(a, dict(sheet, judge="Q1"))
    write(b, dict(sheet, judge="Q2"))
    with pytest.raises(ValueError):
        unblind(folder, key, [a, a])
    scores = unblind(folder, key, [a, b])
    assert sum(r["valid"] for r in scores) == 2 and scores[-1]["delta"] is None
    (folder / "review.zip").write_bytes(b"changed")
    with pytest.raises(ValueError):
        unblind(folder, key, [a, b])

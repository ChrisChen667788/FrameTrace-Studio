"""Installed-runtime smoke test. Feed to 'python -B -' from the fresh install directory."""

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from frametrace.package import compile_project, digest
from frametrace.projects import Project, extract, validate_change


def synthetic_pdf(path):
    writer = PdfWriter()
    for line in (b"Fixed load 20 kW", b"Outlet 40 C"):
        page = writer.add_blank_page(width=600, height=800)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 32 760 Td (" + line + b") Tj ET")
        page[NameObject("/Contents")] = content
    writer.write(path)


def run(base):
    synthetic_pdf(base / "source.pdf")
    pages = [p.extract_text() for p in PdfReader(base / "source.pdf").pages]
    assert pages == ["Fixed load 20 kW", "Outlet 40 C"]
    initial = extract("已授权合成课件", pages)
    assert len(initial.shots) == 2
    # Exclude system speech from PATH, leaving the shipped renderer untouched.
    tools = {Path(shutil.which(x)).parent for x in ("ffmpeg", "ffprobe")}
    os.environ["PATH"] = os.pathsep.join(str(folder) for folder in sorted(tools))
    if shutil.which("say"):
        raise RuntimeError(
            "The test needs an FFmpeg directory without a speech synthesizer."
        )
    a = compile_project(initial, base / "a", base / "cache", base / "assets")
    assert a["audio_status"] == "unavailable" and a["decision"] == "review"
    one = Project.model_validate_json((base / "a/project.json").read_bytes())
    next_version = one.model_dump()
    for key in ("text", "title", "narration"):
        next_version["shots"][1][key] = next_version["shots"][1][key].replace(
            "40", "35"
        )
    updated = validate_change(one, Project.model_validate(next_version))
    b = compile_project(updated, base / "b", base / "cache", base / "assets")
    two = Project.model_validate_json((base / "b/project.json").read_bytes())
    assert two == updated and two.shots[0] == one.shots[0] and "35" in two.shots[1].text
    assert two.shots[1].quote == "Outlet 40 C"
    assert digest(base / "a/shots/S01.mp4") == digest(base / "b/shots/S01.mp4")
    assert digest(base / "a/shots/S02.mp4") != digest(base / "b/shots/S02.mp4")
    assert b["reused"] == ["S01"] and b["rendered"] == ["S02"]
    assert "35" in (base / "b/captions.srt").read_text()
    with zipfile.ZipFile(base / "b/bundle.zip") as z:
        assert z.testzip() is None
        assert not any(
            part.startswith("._") or part == ".DS_Store"
            for item in z.namelist()
            for part in Path(item).parts
        )
    return {
        k: b[k]
        for k in [
            "fps",
            "width",
            "height",
            "frames",
            "audio_status",
            "decision",
            "rendered",
            "reused",
            "sha256",
        ]
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as work:
        print(json.dumps(run(Path(work))))

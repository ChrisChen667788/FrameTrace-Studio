"""Blender-only offline receiver. Run only after verifying the complete private ZIP."""

import hashlib
import json
import platform
import shutil
import sys
import time
from pathlib import Path

FILES = (
    "frametrace/__init__.py",
    "frametrace/fusion.py",
    "frametrace/mill_3d.py",
    "tools/blender_cg_archive.py",
    "tools/cg_peer.py",
    "ticket.json",
    "work/湿磨装配-材质细化.blend",
    "work/preview/frames.json",
    "physics/input.json",
)


def checksum(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(doc):
    return hashlib.sha256(
        json.dumps(doc, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def put(path, doc):
    with path.open("x", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=True, allow_nan=False)


def check(root):
    manifest = json.loads((root / "bundle.json").read_bytes())
    if set(manifest["files"]) != set(FILES):
        raise ValueError("Unexpected bundle inventory")
    for name, expected in manifest["files"].items():
        p = root / name
        if p.resolve(strict=True) != p or not p.is_file() or checksum(p) != expected:
            raise ValueError(f"Changed file: {name}")
    brief = json.loads((root / "ticket.json").read_bytes())
    if digest(brief) != manifest["pin"]:
        raise ValueError("Ticket changed")
    spec, t = brief["plan"], brief["ticket"]
    if (
        spec["job"] != digest({k: v for k, v in spec.items() if k != "job"})
        or spec["job"] != t["job"]
        or [t["first"], t["last"]] not in spec["ranges"]
        or t["first"] != t["last"]
        or not 1 <= t["first"] <= 1440
        or spec["width"] not in (320, 640, 1920, 3840)
        or not 1 <= spec["samples"] <= 512
        or type(spec["denoise"]) is not bool
        or any(
            spec[k] != manifest["files"][name]
            for k, name in zip(
                ("fusion", "driver", "blend", "map", "physics"),
                (FILES[1], FILES[3], *FILES[-3:]),
                strict=True,
            )
        )
    ):
        raise ValueError("Project binding mismatch")
    return brief


def main():
    import bpy

    root = Path(__file__).resolve().parents[1]
    brief = check(root)
    spec, t = brief["plan"], brief["ticket"]
    f = t["first"]
    floor = 4 * 1024**3 + spec["width"] ** 2 * 20
    if (
        shutil.disk_usage(root).free < floor + 2**20
        or shutil.disk_usage(Path.home()).free < 3 * 1024**3
    ):
        raise OSError("Insufficient space")
    if bpy.app.version[:2] != (5, 3):
        raise ValueError("Use Blender 5.3 for this comparison")
    out = root / "RETURN"
    out.mkdir(mode=0o700)
    native = out / "native"
    native.mkdir()
    data = {
        k: spec[k]
        for k in ("width", "blend", "map", "physics", "driver", "samples", "denoise")
    }
    data.update(
        height=spec["width"] * 9 // 16,
        first=f,
        last=f,
        floor=floor,
        device=out.stat().st_dev,
    )
    put(native / "input.json", data | {"id": digest(data)})
    # No login, serial number, username or absolute path is put in the return.
    start = time.monotonic()
    sys.path.insert(0, str(root / "tools"))
    import blender_cg_archive

    if Path(blender_cg_archive.__file__).resolve() != root / FILES[3]:
        raise ValueError("Wrong driver")
    if bpy.ops.wm.open_mainfile(
        filepath=str(root / FILES[-3]), load_ui=False, use_scripts=False
    ) != {"FINISHED"}:
        raise RuntimeError("Cannot reopen assembly")
    blender_cg_archive.main(native)
    if check(root) != brief:
        raise ValueError("Bundle changed while rendering")
    names = ("input.json", f"{f:04}.json", f"{f:04}.exr")
    response = {
        "pin": digest(brief),
        "ticket": t,
        "native": {name: checksum(native / name) for name in names},
        "seconds": time.monotonic() - start,
    }
    put(out / "response.json", response)
    put(
        out / "observed.json",
        {
            "platform": platform.system(),
            "arch": platform.machine(),
            "blender": bpy.app.version_string,
            "source_pin": digest(brief),
            "frame": f,
            "result": digest(response),
            "independent": False,
            "signed_off": False,
        },
    )
    (out / "result.sha256").write_text(digest(response) + "\n", encoding="ascii")
    print("Return the RETURN folder privately. Response SHA256:", digest(response))


if __name__ == "__main__":
    main()

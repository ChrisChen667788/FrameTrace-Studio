"""Prepare an isolated 593 handoff. Does not invoke Blender or touch a live job."""

import argparse
import shutil
from pathlib import Path

from frametrace import cg_phase_assembly as bind
from frametrace.cg_field import require
from frametrace.fusion import sha
from frametrace.storage_profile import storage_root
from tools.cg_fluid import replay
from tools.cg_refine import write


def compile_case(root, trial_path, blend, dest, mapping=None, verify=False):
    raw = root / "physics/input.json"
    original_path = root / "work/preview/frames.json"
    ticks_path = root / "physics/ticks.json"
    paths = [
        raw,
        ticks_path,
        original_path,
        blend,
        trial_path,
        *(original_path.parent / n for n in bind.GEOMETRY),
    ]
    require(
        all(p.resolve() == p.absolute() and p.is_file() for p in paths),
        "Untrusted redirects",
    )
    require(
        blend.suffix == ".blend" and (dest.is_dir() if verify else not dest.exists()),
        "Need a separate output directory",
    )
    locked = {p: sha(p) for p in paths}
    trial, source, ticks, original = map(
        bind.read, (trial_path, raw, ticks_path, original_path)
    )
    require(
        ticks["source"] == locked[raw]
        and ticks["radii"] == [p["r"] for p in source["frames"][0]["particles"]],
        "Original ticks mismatch",
    )
    old = replay(source, {int(k): v for k, v in ticks["positions"].items()})
    require(bind.splice(original, old) == original, "Existing map differs from source")
    bindings = bind.binding_map(**(bind.read(mapping) if mapping else {}))
    trial_frames, dense = bind.replay_combined(source, trial)
    patch = replay(source | {"frames": trial_frames}, dense)
    updated = bind.splice(original, patch)
    manifest = bind.seal(root, trial, original, patch, bindings, blend)
    require(
        all(sha(p) == v for p, v in locked.items()), "Input changed during preparation"
    )
    manifest["dense_digest"] = bind.digest({str(k): v for k, v in dense.items()})
    out = dest / "source.blend"
    if not verify:
        dest.mkdir(mode=0o700)
        with blend.open("rb") as src, out.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        write(dest / "replacement.json", updated)
        write(dest / "ticks.json", {str(k): v for k, v in dense.items()})
        write(dest / "manifest.json", manifest)
    require(
        not out.is_symlink()
        and sha(out) == locked[blend]
        and bind.digest(bind.read(dest / "replacement.json")) == manifest["map_digest"]
        and bind.digest(bind.read(dest / "ticks.json")) == manifest["dense_digest"]
        and bind.digest(bind.read(dest / "manifest.json")) == bind.digest(manifest),
        "Handoff mismatch",
    )
    return manifest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "verify"))
    for name in ("root", "trial", "blend", "dest"):
        p.add_argument(name, type=Path)
    p.add_argument("--mapping", type=Path)
    args = p.parse_args(argv)
    work = storage_root()
    dest = args.dest.absolute()
    if (
        dest.resolve() != dest
        or (work and work / "projects" not in dest.parents)
        or dest.is_relative_to(args.root.resolve())
    ):
        p.error("独立外盘项目必需，不能写入原工程")
    doc = compile_case(
        args.root, args.trial, args.blend, dest, args.mapping, args.action == "verify"
    )
    print(doc["map_digest"], len(doc["binding"]["objects"]), "local; unsigned")


if __name__ == "__main__":
    main()

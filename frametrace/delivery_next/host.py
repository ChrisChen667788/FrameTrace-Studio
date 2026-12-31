"""Offline host adapter. Deliberately absent from the web handlers.

Renders a built-in educational case, never imports expressions, file paths,
binaries or arbitrary project bytes from the request. Voice stays disabled.
"""

from __future__ import annotations

import base64
import io
import tempfile
import zipfile
from pathlib import Path

from .. import media
from ..handoff_io import inspect_movie, sha
from ..pipeline_registry.guard import clean, need
from ..projects import Project, heat_shots
from .pack import _policy, package, reopen


def _render(project):
    with tempfile.TemporaryDirectory(prefix="delivery-host-") as tmp:
        root = Path(tmp)
        out = root / "build"
        diagnostics = media.render(project.model_dump(), out, root / "cache")
        body = (out / "movie.mp4").read_bytes()
        info = inspect_movie(body)
        info.update(
            sha256=sha(body),
            shots=len(project.shots),
            clips={
                s.id: sha((out / "shots" / (s.id + ".mp4")).read_bytes())
                for s in project.shots
            },
            warnings=len(diagnostics.get("warnings", [])),
        )
        return body, info


def build_local(d):
    clean(d)
    issues, _ = _policy(d)
    need(not issues and d["contract"] != "cost", "授权或合同不满足本地成片交付")
    project = Project(
        kind="film",
        title="逆流换热原理",
        shots=heat_shots(d["rate"]),
        heat=d["rate"],
        theme=d["theme"],
        voice=False,
    )
    movie, info = _render(project)
    return package(d, movie=movie) | {"probe": info}


def cold_check(result, d):
    """Check package identity and render twice in unrelated scratch directories."""
    issues, _ = _policy(d)
    need(not issues and d["contract"] == "rebuild", "授权或合同已改变")
    raw = base64.b64decode(result["artifacts"][0]["base64"], validate=True)
    original, _, metadata = reopen(raw, result["archive"])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        movie = z.read("movie.mp4")
    bound = package(d, movie=movie)
    need(bound.get("archive") == result["archive"], "交付内容已改变")
    compiled, info = _render(original)
    changed = original.model_copy(deep=True)
    changed.shots[-1].caption = "仅适用于给定边界"
    changed.shots[-1].text = "复核冷侧出口温度与热容流率。"
    revised, edited = _render(changed)
    return {
        "identical": movie == compiled,
        "edited": revised != compiled,
        "changed_clips": [
            k for k, v in info["clips"].items() if edited["clips"][k] != v
        ],
        "old": metadata["members"]["movie.mp4"],
        "reopened": info,
        "after": edited,
        "independent_acceptance": False,
    }

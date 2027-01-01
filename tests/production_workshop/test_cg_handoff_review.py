"""Offline plan comments never qualify as formal screening receipts."""

import pytest

from frametrace.cg_gate import role_review
from tools import cg_handoff_review as h


@pytest.fixture()
def sample(tmp_path):
    base = {
        "schema": 1,
        "fps": 24,
        "width": 3840,
        "preset": "uhd",
        "spp": 32,
        "driver": "a" * 64,
        "map": "b" * 64,
        "blend": "c" * 64,
        "physics": "d" * 64,
        "ranges": [[k, k + 23] for k in range(1, 1441, 24)],
    }
    queue = tmp_path / "plan.json"
    job = h.digest(base)
    queue.write_bytes(h.encode(base | {"job": job}))
    (tmp_path / "status.json").write_bytes(
        h.encode(
            {
                "job": job,
                "verified": 240,
                "requested": 1440,
                "signed_off": False,
                "updated": 123456,
            }
        )
    )
    return queue, tmp_path / "review"


def opinion(doc, person):
    return {
        "schema": h.NOTE,
        "packet": doc["id"],
        "role": person,
        "reviewer": "test-operator",
        "decision": "hold",
        "topic": h.TOPICS[person][1],
        "notes": "尚无最终母版",
        "frames": [{"frame": 1440, "note": "计划帧，待看片"}],
        "signed_off": False,
    }


def test_snapshot_bound_to_plan_not_running_counter(sample):
    queue, out = sample
    key = h.build(queue, out)
    scope = h.load_strict(out / "scope.json")
    assert scope["verified_at_snapshot"] == 240 and scope["movie_sha256"] is None
    assert scope["cuts"] == [240, 480, 720, 960, 1200]
    assert b"__DATA__" not in (out / "index.html").read_bytes()
    assert str(queue.parent) not in (out / "index.html").read_text()
    with pytest.raises(FileExistsError):
        h.build(queue, out)
    queue.with_name("status.json").write_text("{}")
    assert h.verify(queue, out) == {
        "id": key,
        "comment_role": None,
        "signed_off": False,
    }
    queue.write_bytes(queue.read_bytes() + b" ")
    with pytest.raises(ValueError):
        h.verify(queue, out)


@pytest.mark.parametrize("person", list(h.TOPICS))
def test_non_signing_comments(sample, person):
    queue, out = sample
    h.build(queue, out)
    doc = h.load_strict(out / "scope.json")
    comment = opinion(doc, person)
    path = out / "example.json"
    path.write_bytes(h.encode(comment))
    assert h.verify(queue, out, path)["comment_role"] == person
    with pytest.raises(ValueError):
        role_review(comment, doc, person)
    for change in [
        {"packet": "f" * 64},
        {"signed_off": True},
        {"decision": "approve"},
        {"topic": "其它"},
        {"reviewer": ""},
        {"notes": " "},
        {"frames": [{"frame": 1441, "note": "越界"}]},
        {"frames": comment["frames"] * 2},
        {"foo": 1},
    ]:
        with pytest.raises(ValueError):
            h.validate(comment | change, doc)


def test_wrong_job_and_tampered_html(sample):
    queue, out = sample
    h.build(queue, out)
    (out / "index.html").write_text("approve")
    with pytest.raises(ValueError):
        h.verify(queue, out)
    p = queue.with_name("status.json")
    p.write_bytes(h.encode(h.load_strict(p) | {"job": "f" * 64}))
    with pytest.raises(ValueError):
        h.snapshot(queue)


def test_gap_or_partial_shot_rejected(sample):
    queue, out = sample
    base = h.load_strict(queue)
    base.pop("job")
    base["ranges"].pop(5)
    queue.write_bytes(h.encode(base | {"job": h.digest(base)}))
    with pytest.raises(ValueError):
        h.build(queue, out)


def test_false_source_claim(sample):
    queue, out = sample
    directory = queue.parent / "reel"
    directory.mkdir()
    (directory / "decoded.json").write_bytes(h.encode({"signed_off": True}))
    with pytest.raises(ValueError):
        h.build(queue, out, queue.parent)
    assert not out.exists()


def test_replay_current_prechecks_requires_exact_sources(sample):
    queue, out = sample
    directory = queue.parent / "voice"
    directory.mkdir()
    record = directory / "summary.json"
    item = {
        "eligible": {k: 0 for k in ("moss_api", "moss_local", "minimax", "jimeng")},
        "signed_off": False,
    }
    record.write_bytes(h.encode(item))
    h.build(queue, out, queue.parent)
    assert h.verify(queue, out, lab=queue.parent)["signed_off"] is False
    item["eligible"]["moss_local"] = 4
    record.write_bytes(h.encode(item))
    with pytest.raises(ValueError, match="预检资料已变更"):
        h.verify(queue, out, lab=queue.parent)
    assert h.verify(queue, out)["signed_off"] is False


def test_no_automatic_signoff_even_if_all_frames_present(sample):
    queue, out = sample
    status = queue.with_name("status.json")
    status.write_bytes(h.encode(h.load_strict(status) | {"verified": 1440}))
    h.build(queue, out)
    doc = h.load_strict(out / "scope.json")
    assert doc["movie_sha256"] is None and not doc["signed_off"]
    for role in h.TOPICS:
        with pytest.raises(ValueError):
            h.validate(opinion(doc, role) | {"decision": "approve"}, doc)

"""Interactive slip path stays independent of full ledger scans and caches no diff."""

from copy import deepcopy

import pytest

from frametrace import cg_edit_next as e
from frametrace.cg_edit_next_mix import diff


def _film():
    return {
        "fps": 24,
        "locks": [],
        "assets": {"src": {"fps": 30, "frames": 1600, "sha256": "c" * 64}},
        "clips": [
            {
                "id": "a",
                "track": "V1",
                "asset": "src",
                "start": 0,
                "stop": 24,
                "src": "1/4",
                "speed": "1/2",
            },
            {
                "id": "b",
                "track": "V1",
                "asset": "src",
                "start": 24,
                "stop": 48,
                "src": 300,
                "speed": -1,
            },
            {
                "id": "c",
                "track": "V2",
                "asset": "src",
                "start": 12,
                "stop": 48,
                "src": 200,
                "speed": 1,
            },
            {
                "id": "freeze",
                "track": "V1",
                "asset": "src",
                "start": 48,
                "stop": 52,
                "src": 17,
                "speed": 0,
            },
        ],
    }


def _slip(key, n):
    return {"op": "slip", "id": key, "delta": n}


def test_preview_matches_full_fractional_forward_and_reverse():
    p = _film()
    index = e.Index(p)
    ops = [_slip("a", 2), _slip("b", 3)]
    preview = index.preview_slips(ops, e.signature(p))
    assert preview["sources"] == {"a": "3/2", "b": "1185/4"}
    assert preview["changed"] == {"V1": [[0, 48]]}
    q = index.commit_slips(p, preview)
    assert q == e.edit(p, ops, e.signature(p))
    assert preview["changed"] == diff(p, q)
    assert p == _film()
    with pytest.raises(ValueError, match="失效"):
        index.commit_slips(p, preview)
    assert e.Index(q).revision != index.revision


def test_partial_edits_do_not_require_global_pass(monkeypatch):
    p = _film()
    idx = e.Index(p)
    revision = e.signature(p)

    def forbidden(*args):
        pytest.fail("interactive preview touched full ledger or recomputed constraints")

    for k in ("step", "position", "ledger", "signature", "deepcopy", "edit"):
        monkeypatch.setattr(e, k, forbidden)
    q = idx.preview_slips([_slip("c", 10), _slip("b", 1)], revision)
    assert q["changed"] == {"V2": [[12, 48]], "V1": [[24, 48]]}


def test_repeated_drags_cancel_only_their_own_timeline_deltas():
    p = _film()
    idx = e.Index(p)
    ops = [_slip("a", 3), _slip("a", -3), _slip("freeze", 500), _slip("c", 2)]
    r = idx.preview_slips(ops, idx.revision)
    assert r["changed"] == {"V2": [[12, 48]]}
    assert r["changed"] == diff(p, idx.commit_slips(p, r))


def test_immutable_cache_and_detached_responses():
    p = _film()
    idx = e.Index(p)
    with pytest.raises(TypeError):
        idx.tracks["V1"][0]["src"] = 999
    with pytest.raises(TypeError):
        idx.starts["V1"][0] = 13
    with pytest.raises(AttributeError):
        idx.revision = "old"
    projected = next(idx.span("V1", 0, 1))
    projected["src"] = 15
    ops = [_slip("a", 2)]
    r = idx.preview_slips(ops, idx.revision)
    ops[0]["delta"] = 15
    assert r["operations"][0]["delta"] == 2
    r["sources"]["a"] = "99"
    assert idx.preview_slips([_slip("a", 2)], idx.revision)["sources"]["a"] == "3/2"
    with pytest.raises(ValueError, match="变化"):
        idx.commit_slips(p, r)


def test_previous_revision_not_reusable_after_external_asset_relink_or_lock():
    p = _film()
    idx = e.Index(p)
    r = idx.preview_slips([_slip("a", 2)], idx.revision)
    changed = deepcopy(p)
    changed["assets"]["src"]["sha256"] = "e" * 64
    with pytest.raises(ValueError, match="失效"):
        idx.preview_slips([_slip("a", 3)], e.signature(changed))
    with pytest.raises(ValueError, match="已变更"):
        idx.commit_slips(changed, r)
    changed = deepcopy(p)
    changed["locks"].append("V1")
    with pytest.raises(ValueError):
        idx.commit_slips(changed, r)
    rebuilt = e.Index(changed)
    with pytest.raises(ValueError, match="锁定"):
        rebuilt.preview_slips([_slip("c", 2), _slip("a", 2)], rebuilt.revision)
    idx.invalidate()
    with pytest.raises(ValueError, match="失效"):
        idx.preview_slips([_slip("a", 3)], idx.revision)
    assert next(idx.span("V1", 0, 1)) == p["clips"][0]


def test_endpoints_and_intermediate_samples_must_remain_in_bounds():
    p = _film()
    idx = e.Index(p)
    for ops in (
        [_slip("a", -1), _slip("a", 1)],
        [_slip("a", 2537)],
        [_slip("b", 218)],
        [_slip("b", -1040)],
    ):
        with pytest.raises(ValueError, match="素材"):
            idx.preview_slips(ops, idx.revision)
        with pytest.raises(ValueError, match="素材"):
            e.edit(p, ops, idx.revision)
    # Last reverse sample lands exactly on source zero.
    ops = [_slip("b", 217)]
    r = idx.preview_slips(ops, idx.revision)
    assert r["sources"]["b"] == "115/4"


def test_malformed_or_unavailable_slips_are_rejected():
    idx = e.Index(_film())
    for ops in (
        [],
        [_slip("unknown", 2)],
        [_slip("a", True)],
        [_slip("a", 1)] * 129,
        [{"id": "a", "op": "roll", "delta": 1}],
    ):
        with pytest.raises(ValueError):
            idx.preview_slips(ops, idx.revision)


def test_mid_commit_write_does_not_consume_snapshot(monkeypatch):
    p = _film()
    idx = e.Index(p)
    r = idx.preview_slips([_slip("c", 1)], idx.revision)
    real = e.edit

    def write_during_edit(*args):
        result = real(*args)
        p["locks"] = ["V1"]
        return result

    monkeypatch.setattr(e, "edit", write_during_edit)
    with pytest.raises(ValueError, match="提交期间"):
        idx.commit_slips(p, r)
    assert p["clips"] == _film()["clips"]

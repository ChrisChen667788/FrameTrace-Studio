"""Offline declarations for a single receipt. No audio or rights are issued."""

import json
from copy import deepcopy

import pytest

from frametrace import decision_next, delivery_next
from frametrace.pipeline_registry.catalog import ACE
from frametrace.score.weights import REVISION


@pytest.fixture
def form():
    receipt = {
        "schema": "frametrace.score.preview/1",
        "model": ACE,
        "weight_revision": REVISION,
        "request_id": "a" * 64,
        "seconds": 30,
        "plan_sha256": "b" * 64,
        "music_sha256": "c" * 64,
        "music_pcm_sha256": "d" * 64,
        "mix_sha256": "e" * 64,
        "mix_pcm_sha256": "f" * 64,
        "dialogue_sha256": "1" * 64,
        "independent_acceptance": False,
    }
    sample = decision_next.examples()[89]
    permits, assets = [], []
    for kind, digest in (
        ("music", receipt["music_sha256"]),
        ("voice", receipt["dialogue_sha256"]),
    ):
        ident = kind + "-permit"
        permits.append(
            dict(sample["permits"][0], id=ident, kind=kind, sha256=digest, track=False)
        )
        assets.append(
            dict(
                sample["assets"][0], id=kind, kind=kind, license=ident, outputs=["mix"]
            )
        )
    return {
        "score_rights": {
            "score_receipt": receipt,
            "permits": permits,
            "assets": assets,
        },
        "mix_pcm_sha256": receipt["mix_pcm_sha256"],
    }


def test_film_only_then_independent_tracks(form):
    before = deepcopy(form)
    review = delivery_next.run(97, form)
    assert form == before
    assert not review["issues"] and review["candidates"] == {"mix": "e" * 64}
    assert not review["dispatched"] and not review["independent_acceptance"]
    assert "base64" not in json.dumps(review)
    rights = form["score_rights"]
    for permit, asset in zip(rights["permits"], rights["assets"], strict=True):
        kind = asset["kind"]
        asset["outputs"].append(kind)
        assert decision_next.run(89, rights)["recheck"] == {kind: [kind]}
        assert delivery_next.run(97, form)["candidates"] == {}
        permit["track"] = True
    result = delivery_next.run(97, form)
    assert result["candidates"] == {
        "mix": "e" * 64,
        "music": "c" * 64,
        "voice": "1" * 64,
    }
    assert result["declaration_sha256"] != review["declaration_sha256"]


@pytest.mark.parametrize(
    "change",
    [
        {"days": 2},
        {"revoked": True},
        {"export": False},
        {"regions": ["EU"]},
        {"sha256": "1" * 64},
    ],
)
def test_expiry_or_binding_fails_both_checks(form, change):
    rights = form["score_rights"]
    rights["permits"][0].update(change)
    for row in (decision_next.run(89, rights), delivery_next.run(97, form)):
        assert row["state"] == "blocked" and row["recheck"] == {"mix": ["music"]}
        assert not row.get("candidates")


def test_wrong_return_and_silent_demo_cannot_be_substituted(form):
    form["mix_pcm_sha256"] = "9" * 64
    result = delivery_next.run(97, form)
    assert result["state"] == "blocked" and not result["candidates"]
    assert "69" in result["issues"][0]
    with pytest.raises(ValueError):
        delivery_next.run(97, {**delivery_next.examples()[97], **form})


@pytest.mark.parametrize(
    "key,value",
    [
        ("outputs", ["voice", "mix"]),
        ("review", "2026-09-01"),
        ("region", "待核"),
        ("license", "voice-permit"),
    ],
)
def test_no_cross_track_or_mismatched_declarations(form, key, value):
    form["score_rights"]["assets"][0][key] = value
    with pytest.raises(ValueError):
        delivery_next.run(97, form)


def test_incomplete_or_promoted_receipt(form):
    rights = form["score_rights"]
    rights["score_receipt"]["independent_acceptance"] = True
    with pytest.raises(ValueError):
        delivery_next.run(97, form)
    rights.pop("score_receipt")
    with pytest.raises(ValueError):
        delivery_next.run(97, form)

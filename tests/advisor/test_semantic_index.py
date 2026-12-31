"""Unlabeled retrieval checks. No external network, trained weights or project data."""

from __future__ import annotations

import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from frametrace.advisor import router, semantic, semantic_worker
from frametrace.advisor.concepts import build_terms, term_evidence
from tools import advisor_shadow, prepare_semantic_index


def test_index_bound_to_ordered_text_model_and_exact_length(tmp_path):
    docs = ["第一个能力", "第二个能力"]
    vectors = bytes(2 * 1024 * 4)
    data = semantic_worker._header(docs) + vectors
    signature = sha256(data).hexdigest()
    src = tmp_path / "actions.bin"
    src.write_bytes(data)
    assert semantic_worker._index_bytes(src, signature, docs) == vectors
    with pytest.raises(ValueError):
        semantic_worker._index_bytes(src, "0" * 64, docs)
    with pytest.raises(ValueError):
        semantic_worker._index_bytes(src, signature, docs[::-1])
    src.write_bytes(data + b"more")
    with pytest.raises(ValueError):
        semantic_worker._index_bytes(src, sha256(src.read_bytes()).hexdigest(), docs)


def test_builder_uses_catalog_docs_only_and_never_overwrites(tmp_path, monkeypatch):
    ids, docs = semantic.index_documents()
    assert len(ids) == len(docs) == 60

    def run(args, **kwargs):
        assert args[-1] == "--prepare-index"
        assert json.loads(kwargs["input"]) == list(docs)
        assert "DO_NOT_SEND" not in kwargs["env"]
        data = semantic_worker._header(docs) + bytes(4 * 1024 * len(ids))
        return SimpleNamespace(stdout=data, returncode=0)

    monkeypatch.setenv("DO_NOT_SEND", "synthetic")
    monkeypatch.setattr(prepare_semantic_index.subprocess, "run", run)
    path = tmp_path / "prepared.bin"
    result = prepare_semantic_index.build(path)
    assert result["sha256"] == sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        prepare_semantic_index.build(path)


def test_partial_index_configuration_never_starts_worker(tmp_path, monkeypatch):
    for name in semantic_worker.FILES:
        (tmp_path / name).write_bytes(b"fake")
    monkeypatch.setenv("FT_ADVISOR_EMBED", "1")
    monkeypatch.setenv("FT_ADVISOR_EMBED_DIR", str(tmp_path))
    monkeypatch.setenv("FT_ADVISOR_EMBED_INDEX", str(tmp_path / "config.json"))
    monkeypatch.delenv("FT_ADVISOR_EMBED_DIGEST", raising=False)
    monkeypatch.setattr(semantic, "_start", lambda *_: pytest.fail("unexpected worker"))
    assert semantic.suggest("测试") == []


def test_lexical_overlap_is_not_an_independent_vote():
    terms = build_terms({"equipment": "传动链，联轴器", "other": "装配图"})
    weight, words = term_evidence("传动链传动链", terms)["equipment"]
    assert weight == 4 and len(words) == 1
    assert term_evidence("传动链和联轴器", terms)["equipment"][0] == 8
    assert router.decide("电力")["status"] == "ask"


def test_weak_evidence_exclusions_and_denial():
    task = "能否讲明该型号实物到底有没有装在车间"
    first = router.decide(task)
    assert first["status"] == "matched"
    assert first["steps"][0]["id"] == "plant_evidence"
    assert "目录关键词" in first["steps"][0]["signals"]
    denied = router.decide(task, prefs={"disabled": ["plant_evidence"]})
    assert denied["status"] == "ask" and "停用" in denied["reason"]
    assert all(row["id"] != "plant_evidence" for row in denied["options"])
    assert router.decide("删除文件，然后" + task)["status"] == "blocked"


def test_equal_evidence_keeps_confirmation(monkeypatch):
    def candidates(*args, **kwargs):
        return [
            {"id": k, "signals": [], "matched": True, "score": 30, "domain": "bank"}
            for k in ("bank_rules", "bank_day")
        ]

    monkeypatch.setattr(router, "rank", candidates)
    answer = router.decide("核对政策")
    assert answer["status"] == "ask" and "依据接近" in answer["reason"]
    assert not answer["steps"]


def test_shadow_never_executes_or_resolves_a_tie_by_position():
    rules = {"status": "blocked", "options": [], "steps": [], "excluded": []}
    assert advisor_shadow.shadow(rules, [{"id": "blocked"}]) == ([], None)
    rules.update(
        status="ask",
        excluded=["hidden"],
        options=[
            {"id": "x", "matched": False},
            {"id": "y", "matched": False},
        ],
    )
    options, first = advisor_shadow.shadow(rules, [{"id": "hidden"}])
    assert set(options) == {"x", "y"} and first is None

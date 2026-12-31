"""Canonical project storage must not change a timeline's generated attachments."""

import json

import pytest

from frametrace import production_plus
from frametrace.production_lab import core


def reverse_fields(value):
    if isinstance(value, list):
        return [reverse_fields(v) for v in value]
    if isinstance(value, dict):
        return {k: reverse_fields(v) for k, v in reversed(value.items())}
    return value


@pytest.mark.parametrize("step", [152, 153, 154, 155, 158, 304, 305, 306])
def test_reopen_edit_preserves_attachment_bytes_and_result(step):
    catalogue = core if step < 251 else production_plus
    feature = catalogue.feature(step)
    original = feature.example
    report, files = catalogue.execute(feature, original)
    attachment = json.loads(next(iter(files.values())))
    # Keep the previous editor's field layout for interchange. Lists retain
    # their actual track and cut order; only object field order is immaterial.
    if step == 152:
        lane = attachment["lanes"][0]
        assert list(lane) == ["id", "locked", "clips"]
        clips = lane["clips"]
    else:
        clips = attachment["video" if step == 158 else "clips"]
    assert list(clips[0]) == ["id", "reel", "start", "source", "duration", "length"]
    for source in (core.parse(core.encode(original)), reverse_fields(original)):
        reopened, attachments = catalogue.execute(feature, source)
        assert reopened["input_sha256"] == report["input_sha256"]
        assert attachments == files
        assert reopened == report


def test_workshop_relocation_keeps_existing_sorted_format():
    from frametrace import production_workshop as workshop

    task = workshop.feature(454)
    report, files = workshop.execute(task, task.example)
    clips = json.loads(files["relocate.json"])["lanes"][0]["clips"]
    assert all(list(clip) == sorted(clip) for clip in clips)
    assert workshop.execute(task, reverse_fields(task.example)) == (report, files)

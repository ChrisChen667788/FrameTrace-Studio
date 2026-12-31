"""Actual OCCT readback of both generations of nominal lab parts."""

import hashlib

import pytest

from frametrace.production_plus.flow import operation
from frametrace.studio_ops.v204 import stable_nominal_step


@pytest.mark.parametrize("step", [111, 112, 113, 114, 115, 120, *range(251, 261)])
def test_second_export_has_identical_bytes(step):
    task, run = operation(step)
    report, files = run(task, task.example)
    assert (report, files) == run(task, task.example)
    step_file = files["part.step"]
    assert b"1970-01-01T00:00:00" in step_file
    assert b"FrameTrace nominal solid" in step_file
    assert hashlib.sha256(step_file).hexdigest() == report["data"]["step_sha256"]


def test_nominal_header_normalization_is_narrow(tmp_path):
    f = tmp_path / "nominal.step"
    body = (
        b"FILE_NAME('custom','2026-12-01T07:08:09',('Author'));\n"
        b"#7 = PRODUCT('Open CASCADE STEP translator 8.0 1','custom part','',(#8));\n"
        b"#8 = CARTESIAN_POINT('2026-12-01T07:08:09',(10.,2.,30.));\n"
    )
    f.write_bytes(body)
    assert stable_nominal_step(f) == body == f.read_bytes()

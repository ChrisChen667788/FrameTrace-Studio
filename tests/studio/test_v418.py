import pytest
from frametrace.studio_ops import v418 as m
import zipfile


def test_scope(tmp_path):
    f = tmp_path / "fake"
    f.write_bytes(b"abc")
    files = dict.fromkeys(m.REQUIRED, f)
    result = m.archive(tmp_path / "a.zip", files, dict(source=False))
    with zipfile.ZipFile(tmp_path / "a.zip") as z:
        assert m.hashlib.sha256(z.read("manifest.json")).hexdigest() == result
    with pytest.raises(ValueError):
        m.archive(tmp_path / "b.zip", files, dict(source=True))

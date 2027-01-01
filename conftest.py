"""Keep this checkout's opted-in test artifacts away from production projects."""

import sys
import tempfile
from uuid import uuid4

import pytest

from frametrace.storage_profile import PROFILE_ERRORS, storage_root


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    try:
        root = storage_root()
    except PROFILE_ERRORS as exc:
        raise pytest.UsageError(f"外盘预检失败，未启动测试。{exc}") from exc
    if root is None:
        return
    scratch = root / "tests"
    overrides = pytest.MonkeyPatch()
    config.add_cleanup(overrides.undo)
    for name in ("TMPDIR", "TMP", "TEMP", "PYTEST_DEBUG_TEMPROOT"):
        overrides.setenv(name, str(scratch))
    overrides.setenv("FT_HOME", str(scratch / f"app-{uuid4().hex}"))
    overrides.delenv("FT_POINTER", raising=False)
    overrides.setenv("PYTHONDONTWRITEBYTECODE", "1")
    overrides.setattr(sys, "dont_write_bytecode", True)
    overrides.setattr(tempfile, "tempdir", str(scratch))
    # pytest reads cache_dir before fixtures run. Keep explicit -o cache_dir intact.
    if (
        config.pluginmanager.hasplugin("cacheprovider")
        and config.getini("cache_dir") == ".pytest_cache"
    ):
        getini = config.getini

        def storage_ini(name):
            if name == "cache_dir":
                return str(scratch / ".pytest_cache")
            return getini(name)

        overrides.setattr(config, "getini", storage_ini)

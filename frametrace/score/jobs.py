"""One local MLX slot. A browser can reconnect while reading a slow drive."""

from sqlite3 import Error as DatabaseError
from threading import Lock, Thread
from time import monotonic
from uuid import uuid4


class Jobs:
    def __init__(self):
        self._items = {}
        self._lock = Lock()

    def active(self, pid, v):
        with self._lock:
            return next(
                (
                    ident
                    for (p, revision, ident), (_, item) in self._items.items()
                    if (p, revision) == (pid, v) and item["state"] == "running"
                ),
                None,
            )

    def read(self, pid, v, ident):
        with self._lock:
            start, item = self._items[pid, v, ident]
            return {"job": ident, "elapsed_s": int(monotonic() - start), **item}

    def start(self, pid, v, run, slot):
        ident = uuid4().hex
        key = (pid, v, ident)
        start = monotonic()
        with self._lock:
            if len(self._items) >= 32:
                del self._items[next(iter(self._items))]
            self._items[key] = (start, {"state": "running"})

        def work():
            item = {"state": "failed", "detail": "任务中断"}
            try:
                item = {"state": "complete", "track": run()}
            except (ValueError, KeyError) as e:
                item = {
                    "state": "failed",
                    "detail": str(e) if isinstance(e, ValueError) else "项目已不可用",
                }
            except (DatabaseError, RuntimeError, OSError, TypeError):
                item = {
                    "state": "failed",
                    "detail": "本机生成异常，请检查磁盘与本机运行环境",
                }
            finally:
                with self._lock:
                    self._items[key] = (
                        start,
                        {**item, "elapsed_s": int(monotonic() - start)},
                    )
                slot.release()

        try:
            Thread(target=work, name="ft-ace-local", daemon=False).start()
        except Exception:
            with self._lock:
                del self._items[key]
            raise
        return {"job": ident, "state": "running"}

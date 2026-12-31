"""Bounded picture measurements for local RGB8 scans. Intervals are half-open."""

import json
from bisect import bisect_right

from PIL import Image, ImageChops

from ..advisor.datafilm import check, code, integer, rows
from ..power_review.common import fields
from .visual import rect


def maximum(im):
    return max(hi for _, hi in im.getextrema())


class NearFreeze:
    """Delay only metadata until a run qualifies. Never queue entire frames."""

    def __init__(self, config, dest):
        fields(config, "min_frames tolerance")
        self.minimum = integer(config["min_frames"], 3, 240)
        self.limit = integer(config["tolerance"], 1, 32)
        self.dest = dest
        self.anchor = self.preview = None
        self.saved = False
        self.pending = []

    def observe(self, rec, im, cut):
        i = rec["frame"]
        black = "black" in rec["issues"]
        if (
            cut
            or black
            or self.anchor is None
            or maximum(ImageChops.difference(im, self.anchor)) > self.limit
        ):
            self.anchor = None if black else im
            self.start = i
            self.preview = None
            self.pending.append(rec)
            return self.flush()
        self.pending.append(rec)
        if not self.saved and self.preview is None and "freeze" not in rec["issues"]:
            self.preview = (i, im)
        if i - self.start + 1 < self.minimum:
            return ()
        for item in self.pending:
            if "freeze" not in item["issues"]:
                item["issues"].append("near_freeze")
                item["anchor"] = self.start
        if self.preview is not None:
            frame, picture = self.preview
            picture.save(self.dest / f"near_freeze-{frame}.png")
            self.saved = True
            self.preview = None
        return self.flush()

    def flush(self):
        pending, self.pending = self.pending, []
        return pending


class Track:
    """Interpolate in screen coordinates within shots, rounding half pixels up."""

    def __init__(self, keys, size, cuts, frames):
        canvas = Image.new("L", size)
        self.boxes = {}
        for key in rows(keys, 1, frames):
            fields(key, "frame box")
            i = integer(key["frame"], 0, frames - 1)
            check(i not in self.boxes, "保护框帧重复")
            self.boxes[i] = rect(key["box"], canvas)
        self.indices = sorted(self.boxes)
        check(self.indices == list(self.boxes), "保护框须按帧号递增")
        ends = {i - 1 for i in cuts if i} | {frames - 1}
        check(cuts | ends <= self.boxes.keys(), "每镜首尾帧须提供保护框")

    def at(self, i):
        if i in self.boxes:
            return self.boxes[i]
        pos = bisect_right(self.indices, i)
        a, b = self.indices[pos - 1], self.indices[pos]
        return tuple(
            (2 * ((b - i) * x + (i - a) * y) + b - a) // (2 * (b - a))
            for x, y in zip(self.boxes[a], self.boxes[b], strict=True)
        )


class Coverage:
    """Commit records in display order, including delayed near-freeze decisions."""

    def __init__(self, spec, frames, records, spans):
        self.frames = frames
        self.records, self.spans = records, spans
        cuts = sorted(
            integer(c, 0, frames - 1) for c in rows(spec.get("cuts", [0]), 1, 5000)
        )
        self.cuts = set(cuts)
        check(0 in self.cuts and len(cuts) == len(self.cuts), "缺少起始镜头或切点重复")
        self.shots = {
            start: self.window(start, end)
            for start, end in zip(cuts, [*cuts[1:], frames], strict=True)
        }
        self.events = {}
        self.openings = {}
        self.closings = {}
        event_bytes = 0
        for event in rows(spec.get("events", []), 0, 500):
            fields(event, "id start end")
            name = code(event["id"])
            check(name not in self.events, "事件代号重复")
            start = integer(event["start"], 0, frames - 1)
            end = integer(event["end"], start + 1, frames)
            event_bytes += (end - start) * (len(name.encode("utf8")) + 4)
            check(event_bytes <= 512 * 1024**2, "逐帧事件展开过大，请按镜拆分")
            self.events[name] = {"id": name, **self.window(start, end)}
            self.openings.setdefault(start, []).append(name)
            self.closings.setdefault(end, []).append(name)
        self.order = {name: i for i, name in enumerate(self.events)}
        self.active = {}
        self.runs = {}
        self.first = {}
        self.flagged = self.count = 0
        self.shot = None

    @staticmethod
    def window(start, end):
        return {"start": start, "end": end, "decoded": 0, "flagged_frames": 0}

    def close(self, flag, end):
        run = self.runs.pop(flag)
        self.spans.write(json.dumps({**run, "end": end}) + "\n")

    def write(self, records):
        for rec in records:
            i = rec["frame"]
            check(i == self.count, "帧序不连续")
            if i in self.cuts or i == self.frames:
                self.shot = self.shots.get(i)
            for name in self.closings.get(i, ()):
                del self.active[name]
            for name in self.openings.get(i, ()):
                self.active[name] = self.events[name]
            if i in self.openings:
                self.active = {
                    name: self.events[name]
                    for name in sorted(self.active, key=self.order.get)
                }
            flags = rec["issues"]
            if self.shot is None:
                flags.append("unmapped")
            start = self.shot["start"] if self.shot else None
            rec.update(shot_start=start, events=list(self.active))
            for window in (self.shot, *self.active.values()):
                if window is not None:
                    window["decoded"] += 1
                    window["flagged_frames"] += bool(flags)
            for flag in list(self.runs):
                if flag not in flags or i in self.cuts or i == self.frames:
                    self.close(flag, i)
            for flag in flags:
                self.first.setdefault(flag, i)
                self.runs.setdefault(
                    flag, {"issue": flag, "start": i, "shot_start": start}
                )
            self.flagged += bool(flags)
            self.count += 1
            self.records.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def finish(self):
        for flag in list(self.runs):
            self.close(flag, self.count)
        return {
            "shots": list(self.shots.values()),
            "events": list(self.events.values()),
            "decoded": self.count,
            "flagged_frames": self.flagged,
            "first": self.first,
        }

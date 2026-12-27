"""Stable identifiers per shot and per sentence, scoped to a project."""

from .production import compact, need, fingerprint
from difflib import SequenceMatcher
import re, json


def index_tracks(db, pid, v, p):
    db.execute(
        "create table if not exists ft86_node(pid text,v integer,uid text,parent text,kind text,body text,primary key(pid,v,uid),foreign key(pid,v) references revision(pid,v))"
    )
    entries = {}

    def add(key, parent, kind, body):
        need(
            key not in entries and (not parent or parent in entries),
            "轨道或素材引用悬空",
        )
        entries[key] = (parent, kind, compact(body))

    if p.kind == "film":
        from .media import FPS, RATE

        add("time", "", "clock", dict(fps=[FPS, 1], audio=RATE))
        for track in ("video", "titles", "audio", "evidence"):
            add("track/" + track, "time", "track", dict(name=track))
        prior = {}
        for uid, parent, body in db.execute(
            "select uid,parent,body from ft86_node where pid=? and v=? and kind='sentence'",
            (pid, v - 1),
        ):
            prior.setdefault(parent, []).append((uid, json.loads(body)))
        for s in p.shots:
            key = "cut/" + s.id
            add(
                key, "track/video", "shot", dict(source="shot/" + s.id, window=s.window)
            )
            add(
                "caption/" + s.id,
                "track/titles",
                "caption",
                dict(cut=key, caption=s.caption),
            )
            add(
                "quote/" + s.id,
                "track/evidence",
                "claim",
                dict(cut=key, source="knowledge/" + s.id),
            )
            add("media/" + s.id, key, "media", dict(source=s.asset, offset=s.in_frame))
            line = "voice/" + s.id
            add(line, "track/audio", "line", dict(cut=key))
            sentences = [t for t in re.split(r"(?<=[。？！!?])", s.narration) if t]
            old = sorted(prior.get(line, []), key=lambda it: it[1]["order"])
            keep = {}
            for a, b, n in SequenceMatcher(
                None, [x[1]["text"] for x in old], sentences, autojunk=False
            ).get_matching_blocks():
                for i in range(n):
                    keep[b + i] = old[a + i][0]
            for i, text in enumerate(sentences):
                add(
                    keep.get(i, line + "/" + fingerprint([v, i, text])[:20]),
                    line,
                    "sentence",
                    dict(order=i, text=text),
                )
    db.executemany(
        "insert or ignore into ft86_node values(?,?,?,?,?,?)",
        [(pid, v, k, *val) for k, val in entries.items()],
    )
    actual = {
        uid: (parent, kind, body)
        for uid, parent, kind, body in db.execute(
            "select uid,parent,kind,body from ft86_node where pid=? and v=?", (pid, v)
        )
    }
    need(actual == entries, "轨道来源变化或引用悬空")
    return len(entries)

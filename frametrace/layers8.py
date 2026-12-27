"""Rebuildable, immutable four-layer index. Source revisions remain authoritative."""

import json, sqlite3, tempfile, os
from pathlib import Path
from contextlib import closing
from .projects import Project
from .production import fingerprint, need, compact

layers = ("knowledge", "asset", "shot", "voice")


def install(db):
    for label in layers:
        db.execute(
            f"create table if not exists ft8_{label}(pid text,v integer,uid text,signature text,payload text,primary key(pid,v,uid),foreign key(pid,v) references revision(pid,v))"
        )
    db.execute(
        "create table if not exists ft8_edge(pid text,v integer,parent text,child text,primary key(pid,v,parent,child),foreign key(pid,v) references revision(pid,v))"
    )


def project_graph(pid, p):
    nodes = {}
    edges = []

    def add(layer, key, data, *sources):
        uid = layer + "/" + key
        need(uid not in nodes, "重复标识")
        nodes[uid] = dict(
            id=uid, layer=layer, payload=data, signature=fingerprint(data)
        )
        for source in sources:
            need(source in nodes, "引用悬空")
            edges.append([source, uid])
        return uid

    if p.kind == "cad":
        k = add(
            "knowledge",
            "sheet",
            dict(
                reference=p.reference,
                pins={k: v.model_dump() for k, v in p.pins.items()},
            ),
        )
        add(
            "asset",
            "part",
            dict(params=p.params, unit=p.params["unit"], title=p.title),
            k,
        )
    else:
        for s in p.shots:
            k = add(
                "knowledge", s.id, dict(quote=s.quote, source=s.source, origin=s.origin)
            )
            a = add(
                "asset", s.id, dict(file=s.asset, style=p.theme, in_frame=s.in_frame)
            )
            v = add(
                "voice",
                s.id,
                dict(
                    active=p.voice,
                    narration=s.narration,
                    wpm=s.wpm,
                    lexicon=s.lexicon,
                    lead=s.lead,
                    tail=s.tail,
                ),
                k,
            )
            add(
                "shot",
                s.id,
                dict(
                    title=s.title,
                    text=s.text,
                    motion=s.motion,
                    caption=s.caption,
                    window=s.window,
                    locked=s.locked,
                    note=s.note,
                ),
                k,
                a,
                v,
            )
    return dict(pid=pid, nodes=nodes, edges=edges)


def index(db, pid, v, p):
    install(db)
    graph = project_graph(pid, p)
    from .track_index import index_tracks

    index_tracks(db, pid, v, p)
    for layer in layers:
        actual = {
            x[0]
            for x in db.execute(
                f"select uid from ft8_{layer} where pid=? and v=?", (pid, v)
            )
        }
        need(
            actual <= {x["id"] for x in graph["nodes"].values() if x["layer"] == layer},
            "旧层存在无主对象",
        )
    for uid, item in graph["nodes"].items():
        name = "ft8_" + item["layer"]
        db.execute(
            f"insert or ignore into {name} values(?,?,?,?,?)",
            (pid, v, uid, item["signature"], compact(item["payload"])),
        )
        row = db.execute(
            f"select signature,payload from {name} where pid=? and v=? and uid=?",
            (pid, v, uid),
        ).fetchone()
        need(
            row[0] == item["signature"] == fingerprint(json.loads(row[1])),
            "旧索引与来源不一致，已停止",
        )
    db.executemany(
        "insert or ignore into ft8_edge values(?,?,?,?)",
        [(pid, v, a, b) for a, b in graph["edges"]],
    )
    observed = {
        tuple(e)
        for e in db.execute(
            "select parent,child from ft8_edge where pid=? and v=?", (pid, v)
        )
    }
    need(observed == {tuple(e) for e in graph["edges"]}, "引用关系不一致")
    return graph


def migrate(archive, target):
    from .vault import restore

    target = Path(target).absolute()
    need(not target.exists() and not target.is_symlink(), "不能覆盖已有工作区")
    target.parent.mkdir(parents=True, exist_ok=True)
    report = []
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        shadow = Path(tmp) / "workspace"
        meta = restore(archive, shadow)
        with closing(sqlite3.connect(shadow / "workspace.sqlite")) as db, db:
            db.execute("pragma foreign_keys=on")
            db.execute("begin immediate")
            for pid, v, body in db.execute(
                "select pid,v,body from revision order by pid,v"
            ):
                p = Project.model_validate_json(body)
                g = index(db, pid, v, p)
                report.append(
                    dict(
                        pid=pid,
                        v=v,
                        body=fingerprint(json.loads(body)),
                        graph=fingerprint(g),
                        unit=(p.params or {}).get("unit"),
                        holes=(p.params or {}).get("hole_count"),
                        origin=(p.params or {}).get("origin"),
                        fieldsAbsent=[
                            k
                            for k in ("unit", "hole_count", "origin")
                            if p.kind == "cad" and k not in p.params
                        ],
                    )
                )
            need(
                not db.execute("pragma foreign_key_check").fetchall(),
                "迁移后存在悬空记录",
            )
            need(
                db.execute("pragma integrity_check").fetchone()[0] == "ok",
                "迁移未通过完整性校验",
            )
        (shadow / "migration8.json").write_text(
            compact(dict(projects=meta["projects"], revisions=report))
        )
        need(not target.exists() and not target.is_symlink(), "目标已在使用")
        shadow.rename(target)
    return report


if __name__ == "__main__":
    import argparse

    args = argparse.ArgumentParser()
    args.add_argument("verified_backup")
    args.add_argument("new_folder")
    options = args.parse_args()
    print(
        len(migrate(options.verified_backup, options.new_folder)),
        "个修订已建立索引，切换 FT_HOME 前请复核迁移清单",
    )

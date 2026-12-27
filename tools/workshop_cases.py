"""Local inputs for the isolated studio catalog replay."""

import hashlib
import io
import json
import wave
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def dump(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


def image(kind):
    im = Image.new("RGB", (1280, 720), "#1e313e")
    dr = ImageDraw.Draw(im)
    dr.ellipse((410, 130, 870, 590), outline="white", width=20)
    if kind == "patched":
        dr.rectangle((590, 330, 670, 390), fill="orange")
    elif kind == "mask":
        im = Image.new("L", im.size)
        ImageDraw.Draw(im).rectangle((20, 20, 300, 300), fill=255)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return ("sample.png", buf.getvalue())


def pdf():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    page = w.add_blank_page(440, 240)
    s = DecodedStreamObject()
    s.set_data(b"BT /F1 12 Tf 20 90 Td (FLOW PUMP 200) Tj ET")
    page[NameObject("/Contents")] = w._add_object(s)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    buf = io.BytesIO()
    w.write(buf)
    return ("sheet.pdf", buf.getvalue())


def prepare(st, k):
    d, f = {}, {}
    today = date.today().isoformat()
    if k == "v101":
        f["source"] = image("base")
    if k == "v102":
        d.update(
            hash=st.data("v101")["sha256"],
            action="允许展示",
            proof="INTERNAL-SYNTHETIC",
            until=today,
        )
    if k == "v103":
        d["additional"] = st.data("v101")["sha256"]
    if k == "v104":
        d.update(query="FLOW")
        f["pdf"] = pdf()
    if k == "v112":
        d["allow"] = True
    if k == "v116":
        url = "/api/handoff/" + st.project(k) + "/1"
        state = st.api.get(url).raise_for_status().json()
        review = {
            "media": True,
            "technical": True,
            "rights": True,
            "until": today,
            "audience": "内部样例",
            "reviewer": "样例复核员",
            "sequence": state["sequence"],
            "artifact": state["artifact"],
        }
        st.api.post(url + "/review", json=review).raise_for_status()
        d.update(
            author="样例制作员",
            reviewer=review["reviewer"],
            audience=review["audience"],
            confirmed=True,
        )
    if k == "v117":
        d.update(token=st.data("v116")["token"], audience="内部样例")
    if k == "v118":
        d.update(token=st.data("v116")["token"], reason="演练结束", confirm=True)
    if k == "v200":
        d.update(checker="DEMO")
    if k == "v202":
        d.update(unit=True)
    if k == "v217":
        f["photo"] = image("base")
        d["confirm"] = True
    if k == "v218":
        d["confirm"] = True
    if k == "v219":
        d.update(
            receiver="演练甲",
            checker="演练乙",
            picture=st.data("v217")["sha256"],
            shape=st.data("v218")["sha256"],
            consent=True,
        )
    if k == "v300":
        d.update(frames=6, a=-30, b=-22, pitch=32, lift=34)
    if k == "v302":
        d.update(samples=2)
    if k == "v303":
        d.update(angles=[-36, 18])
    if k == "v313":
        d.update(n=3)
    if k == "v314":
        f.update(base=image("base"), candidate=image("patched"))
    if k == "v316":
        f.update(base=image("base"), A=image("patched"), mask=image("mask"))
        d.update(okA=True)
    if k == "v318":
        d.update(
            cues=[
                {"start": 0, "end": 3, "k": 0, "word": "中心孔"},
                {"start": 3, "end": 6, "k": 1, "word": "安装孔"},
            ]
        )
    return media(st, k, d, f, today)


def wav(st):
    buf = io.BytesIO()
    with wave.open(io.BytesIO(st.source("film", "narration.wav"))) as reader:
        pcm = reader.readframes(72000)
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 48000, len(pcm) // 2, "NONE", "NONE"))
        w.writeframes(pcm)
    return ("input.wav", buf.getvalue())


def media(st, k, d, f, today):
    if k == "v401":
        d["seconds"] = 26
    if k == "v403":
        d.update(actor="样例主讲", until=today, ok=True)
        f.update(wav=wav(st))
    if k == "v404":
        d.update(ok=True, take=st.data("v403")["sha256"])
    if k == "v405":
        d.update(mode="补丁", actor="样例主讲", rows=[st.data("v403")])
    if k == "v406":
        d["term"] = st.data("v402")["cues"][0]["text"][:2]
    if k == "v419":
        d.update(manifest=st.data("v418")["manifest"])
        f.update(package=("course.zip", st.artifact("v418", "course.zip").read_bytes()))
    if k == "v504":
        raw = st.source("film", "movie.mp4")
        f.update(movie=("movie.mp4", raw))
        d.update(
            sha=sha(raw),
            seconds=json.loads(st.source("film", "quality.json"))["seconds"],
        )
    if k == "v505":
        d.update(checked=True, reason="内部样例")
    if k == "v512":
        f["audio"] = wav(st)
        d["consent"] = True
    if k == "v513":
        d.update(
            events=[{"seq": i, "cause": "手动", "ms": i / 2} for i in range(1, 21)]
        )
    if k == "v514":
        d.update(
            events=[{"surface": "window", "consent": True, "reason": "失焦", "ms": 64}]
        )
    if k == "v516":
        a = {
            "status": "ok",
            "score": 79,
            "seconds": 50,
            "budget": 3,
            "source": sha(st.source("cad", "bundle.zip")),
        }
        d.update(
            panel="内部样例",
            pairs=[{"case": "sample", "A": a, "B": dict(a, status="failed")}],
        )
    if k == "v518":
        f["archive"] = ("source.zip", st.source("cad", "bundle.zip"))
    return advanced(st, k, d, f, today)


def pack(entries):
    from zipfile import ZipFile, ZipInfo

    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for name, raw in entries.items():
            z.writestr(ZipInfo(name), raw)
    return buf.getvalue()


def provision(st, k):
    import sqlite3
    from contextlib import closing

    from frametrace.enterprise8.team import provision

    if not hasattr(st, "keys"):
        st.keys = {}
    role = "owner" if k == "n080" else "maker"
    if role not in st.keys:
        with closing(sqlite3.connect(st.root / "workspace.sqlite")) as db, db:
            st.keys[role] = provision(db, st.project(k), "A", role, role)
    return ("isolated.ftpass", st.keys[role])


def advanced(st, k, d, f, today):
    if k == "n004":
        raw = "cad|v204|多阶轴|stepped shaft\ncad|MISS|xyz|xyz".encode()
        f.update(sheet=("review.psv", raw))
        d["expected"] = sha(raw)
    if k == "n011":
        event = next(
            row["编号"]
            for row in st.previous("n010")["result"]["rows"]
            if row["判定"] == "已放行"
        )
        d.update(event=event, recipient="SAMPLE", proof="演练")
    if k == "n012":
        job = st.api.post("/api/new", data={"kind": "flange"}).raise_for_status().json()
        st.relink_pid = job["pid"]
        f["source"] = image("base")
        d["apply"] = True
        proxy = (
            st.api.post(
                "/api/p/" + st.relink_pid + "/asset", files={"file": f["source"]}
            )
            .raise_for_status()
            .json()["key"]
        )
        job["data"]["reference"] = proxy
        st.api.put(
            "/api/p/" + st.relink_pid + "/1", json=job["data"]
        ).raise_for_status()
        scratch = st.root / st.relink_pid / "assets" / proxy
        f["source"] = ("proxy.png", scratch.read_bytes())
        scratch.unlink()  # only the synthetic upload created by this fixture
    if k == "n014":
        d.update(number="X-043", origin="样例图纸")
    if k in {"n017", "n018"}:
        raw = pack(
            {"cad.glb": st.source("cad", "model.glb"), "demo.txt": b"review sample"}
        )
        if st.industry:
            entries = {}
            for i, name in enumerate(("mine-check", "power-native", "bank-check")):
                path = st.industry / (name + ".json")
                if path.is_symlink() or path.stat().st_size > 1000000:
                    raise ValueError("核对本地报告目录")
                entries[f"case-{i}.txt"] = path.read_bytes()
                json.loads(entries[f"case-{i}.txt"])
            raw = pack(entries)
        if k == "n017":
            f["source"] = ("reports.zip", raw)
        else:
            f["target"] = ("other.zip", raw)
            d["apply"] = True
    if k == "n019":
        raw = st.source("film", "movie.mp4")
        if st.industry:
            path = st.industry / "candidates" / "Mine.mp4"
            if path.is_symlink() or path.stat().st_size > 12000000:
                raise ValueError("核对本地审片")
            raw = path.read_bytes()
        f["video"] = ("sample.mp4", raw)
    if k == "n023":
        d.update(reviewer="样例复审", until=today)
    if k == "n032":
        d.update(accept=True)
    if k == "n044":
        d.update(
            engineering="A", visual="B", rights="SAMPLE", until=today, consent=True
        )
    if k == "n046":
        base = st.data("n045")
        clip = next(c for c in base["document"]["cuts"] if not c["locked"])
        d.update(
            token=base["sha256"], head="-", ops=[{"action": "锁定", "id": clip["id"]}]
        )
    if k == "n048":
        d.update(consent=True)
    if k == "n055":
        d.update(samples=2, count=3, size="640")
    if k == "n058":
        d.update(actor="样例主讲", until=today, ok=True)
        f["wav1"] = wav(st)
    if k == "n059":
        d.update(review=True)
    if k == "n067":
        d.update(
            editor="A",
            reviewer="B",
            receipt="演练",
            **{f"c{n}": True for n in range(5)},
        )
    if k == "n071":
        d.update(confirmed=True)
    if k in {"n077", "n078", "n079", "n080"}:
        f["passcard"] = provision(st, k)
    if k == "n078":
        d.update(mode="认领")
    if k == "n079":
        f["item"] = image("base")
    return enterprise(st, k, d, f, today)


def video_inputs(size=128):
    import subprocess
    import tempfile

    files = {}
    with tempfile.TemporaryDirectory() as td:
        for key, col in (("source", "green"), ("candidate", "blue")):
            p = Path(td) / (key + ".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={col}:s={size}x{size // 2}:d=1:r=24",
                    "-c:v",
                    "libx264",
                    str(p),
                ],
                check=True,
                timeout=20,
            )
            files[key] = (p.name, p.read_bytes())
    mask = Image.new("L", (size, size // 2))
    mask.paste(255, (0, 0, size // 2, size // 2))
    b = io.BytesIO()
    mask.save(b, format="PNG")
    files["mask"] = ("mask.png", b.getvalue())
    return files


def enterprise(st, k, d, f, today):
    if k == "n082":
        f["file"] = ("demo.sse", b'data: {"id":"e","type":"agent.message"}\n\n')
    if k == "n084":
        st.api.post(
            st.base("n083") + "/run/n083",
            json={"action": "实付", "receipt": "DEMO-ONLY"},
        ).raise_for_status()
        raw = st.source("film", "movie.mp4")
        f.update(movie=("movie.mp4", raw))
        d.update(
            sha=sha(raw),
            seconds=json.loads(st.source("film", "quality.json"))["seconds"],
            sign="DEMO",
        )
    if k == "n086":
        f.update(
            rough=("base.glb", st.source("cad", "model.glb")),
            final=("shaft.glb", st.artifact("v204", "shaft.glb").read_bytes()),
        )
        d.update(source="sample", ticket="demo-1", span=64)
    if k == "n087":
        f.update(video_inputs())
        d.update(review="DEMO", channel="synthetic")
    if k == "n088":
        from array import array

        name, raw = wav(st)
        with wave.open(io.BytesIO(raw)) as src:
            samples = array("h", src.readframes(src.getnframes()))
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            w.writeframes(array("h", (v // 2 for v in samples)).tobytes())
        f.update(a=(name, raw), b=("half.wav", b.getvalue()))
        d.update(
            consent=True,
            votes=[
                {
                    "provider": "DEMO" + str(i),
                    "ticket": "demo",
                    "version": "1",
                    "clarity": 4,
                    "errors": i,
                    "cents": 0,
                }
                for i in range(2)
            ],
        )
    if k == "n089":
        import struct

        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setparams((2, 2, 16000, 0, "NONE", "NONE"))
            w.writeframes(
                b"".join(
                    struct.pack(
                        "<hh", 4000 if 30 <= i < 38 else 0, 4000 if i < 52 else 0
                    )
                    * 160
                    for i in range(200)
                )
            )
        f.update(audio=("probe.wav", b.getvalue()))
        d["consent"] = True
    if k == "n091":
        r = (
            st.api.post(st.base(k) + "/run/n091", json={"consent": True})
            .raise_for_status()
            .json()
        )
        d.update(event="预览", consent=True, revision=r["result"]["data"]["epoch"])
        f.update(image=image("base"))
    if k == "n093":
        raw = (st.root.parent / "seed.zip").read_bytes()
        d.update(sha=sha(raw), trusted=True)
        f.update(archive=("seed.zip", raw))
    if k in {"n095", "n097", "n098", "n099", "n100", "x601"}:
        raw = pack(
            {
                "tools/workshop_cases.py": Path(__file__).read_bytes(),
                "tools/workshop_probe.py": Path(__file__)
                .with_name("workshop_probe.py")
                .read_bytes(),
            }
        )
        h = sha(raw)
        if k in {"n095", "n100"}:
            f["archive"] = ("demo.zip", raw)
        else:
            d["build"] = h
        if k == "n098":
            from frametrace.production import defaults
            from frametrace.studio_ops import n098

            d.update(defaults(n098.SPEC))
            d = json.loads(dump(d))
            d.update(build=h, expert="DEMO")
            j = sha(image("base")[1])
            d["mine"][0].update(sha=h, actual=7)
            d["power"][0].update(old=h, new=j, rebuild=j)
            d["power"].append(dict(d["power"][0], old=j, affected=False, id="A"))
            d["finance"][0].update(source=h, display=h, quiz=h)
            d["finance"].append(dict(d["finance"][0], role="讲师", id="B"))
        if k == "n099":
            from frametrace.production import defaults
            from frametrace.studio_ops import n099

            d["cases"] = json.loads(dump(defaults(n099.SPEC)["cases"]))
            d["cases"][0].update(
                prompt=sha(b"DEMO"),
                ours=sha(image("base")[1]),
                other=sha(image("patched")[1]),
            )
        if k == "n100":
            d.update(owner="DEMO")
            for i, field in enumerate(["first", "second"], 1):
                log = {
                    "run": i,
                    "start": f"2026-01-0{i}T10:00Z",
                    "end": f"2026-01-0{i}T11:00Z",
                    "platform": "mac",
                    "build": h,
                    "scope": "core",
                    "dependencies": sha(b"synthetic"),
                    "tests": [{"id": "demo", "status": "fail"}],
                }
                f[field] = (field + ".json", dump(log))
    return expanded(st, k, d, f, today)


def expanded(st, k, d, f, today):
    if k == "x202":
        d.update(
            candidate=st.data("x201")["id"], reason="内置图纸复录规则测试", release=True
        )
    if k == "x209":
        f["observed"] = (
            "markers.json",
            st.artifact("x208", "markers.json").read_bytes(),
        )
    if k == "x213":
        d.update(
            candidate=st.data("x212")["id"], basis="内置三视图规则测试", approved=True
        )
    return platforms(st, k, d, f)


def platforms(st, k, d, f):
    from frametrace.production import defaults

    if k == "x502":
        order = "DEMO-TEXT"
        st.api.post(
            st.base("n083") + "/run/n083", json={"order": order}
        ).raise_for_status()
        d.update(
            order=order,
            authorization="demo",
            title="本机核对",
            prompt="仅限离线检查，不发送。",
        )
    if k == "x503":
        job = (
            st.api.post("/api/new", data={"kind": "film", "text": "核对局部替换。"})
            .raise_for_status()
            .json()
        )
        st.relink_pid = job["pid"]
        f.update(video_inputs(1280))
        url = "/api/p/" + st.relink_pid
        proxy = (
            st.api.post(url + "/asset", files={"file": f["source"]})
            .raise_for_status()
            .json()["key"]
        )
        job["data"]["shots"][0]["asset"] = proxy
        st.api.put(url + "/1", json=job["data"]).raise_for_status()
        f["source"] = (
            "proxy.mp4",
            (st.root / st.relink_pid / "assets" / proxy).read_bytes(),
        )
        d.update(
            review="DEMO",
            version="local",
            channel="synthetic",
            tracks=[
                {
                    "id": "tag",
                    "keys": [
                        [0, 640, 8, 670, 24],
                        [11, 690, 8, 720, 24],
                        [23, 740, 8, 770, 24],
                    ],
                }
            ],
        )
    if k == "x504":
        from frametrace.studio_ops import x504

        f.update(a=image("base"), b=image("patched"))
        d.update(
            consent=True,
            brief="演练试片",
            sources=[
                dict(r, provider="DEMO" + str(i), version="local", license="SAMPLE")
                for i, r in enumerate(defaults(x504.SPEC)["sources"])
            ],
        )
    if k == "x505":
        from frametrace.studio_ops import x505

        d.update(
            lock=st.data("x504")["lock"],
            votes=[
                dict(v, primary=4, secondary=3) for v in defaults(x505.SPEC)["votes"]
            ],
        )
    if k == "x506":
        from frametrace.studio_ops import x506

        row = {
            "provider": "tripo-studio",
            "account": "demo",
            "remote": "mock",
            "job": "job1",
            "sha256": sha(image("base")[1]),
        }
        csv = (
            ",".join(x506.HEADER) + "\ntripo-studio,demo,mock,demo1,charge,35,credit,\n"
        ).encode()
        f.update(
            orders=("orders.json", dump([row])),
            statement=("statement.csv", csv),
            source=("source.csv", b"Demo invoice\n" + csv),
        )
    return d, f

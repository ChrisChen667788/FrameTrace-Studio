"""Fixture-specific checks. Never infer live acceptance from these local rules."""

import math
from collections import Counter
from itertools import combinations, pairwise
from zipfile import ZipFile

from PIL import Image


def near(a, b, tol=1e-5):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=tol)


def volume(folder):
    """Open the archived STEP again independently from the stored tool response."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    if (
        reader.ReadFile(str(next(folder.glob("*.step")))) != IFSelect_RetDone
        or reader.TransferRoots() < 1
    ):
        return -1
    shape = reader.OneShape()
    if not BRepCheck_Analyzer(shape).IsValid():
        return -1
    mass = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, mass)
    return mass.Mass()


def engineering(key, data, rows, inputs, folder, prior):
    """Re-evaluate this seed case using independent invariants and linked receipts."""
    for rule in (
        mechanics,
        film,
        assembly,
        production,
        delivery,
        extended,
        knowledge,
        artifacts,
    ):
        checked = rule(key, data, rows, inputs, folder, prior)
        if checked is not None:
            return checked
    return None


def mechanics(k, d, r, i, p, prior):
    if k == "v201":
        return (
            d["fields"]
            == {
                "bore_diameter": 64,
                "hole_count": 8,
                "hole_diameter": 11,
                "outer_diameter": 140,
                "pitch_diameter": 108,
                "thickness": 16,
            }
            and not d["issues"]
        )
    if k == "v203":
        return len(r) == 2 and not d["issues"] and all(x["复核"] == "一致" for x in r)
    if k in {"v204", "v205", "v206", "v213"}:
        if k == "v204":
            expected = math.pi / 4 * (24**2 * 24 + 38**2 * 8 + 30**2 * 32 - 10**2 * 64)
        elif k == "v205":
            expected = 120 * 78 * 12 - math.pi * (8**2 * 8 + 5**2 * 12)
        elif k == "v206":
            if len(r) != 8 or not all(
                near(math.hypot(pt["X"], pt["Y"]), 54) and pt["孔径 mm"] == 12
                for pt in r
            ):
                return False
            # Integral of the circular notch using the actual centre spacing.
            notch = (
                9 * math.acos(3 / 138)
                + 69**2 * math.acos(1 - 9 / (2 * 69**2))
                - 1.5 * math.sqrt(138**2 - 9)
            )
            expected = 2 * (math.pi * (69**2 - 32.5**2 - 8 * 6**2) - notch)
        else:
            expected = sum(math.prod(x["box"]) for x in i["parts"])
        return (
            not d["manufacturing_approved"]
            and d["solids"] == (5 if k == "v213" else 1)
            and near(d["volume_mm3"], expected)
            and near(volume(p), expected)
        )
    if k == "v207":
        for key, t in (("cold", 0), ("hot", 60)):
            for side, observed in zip((-1, 1), d[key], strict=True):
                actual = sum(
                    (a["sign"] * a["value"] + side * a["tol"])
                    * (1 + a["alpha"] * 1e-6 * t)
                    for a in i["chain"]
                )
                if not near(actual, observed, 1e-7):
                    return False
        return d["hot"][0] < d["cold"][0]
    if k == "v208":
        return (
            d["vertex_count"] == sum(x["顶点"] for x in r) > 0
            and d["scale"] is None
            and all(x["局部包围尺寸 mm"] == "未核准" for x in r)
        )
    if k == "v209":
        return Counter(x["part"] for x in i["parts"]) == {
            x["件号"]: x["数量"] for x in r
        } and sum(x["volume"] for x in d["world"]) == sum(
            math.prod(x["box"]) for x in i["parts"]
        )
    if k == "v210":
        pairset = {frozenset((x["实例 A"], x["实例 B"])) for x in r}
        return (
            pairset
            == {frozenset(t) for t in combinations([x["id"] for x in i["parts"]], 2)}
            and len(pairset) == len(r)
            and all(x["相交 mm³"] == 0 for x in r)
        )
    if k == "v211":
        return (
            len(r) == 1
            and r[0]["相交对象"] == "RIGHT"
            and near(r[0]["开始 t"] * 145, 68)
            and near(r[0]["结束 t"] * 145, 120)
        )
    if k == "v212":
        return len(d["instances"]) == 5 and all(
            all(
                near(x + y, z)
                for x, y, z in zip(t["exploded"], t["restore"], t["home"], strict=True)
            )
            for t in d["instances"]
        )
    if k in {"v214", "v216"}:
        return (
            d["value"] == (d["low"] + d["high"]) / 2 == 5
            and d["unit"] == "MPa"
            and d["tip"] == [400, 125]
            and d["angle_deg"] == 270
            and (k == "v214" or d["core_sha256"] == prior("v214")["core_sha256"])
        )
    if k == "v215":
        return (
            d["accepted"]
            and d["actual"] == prior("v214")["value"] == d["expected"]
            and d["delta"] == 0
        )
    if k == "v217":
        with Image.open(p / "redacted.png") as im:
            return (
                d["masked"] == (180 - 10) * (65 - 10)
                and im.getpixel((11, 11)) != im.getpixel((1, 1))
                and im.getpixel((11, 11)) == im.getpixel((179, 64))
            )
    if k == "v218":
        return d["solids"] == len(r) == 2 and len({x["编号"] for x in r}) == 2
    if k == "v219":
        with ZipFile(p / "appearance.zip") as z:
            return (
                not d["signed"]
                and len(z.namelist()) == 3
                and set(z.namelist()) == {x["文件"] for x in r}
                and all(len(z.read(x["文件"])) == x["字节"] for x in r)
            )
    if k == "v300":
        return [t["frame"] for t in d["track"]] == list(range(6)) and all(
            math.dist(t["eye"], t["at"]) > 0 and t["lens"] == 62 for t in d["track"]
        )
    if k == "v301":
        return (
            d["track"] == prior("v300")["track"]
            and d["mesh_sha256"] == prior("v208")["sha256"]
        )
    if k in {"v302", "v319"}:
        video = d["video"]
        return (
            int(video["nb_read_frames"]) == len(prior("v300")["track"])
            and video["width"] == 960
            and video["height"] == 540
            and video["avg_frame_rate"] == "24/1"
        )
    if k == "v303":
        import hashlib

        return [x["方位 °"] for x in r] == [-36, 18] and all(
            hashlib.sha256((p / f"view_{j + 1:04d}.png").read_bytes()).hexdigest()
            == x["SHA-256"]
            for j, x in enumerate(r)
        )
    if k == "v304":
        return (
            d["vertices"] == prior("v208")["vertex_count"]
            and not d["measured"]
            and not d["external"]
        )
    if k == "v305":
        return (
            all(near(a * 70, b) for a, b in zip(d["key"], d["key_mm"], strict=True))
            and d["power"] == i["power"]
        )
    if k == "v306":
        return len(r) == 6 and all(
            row["近界 mm"] < row["物距 mm"] < row["远界 mm"]
            and near(row["水平视角 °"], math.degrees(2 * math.atan(18 / 62)), 0.001)
            for row in r
        )
    if k == "v307":
        return (
            len(r) == 6
            and all(0 <= min(row[t + " %"] for t in "左右上下") for row in r)
            and not d["bad"]
        )
    if k == "v309":
        return (
            len(r) == 5
            and all(t["角速 °/s"] >= 0 for t in r)
            and d["bad"] == sum(bool(t["提示"]) for t in r) == 1
        )
    if k == "v310":
        for frame, t in zip(r, prior("v300")["track"], strict=True):
            x, y, z = t["eye"]
            if frame["frame"] != 1001 + t["frame"] or not all(
                near(frame[a + "_cm"] * 10, b)
                for a, b in zip("xyz", (-z, x, y), strict=True)
            ):
                return False
        return not d["ue_verified"]
    if k == "v311":
        return (
            len(r) == 6
            and all(x["最大误差 px"] < 0.001 and x["通过"] for x in r)
            and not d["ue_verified"]
        )
    if k == "v313":
        return d["frames"] == [0, 2, 5]
    if k == "v314":
        return (
            d["changed"] == 81 * 61
            and d["outside"] == 0
            and d["base"] != d["candidate"]
        )
    if k == "v315":
        with Image.open(p / "protect.png") as im:
            return near(
                1 - im.convert("L").histogram()[0] / math.prod(im.size), d["coverage"]
            )
    if k == "v316":
        return d["accepted"] == "A" and r[0]["保护区变化 px"] == 0 and not d["issued"]
    if k == "v318":
        return d["track"] == prior("v300")["track"] and [
            f for c in d["cues"] for f in range(c["start"], c["end"])
        ] == list(range(6))

    return None


def film(k, d, r, i, p, prior):
    if k == "v400":
        return (
            [x["镜头"] for x in r] == ["S01", "S02", "S03", "S04"]
            and len({x["出处"] for x in r}) == 4
            and all(x["送读"] for x in r)
        )
    if k == "v401":
        return (
            sum(x["新时长帧"] for x in r) == d["frames"] == 26 * 24
            and d["samples"] == 26 * 48000
            and all(x["新时长帧"] - x["原时长帧"] == x["新增停留帧"] >= 0 for x in r)
        )
    if k in {"v402", "n057"}:
        cues = d["cues" if k == "v402" else "lines"]
        return (
            len(cues) == 4
            and all(
                c["first_sample"] == 2000 * c["start"]
                and c["samples"] == (c["end"] - c["start"]) * 2000 > 0
                for c in cues
            )
            and all(a["end"] <= b["start"] for a, b in pairwise(cues))
        )
    if k in {"v403", "v404", "v411", "v512", "n059"}:
        import wave

        wav = {
            "v403": "take",
            "v404": "master",
            "v411": "normalized",
            "v512": "recording",
            "n059": "mix",
        }[k]
        with wave.open(str(p / (wav + ".wav"))) as handle:
            if handle.getframerate() != 48000 or handle.getnframes() != (
                72000 if k in {"v403", "v512"} else 1144000
            ):
                return False
        if k == "v403":
            return d["key"] == prior("v402")["cues"][0]["key"] and d["samples"] == 72000
        if k == "v404":
            return d["before"] != d["after"] and d["take"] == prior("v403")["sha256"]
        if k == "v411":
            return (
                d["ok"]
                and abs(d["after"]["input_i"] - i["target"]) < 0.5
                and d["after"]["input_tp"] <= i["peak"] + 0.1
            )
        if k == "n059":
            return d["sheet"] == prior("n057")["sha256"]
        return d["seconds"] == 1.5 and r[0]["样点"] == 72000
    if k == "v405":
        return not d["blocked"] and len(r) == 4 and r[0]["状态"] == "登记相符"
    if k == "v406":
        return (
            d["term"] in r[0]["原句"]
            and d["sample"] == 2000 * d["start"] + r[0]["帧内偏移样点"]
            and d["start"] < d["end"]
        )
    if k == "v407":
        return d == prior("v406") and (p / "highlight.mp4").is_file()
    if k == "v408":
        return d["cut"] == 135 and d["range"] == [130, 141]
    if k == "v410":
        return (
            d["frames"] == sum(c["frames"] for c in prior("n045")["document"]["cuts"])
            and not d["spans"]
        )
    if k == "v413":
        return near(
            sum(x["本次元"] + x["转场附加元"] for x in r), d["estimated"], 0.005
        ) and near(d["cold"] - d["estimated"], d["saved"], 0.005)
    if k == "v414":
        return not d["issues"] and all(
            c["start"] == x["校正起帧"] and c["end"] == x["校正出帧"]
            for c, x in zip(prior("v402")["cues"], r, strict=True)
        )
    if k == "v415":
        return (
            d["played"]
            and d["main"] == 30 * 60 * 24
            and d["extra"] == 30 * 24
            and d["total"] == d["main"] + d["extra"]
        )
    if k == "v416":
        return (
            d["at"] == 48
            and d["extra"] == prior("n045")["document"]["cuts"][0]["frames"]
        )
    if k == "v417":
        return (
            d["count"] == len(r) == 1
            and r[0]["依据"] == "S01"
            and r[0]["题号"] == "Q01"
        )
    if k == "v418":
        with ZipFile(p / "course.zip") as z:
            return (
                all(z.getinfo(x["文件"]).file_size == x["字节数"] for x in r)
                and len(r) == 7
                and not d["source"]
            )
    if k == "v419":
        return (
            d["main"]
            and d["complete"]
            and len(d["status"]) == 7
            and set(d["status"].values()) == {"一致"}
            and d["source"] == "未承诺"
        )
    if k == "v500":
        return len(r) == 1 and r[0]["成员"] == d["member"] and r[0]["状态"] == "有效"
    if k == "v501":
        return (
            d["active"]
            and r[0]["持有人"] == prior("v500")["member"]
            and r[0]["工单"] == "JOB-01"
        )
    if k in {"v502", "v505"}:
        return d["cap"] == d["held"] + d["paid"] + d["available"] == 10000 and (
            d["held"] == 800 and d["paid"] == 0
            if k == "v502"
            else d["paid"] == 600
            and d["held"] == 0
            and prior("v502")["held"] - d["paid"] == r[0]["本次新增释放分"]
        )
    if k == "v503":
        return (
            [x["序号"] for x in r] == [1, 2]
            and d["events"] == 2
            and not d["failed"]
            and not d["gaps"]
            and not d["accepted"]
        )
    if k == "v504":
        return (
            near(d["seconds"], 572 / 24)
            and d["audio"]
            and d["sha256"] == i["sha"]
            and not d["customer_approved"]
            and d["width"] == 1280
        )
    if k == "v506":
        return (
            not d["disputed"]
            and r[0]["本地分"] == prior("v505")["paid"] == r[0]["账单分"]
            and r[0]["账单减本地分"] == 0
        )
    if k == "v507":
        return (
            d["enabled"]
            and r[0]["扩展"] == i["plugin"]
            and r[0]["权限"] == "plot.png"
            and r[0]["范围"] == "仅本项目"
        )
    if k == "v508":
        return [(x["项目"], x["数值"]) for x in r] == [
            (x["name"], x["value"]) for x in i["series"]
        ]
    if k == "v511":
        return (
            r[0]["参数"] == "thickness"
            and r[0]["建议 mm"] == 1.8 * 10
            and r[0]["旧值 mm"] == 16
        )
    if k == "v513":
        x = sorted(a["ms"] for a in i["events"])
        return (
            d["p95"] == x[math.ceil(0.95 * len(x)) - 1]
            and d["p50"] == x[math.ceil(0.5 * len(x)) - 1]
            and d["peak"] == max(x)
        )
    if k == "v514":
        return (
            not d["retained_pixels"]
            and r[0]["结束状态"] == "失焦"
            and not any(p.iterdir())
        )
    if k == "v515":
        return (
            not d["qualified"]
            and all(x["目标"] == x["实际"] for x in r)
            and all(not s["enough"] for s in d["languages"].values())
        )
    if k == "v516":
        return (
            d["failedB"] == 1
            and d["A"] == 1
            and d["B"] == 0
            and r[0]["B 状态"] == "failed"
        )
    if k == "v517":
        return (
            d["database_ok"] and not d["missing"] and d["checked"] > 0 and not d["busy"]
        )
    if k == "v518":
        return d["count"] == len(r) and any(
            x["类型"] == ".glb" and "未检查" in x["需复查"] for x in r
        )
    return None


def assembly(k, d, r, i, p, prior):
    if k == "n030":
        return (
            all(d["params"][key] == v for key, v in prior("v201")["fields"].items())
            and {x["字段"]: x["值"] for x in r} == prior("v201")["fields"]
        )
    if k == "n031":
        return (
            d["candidate"] == prior("n030")["id"]
            and all(not t["difference"] for t in d["fields"].values())
            and d["state"] == "review"
        )
    if k == "n033":
        return (
            len(r) == 10
            and sum(
                t["internal"] and t["d"] == 11 and near(math.hypot(t["x"], t["y"]), 54)
                for t in r
            )
            == 8
        )
    if k == "n034":
        expected = (140**2 - 64**2 - 8 * 11**2) * math.pi * 4
        return near(volume(p), expected) and near(d["report"]["volume_mm3"], expected)
    if k == "n035":
        return (
            d["passed"]
            and not d["manufacturing_approved"]
            and len(d["measurements"]) == 10
            and all(
                max(abs(v) for v in t["delta"].values()) <= d["epsilon"]
                for t in d["measurements"]
            )
        )
    if k == "n036":
        return (
            not d["manufacturing_approved"]
            and not d["observed"]
            and all(t["判定"] == "未实测" and t["实测"] is None for t in r)
        )
    if k == "n037":
        return Counter(x["part"] for x in d["items"]) == {
            t["件号"]: t["数量"] for t in r
        }
    if k == "n038":
        return (
            d["assembly"] == prior("n037")["id"]
            and len(d["frames"]) == 25
            and all(
                len(t) == 3 and all(near(math.hypot(*s["q"]), 1) for s in t.values())
                for t in d["frames"]
            )
        )
    if k == "n039":
        return (
            not d["solid_test"]
            and len(d["incomplete"]) == 2
            and d["motion"] == prior("n038")["id"]
            and near(d["step"], 1 / 24)
        )
    if k == "n040":
        return (
            d["proxy"]
            and d["motion"] == prior("n038")["id"]
            and d["max_abs_error"] < 1e-5
            and d["items"] == prior("n037")["items"]
        )
    if k == "n042":
        return near(d["angle"], 135 + 270 * 0.62) and 0 < d["offset_mm"] < 0.2
    if k == "n043":
        return len(r) == 3 and all(
            abs(x["reading"] - 62) < 0.5 and x["passed"] for x in r
        )
    if k == "n045":
        cuts = d["document"]["cuts"]
        return (
            cuts[0]["start"] == 0
            and cuts[-1]["end"] == 572
            and all(c["end"] - c["start"] == c["frames"] > 0 for c in cuts)
            and all(a["end"] == b["start"] for a, b in pairwise(cuts))
        )
    if k == "n049":
        return d["affected"] == [c["id"] for c in prior("n045")["document"]["cuts"]]
    if k == "n050":
        return (
            d["overlay"]["frames"] == 135
            and len(r) == 7
            and all(0 <= t["入帧"] < 135 for t in r)
        )
    if k == "n051":
        a = d["reading"]
        return (
            near(a["units"] * 24 / a["frames"], a["units_per_second"], 0.001)
            and min(d["contrast"].values()) >= 4.5
            and d["ready"]
        )
    if k == "n053":
        return len(d["rig"]["track"]) == 72 and not d["jumps"] and d["rig"]["fps"] == 24
    if k == "n054":
        return (
            d["rig"] == prior("n053")["sha256"]
            and len(d["trace"]) == 72
            and d["clear"]
            and all(min(t["uv"]) >= 0 and max(t["uv"]) <= 1 for t in d["trace"])
        )
    if k == "n058":
        return (
            len(d["takes"]) == 1
            and d["takes"][0]["samples"] == 72000
            and d["takes"][0]["key"] == prior("n057")["lines"][0]["key"]
            and d["ready"]
        )

    return None


def production(k, d, r, i, p, prior):
    if k == "n044":
        with ZipFile(p / "shell.zip") as z:
            return (
                z.namelist() == ["shell.glb"]
                and z.read("shell.glb")[:4] == b"glTF"
                and len(set(d["reviewers"].values())) == 3
            )
    if k == "n047":
        import csv

        with (p / "cut-list.csv").open(encoding="utf-8-sig") as fp:
            records = list(csv.reader(fp))
        return len(records) == 5 and all(
            c["id"] in record
            for c, record in zip(
                prior("n045")["document"]["cuts"], records[1:], strict=True
            )
        )
    if k == "n048":
        with ZipFile(p / "timeline.zip") as z:
            content = z.read("chapter-001.json").decode()
            return set(z.namelist()) == {"chapter-001.json", "index.json"} and all(
                c["id"] in content for c in prior("n045")["document"]["cuts"]
            )
    if k == "n052":
        with ZipFile(p / "rgba.zip") as z:
            if set(z.namelist()) != {
                "overlay.json",
                *(f"{n:06}.png" for n in range(135)),
            }:
                return False
            with z.open("000067.png") as file, Image.open(file) as im:
                return im.mode == "RGBA" and im.getchannel("A").getextrema() == (0, 255)
    if k in {"n055", "n056", "n068", "x405"}:
        import json
        import subprocess

        filename = {
            "n055": "shot",
            "n056": "tracked",
            "n068": "draft",
            "x405": "proxy",
        }[k] + ".mp4"
        media = p / filename
        info = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mov",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=nb_frames,width,height,avg_frame_rate",
                    "-of",
                    "json",
                    str(media),
                ],
                timeout=20,
            )
        )
        stream = info["streams"][0]
        if (
            int(stream["nb_frames"]) != (3 if k in {"n055", "n056"} else 572)
            or stream["avg_frame_rate"] != "24/1"
        ):
            return False
        if k == "x405":
            return stream["height"] == 360 and media.stat().st_size == d["bytes"]
        if k == "n068":
            return not d["approved"]
        return stream["width"] == 640
    return None


def delivery(k, d, r, i, p, prior):
    if k == "n060":
        return (
            d["ready"]
            and len(d["anchors"]) == 1
            and all(
                t["corrected"] * 2000 == t["sample"] and not t["review"]
                for t in d["anchors"]
            )
        )
    if k == "n061":
        return len(d["plan"]["nodes"]) == 4 and d["plan"]["frames"] == sum(
            t["frames"] for t in prior("n045")["document"]["cuts"]
        )
    if k == "n062":
        return (
            not d["pending"]
            and len(d["cache"]) == 4
            and {f.stem for f in p.glob("*.mp4")} == set(d["cache"])
        )
    if k == "n063":
        import hashlib

        return (
            d["plan"] == prior("n061")["sha256"]
            and hashlib.sha256((p / "cut.mp4").read_bytes()).hexdigest() == d["sha256"]
        )
    if k == "n064":
        return d["verified"] == prior("n063")["sha256"]
    if k == "n066":
        return (
            d["master"] == prior("n065")["sha256"]
            and not d["issues"]
            and not d["required"]
        )
    if k == "n067":
        return (
            d["editor"] != d["reviewer"]
            and d["scope"] == "内部审片"
            and d["master"] == prior("n066")["master"]
        )
    if k == "n069":
        return (
            d["combined"] == d["frames"] + d["length"] == 707
            and d["length"] == d["at"] == 135
            and len(d["segments"]) == 3
        )
    if k == "n070":
        with ZipFile(p / "player.zip") as z:
            return d["insert"] and {
                "movie.mp4",
                "extra.mp4",
                "captions.vtt",
                "index.html",
            }.issubset(z.namelist())
    if k == "n071":
        return (
            d["manifest"]["role"] == "学员"
            and set(d["manifest"]["files"]) == {"practice.html", "player.zip"}
            and not d["manifest"]["missing"]
        )
    if k == "n072":
        return d["decoded"] and not any(
            (d["missing"], d["source_present"], d["rebuilt"], d["other_machine"])
        )
    if k == "n073":
        x = d["exchange"]
        return (
            x["end_exclusive"] - x["start"]
            == len(x["keys"])
            == len(prior("n053")["rig"]["track"])
            and x["fps"] == 24
        )
    if k == "n074":
        return (
            not d["ue_verified"]
            and d["peak"] < 1e-5
            and d["count"] == len(prior("n073")["exchange"]["keys"]) * 24
        )
    if k == "n075":
        return not d["ue_verified"] and d["projection"] == prior("n074")["sha256"]
    if k == "n076":
        return (
            not d["ue_verified"]
            and not d["receipt"]
            and d["count"] == 0
            and d["bundle"] == prior("n075")["sha256"]
        )
    if k == "n077":
        return (
            d["role"] == "maker"
            and r[0]["团队"] == i["tenant"]
            and r[0]["角色"] == "制作"
        )
    if k == "n078":
        return (
            d["active"]
            and d["version"] == i["version"] + 1
            and r[0]["状态"] == "制作"
            and r[0]["工单"] == i["job"]
        )
    if k == "n079":
        return (
            d["state"] == "送审"
            and d["version"] == prior("n078")["version"] + 1
            and d["sha256"] == i["item"]["sha256"]
            and not d["reviewer"]
        )
    if k == "n080":
        return (
            d["count"] == len(r) == 3
            and [x["序号"] for x in r] == [1, 2, 3]
            and len({x["摘要"] for x in r}) == 3
            and r[-1]["摘要"] == d["head"]
        )
    if k == "n081":
        return (
            r[0]["正文字符"] == len(i["prompt"])
            and r[0]["预占分"] == i["hold"]
            and not d["sent"]
        )
    if k == "n082":
        return (
            r[0]["事件"] == "e" and r[0]["内容版本"] == d["new"] == 1 and not d["more"]
        )
    if k == "n083":
        return (
            d["held"] + d["paid"] + d["free"] == i["cap"]
            and d["held"] == i["amount"]
            and d["paid"] == 0
        )
    if k == "n084":
        return (
            d["order"] == prior("n081")["order"]
            and d["cents"] == prior("n083")["held"]
            and d["per_minute"] == round(d["cents"] * 60 / d["seconds"], 2)
        )
    if k == "n085":
        return (
            not d["sent"] and d["pick"]["渠道"] == "本地" and d["pick"]["预占分"] == 0
        )
    if k == "n088":
        return (
            d["pick"] == "a"
            and r[0]["错读"] == 0
            and r[1]["错读"] == 1
            and r[0]["秒数"] == r[1]["秒数"] == 1.5
        )
    if k == "n090":
        return (
            d["proposal"]["before"] == 16
            and d["proposal"]["after"] == 18
            and not d["written"]
            and d["proposal"]["unit"] == "mm"
        )
    if k == "n091":
        with Image.open(p / "redacted.png") as im:
            return im.getpixel((0, 0)) == (0, 0, 0) and im.getpixel((50, 26)) != (
                0,
                0,
                0,
            )
    if k == "n096":
        return (
            d["frames"] == 25
            and set(d["tools"]) == {"ffmpeg", "ffprobe"}
            and d["ms"] > 0
        )
    if k == "n097":
        return (
            not d["passed"]
            and len(r) == len(i["matrix"])
            and all(x["记录"] == 0 < x["计划"] for x in r)
        )
    if k == "n099":
        return (
            not d["passed"]
            and set(d["order"]) == {x["id"] for x in i["cases"]}
            and set(d["order"].values()) <= {"A", "B"}
        )
    return None


def extended(k, d, r, i, p, prior):
    if k == "x101":
        return len(r) == 2 and all(
            x["摘录"] == prior("n021")["targets"][x["结论"]]["quote"]
            and x["摘录"] in x["朗读"]
            and x["入帧"] < x["出帧"]
            for x in r
        )
    if k == "x102":
        return len(r) == 2 and all(
            "答案" not in t and "依据" not in t and t["业务日"] == "2026-01-30"
            for t in r
        )
    if k == "x103":
        return (
            set(d["changed"]) == {x["节点"] for x in r}
            and not d["blocked"]
            and len(r) == 9
        )
    if k == "x201":
        return (
            d["model"]["header"]["unit"] == "mm"
            and len(d["model"]["features"]) == 3
            and len(d["model"]["outline"]) == 7
        )
    if k == "x202":
        return (
            d["candidate"] == prior("x201")["id"]
            and d["operator"] != d["reviewer"]
            and d["approved"]
            and not d["differences"]
        )
    if k in {"x203", "x213"}:
        return (
            not d["manufacturing_approved"]
            and d["report"]["solids"] == 1
            and near(volume(p), d["report"]["nominal_mm3"], 0.001)
        )
    if k == "x205":
        return (
            d["all_within"]
            and not d["manufacturing_approved"]
            and all(
                all(
                    v + d["guard_mm"] <= t["limits_mm"][name]
                    for name, v in t["errors_mm"].items()
                )
                for t in d["report"]
            )
        )
    if k == "x206":
        return len({t["sha256"] for t in d["manifest"]}) == 3 and all(
            t["volume"] > 0 for t in d["manifest"]
        )
    if k == "x207":
        return (
            d["clear"]
            and len(d["pairs"]) == 3
            and not d["manufacturing_approved"]
            and all(
                not t["unresolved"] and not t["hit"] and t["clear_fraction"] == 1
                for t in d["pairs"]
            )
        )
    if k == "x210":
        return (
            d["passed"]
            and d["synthetic"]
            and abs(d["reading"] - 62) < d["input"]["tolerance"]
            and d["rgb_distance"] <= d["input"]["color"]["limit"]
        )
    if k == "x211":
        return len(r) == 3 and all(t["下限"] <= t["驱动"] <= t["上限"] for t in r)
    if k == "x212":
        return (
            d["model"]["header"]["projection"] == "第三角法"
            and d["model"]["header"]["thickness"] == 16
            and len(d["model"]["features"]) == 5
        )
    if k == "x215":
        m = d["metrics"]
        return (
            m["count"] == 6
            and m["correct"] == m["accepted"] == m["eligible"] == 1
            and m["missed"] == m["false_accepts"] == 0
            and not d["externally_verified"]
        )
    if k == "x401":
        return len(d["cache"]) == 4 and d["frames"] == sum(
            t["frames"] for t in prior("n045")["document"]["cuts"]
        )
    if k == "x402":
        import wave

        with wave.open(str(p / "mix.wav")) as m:
            return (
                m.getframerate() == 48000
                and m.getnframes() == 572 * 2000
                and not d["chosen"]
                and len(r) == 1
            )
    if k == "x403":
        return (
            d["timeline"] == prior("x401")["timeline"]
            and d["frames"] == prior("x401")["frames"]
        )
    if k == "x404":
        return (
            sum(t["frames"] for t in d["jobs"]) == 572
            and near(d["seconds"], 572 / i["rate"])
            and d["fee"] == 0
            and all(t["state"] == "缓存命中" for t in d["jobs"])
        )
    if k == "x406":
        return (
            d["line"]["key"] == prior("n057")["lines"][0]["key"]
            and not d["unavailable"]
        )
    if k == "x501":
        cost = d["summary_data"]
        return (
            cost["per_minute"]
            == round(cost["paid"] * 60 / cost["seconds"], 2)
            == prior("n084")["per_minute"]
            and cost["pending"] == cost["failure_cost"] == 0
        )
    if k == "x502":
        return (
            not d["source_hashes"]
            and len(r) == 1
            and r[0]["类型"] == "文字"
            and r[0]["结论"] == "只可由独立 CLI 提交"
        )
    if k == "x504":
        with ZipFile(p / "blind.zip") as z:
            return len(z.namelist()) == 3 and all(
                s["provider"].encode() not in z.read(name)
                for s in d["sources"].values()
                for name in z.namelist()
            )
    if k == "x505":
        return (
            d["lock"] == prior("x504")["lock"]
            and len(r) == 2
            and all(t["错误票"] == 0 and t["材质"] == 4 and t["构图"] == 3 for t in r)
        )

    return None


def knowledge(k, d, r, i, p, prior):
    if k == "v100":
        return [t["交付物"] for t in r] == i["outputs"].splitlines() and all(
            t["状态"] == "待核" for t in r
        )
    if k == "v101":
        return (
            d["features"] == {"宽": 1280, "高": 720}
            and d["sha256"] == i["source"]["sha256"]
            and d["size"] == i["source"]["size"]
        )
    if k == "v102":
        return (
            d["hash"] == prior("v101")["sha256"]
            and d["state"] == "允许展示"
            and r[0]["此前"] == "未登记"
        )
    if k == "v103":
        return (
            d["hashes"] == [prior("v101")["sha256"]]
            and not d["restricted"]
            and r[0]["状态"] == prior("v102")["state"]
        )
    if k == "v104":
        return (
            len(r) == 1
            and r[0]["页"] == 1
            and r[0]["摘录"] == "FLOW PUMP 200"
            and (r[0]["基线 X"], r[0]["基线 Y"]) == (20, 90)
        )
    if k == "v105":
        return (
            not d["clear"]
            and {x["值"] for x in r} == {"600 rpm", "650 rpm"}
            and len({x["等级"] for x in r}) == 2
        )
    if k == "v106":
        a, b = i["hot"] - d["cold_out"], d["hot_out"] - i["cold"]
        return i["cc"] * (d["cold_out"] - i["cold"]) == i["ch"] * (
            i["hot"] - d["hot_out"]
        ) == i["q"] and near((a - b) / math.log(a / b), d["lmtd"])
    if k == "v107":
        return [(x["结果"], x["单位"]) for x in r] == [
            (20000, "W"),
            (2000, "W/K"),
            (10, "K"),
        ]
    if k == "v108":
        return (
            len(r) == 1
            and r[0]["检查"] == "缺少穿区依据"
            and i["ports"][0]["zone"] != i["ports"][1]["zone"]
        )
    if k == "v109":
        allowed = [
            t
            for t in i["events"]
            if t["ticket"] == i["ticket"]
            and t["event"] <= i["event"]
            and t["known"] <= i["known"]
        ]
        return len(allowed) == 1 and d["state"] == allowed[0]["state"] == "受理"
    if k == "v110":
        return (
            len({t["项目键"] for t in r}) == 1
            and {t["镜头"] for t in r} == {"S01", "S02", "S03", "S04"}
            and len({t["摘要"] for t in r}) == 4
        )
    if k == "v111":
        return d["seconds"] == sum(t["seconds"] for t in i["outline"]) == r[-1][
            "结束 s"
        ] <= i["seconds"] and all(a["结束 s"] == b["开始 s"] for a, b in pairwise(r))
    if k == "v112":
        return len({x["原镜"] for x in r}) == 2 and [x["镜号"] for x in r] == [
            "S01",
            "S02",
        ]
    if k == "v113":
        reachable = {"术语"}
        for _ in r:
            reachable.update(x["重查"] for x in r if x["上游"] in reachable)
        return (
            reachable == set(d["targets"])
            and "成片" in reachable
            and "母带" in reachable
        )
    if k == "v114":

        def luminance(col):
            values = [int(col[j : j + 2], 16) / 255 for j in (1, 3, 5)]
            return sum(
                w * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
                for w, v in zip((0.2126, 0.7152, 0.0722), values, strict=True)
            )

        return (
            near(
                d["contrast"], (luminance(d["fg"]) + 0.05) / (luminance(d["bg"]) + 0.05)
            )
            and d["contrast"] >= 4.5
        )
    if k == "v115":
        left, top, right, bottom = d["bbox"]
        return (
            "".join(d["lines"]) == i["line"]
            and 128 <= left < right <= 1152
            and 72 <= top < bottom <= 648
        )
    if k == "v116":
        return (
            i["author"] != i["reviewer"]
            and i["confirmed"]
            and i["audience"] == d["audience"] == r[0]["接收方"]
        )
    if k == "v117":
        return (
            d["token"] == prior("v116")["token"]
            and d["audience"] == prior("v116")["audience"]
            and (p / "delivery.zip").is_file()
        )
    if k == "v118":
        return (
            d["token"] == prior("v117")["token"]
            and i["confirm"]
            and d["token"] == i["token"]
        )
    if k == "v119":
        return (
            r[0]["任务"] == i["todo"]
            and r[0]["位置 s"] == i["offset"]
            and r[0]["目标"] == "thickness"
        )
    if k == "n001":
        return (
            d["action"] == "select"
            and d["angle"] == 360 * (d["index"] - 1) / r[0]["现有孔数"] == 315
        )
    if k == "n002":
        return [t["工具"] for t in r] == ["v210", "v217"] and all(
            t["判定"] == "待确认" for t in r
        )
    if k == "n003":
        return d["hits"] == len(r) == 2 and all(
            t["目标"] == t["实际"] and not t["错误建议"] for t in r
        )
    if k == "n005":
        return (
            len(r) == 1
            and r[0]["field"] == "/title"
            and r[0]["after"] == i["name"] != r[0]["before"]
        )
    if k == "n007":
        return (
            d["source"] == d["current"] == i["base"]
            and d["usable"]
            and d["sha256"] is None
        )
    if k == "n010":
        return (
            len(r) > 0
            and [t["编号"] for t in r] == sorted({t["编号"] for t in r}, reverse=True)
            and all(t["受众"] == "internal" for t in r)
        )
    if k == "n011":
        return (
            r[0]["编号"] == i["event"]
            and r[0]["接收方"] == i["recipient"]
            and r[0]["动作"] == "登记副本"
        )
    if k == "n012":
        return (
            r[0]["本机可用"]
            and r[0]["原件"] == i["source"]["sha256"]
            and r[0]["原件"] == prior("v101")["sha256"]
        )
    if k == "n014":
        return (
            r[0]["figure"] == i["number"]
            and r[0]["unit"] == "mm"
            and r[0]["state"] == "待核对"
            and not r[0]["proof"]
        )
    if k == "n015":
        return (
            not d["changed"]
            and not d["downstream"]
            and len(r) == 2
            and all(t["处理"] == "可复用" for t in r)
        )
    if k == "n016":
        return (
            r[0]["单位"] == "mm"
            and r[0]["孔数"] == prior("v201")["fields"]["hole_count"]
            and r[0]["修订"] == 1
        )
    if k == "n017":
        return len({t["sha256"] for t in d["records"]}) == len(r) >= 2 and all(
            not t["duplicate"] and t["size"] > 0 for t in d["records"]
        )
    if k == "n020":
        return (
            d["state"] == i
            and set(d["required"]) == {"n017", "n018", "n019"}
            and len(set(d["required"].values())) == 3
        )
    if k == "n021":
        return len(d["targets"]) == 2 and all(
            i["body"].count(t["quote"]) == len(t["hits"]) == 1
            for t in d["targets"].values()
        )
    if k == "n022":
        return set(d["bindings"]) == {
            "/".join([t["course"], t["shot"], t["claim"]]) for t in i["bindings"]
        } and all(
            t["claim"] in prior("n021")["targets"] for t in d["bindings"].values()
        )
    if k == "n023":
        return set(d["decisions"]) == set(prior("n021")["targets"]) and all(
            t["use"] == "示意" and t["audience"] == "内部"
            for t in d["decisions"].values()
        )
    if k == "n024":
        return len(r) == 2 and all(
            t["摘录"] == prior("n021")["targets"][t["结论"]]["quote"]
            and t["类型"] == "示意"
            for t in r
        )
    if k == "n025":
        for key in ("原值", "现值"):
            vals = {t["变量"]: t[key] for t in r}
            if vals["Cin"] + vals["Q"] / vals["F"] != vals["Cout"]:
                return False
        return set(d["changed"]) == {"F", "delta", "Cout"}
    if k == "n026":
        return (
            r[0]["介质"] == "水"
            and r[0]["长度"] == math.dist(*[x["point"] for x in i["ports"]])
            and r[0]["部件"] == "tube"
        )
    if k == "n027":
        return [(t["可见事件数"], t["依据"], t["结论"]) for t in r] == [
            (1, "01", "受理"),
            (2, "02", "完成"),
        ]
    if k == "n028":
        return (
            len(d["shots"]) == 2
            and d["layers"] + len(d["downstream"]) == len(r) == 9
            and not d["checked"]
        )
    if k == "n029":
        return (
            len(d["observations"]) == 13
            and not d["issues"]
            and (d["meta"]["sheet"], d["meta"]["rev"], d["meta"]["projection"])
            == ("FT101", "A", "first")
        )

    return None


def artifacts(k, d, r, i, p, prior):
    if k == "v308":
        found = set()
        for pose in prior("v300")["track"]:
            for box in i["boxes"]:
                # Intersect the line of sight with six axis-aligned halfspaces.
                lo, hi = 0.0, 1.0
                for a, b, c, extent in zip(
                    pose["eye"], pose["at"], box["c"], box["size"], strict=True
                ):
                    if a == b:
                        if abs(a - c) > extent / 2:
                            lo = 2.0
                        continue
                    mins, maxs = sorted(
                        ((c - extent / 2 - a) / (b - a), (c + extent / 2 - a) / (b - a))
                    )
                    lo = max(lo, mins)
                    hi = min(hi, maxs)
                if lo <= hi and hi > 0 and lo < 1:
                    found.add(pose["frame"])
        return found == {x["帧"] for x in r}
    if k == "v312":
        import json

        bins = json.loads((p / "bins.json").read_bytes())
        return (
            len(bins) == 256
            and sum(bins) == 1280 * 720
            and near(sum(bins[:8]) / 9216, d["dark"])
            and near(sum(bins[249:]) / 9216, d["bright"])
        )
    if k == "v317":
        from PIL import ImageColor

        with Image.open(p / "reference.png") as im:
            return (
                im.getpixel((1, 1)) == ImageColor.getrgb(i["base"])
                and im.getpixel((51, 100)) == ImageColor.getrgb(i["accent"])
                and d["style"] == i
            )
    if k == "v409":
        from PIL import ImageColor

        with Image.open(p / "brand.png") as im:
            return (
                im.getpixel((1, 1))[3] == 0
                and im.getpixel((1030, 48)) == ImageColor.getrgb(i["bg"]) + (255,)
                and im.size == (1280, 720)
            )
    if k == "v509":
        routes = {x["路线"]: x["本机替代"] for x in r}
        return (
            len(r) == len(routes)
            and routes["火山方舟"] == "本机成片"
            and routes["Tripo"] == "参数化建模"
            and routes["OpenAI"] == "Blender 棚拍"
        )
    if k == "v510":
        import json

        terms = json.loads((p / "phrases.json").read_bytes())
        return (
            len(r) == 1
            and r[0]["目标"] == "v101"
            and any(t in i["prompt"] for t in terms["v101"].split("|"))
            and "intake" in terms["v101"]
        )
    if k in {"n006", "n008", "n009", "n094"}:
        import json
        import sqlite3
        from contextlib import closing

        with closing(
            sqlite3.connect(
                (p.parents[2] / "workspace.sqlite").as_uri() + "?mode=ro", uri=True
            )
        ) as db:
            pid = p.parents[1].name
            if k == "n006":
                saved = db.execute(
                    "select payload from position8 where pid=? and v=1 and name=?",
                    (pid, i["name"]),
                ).fetchone()
                return json.loads(saved[0]) == i["state"] == d["state"]
            if k == "n008":
                return (
                    len(r)
                    == db.execute(
                        "select count(*) from proposal8 where pid=?", (pid,)
                    ).fetchone()[0]
                    == 0
                )
            if k == "n009":
                seq = db.execute(
                    "select seq from studio_run where rid=?", (p.name,)
                ).fetchone()[0]
                history = db.execute(
                    "select op from studio_run where pid=? and v=1 and seq<? order by seq desc limit 200",
                    (pid, seq),
                )
                return [x["工序"] for x in r] == [t[0] for t in history] and all(
                    not x["受限"] for x in r
                )
            return db.execute(
                "select version,digest,active from ft8_plugins where pid=? and name=?",
                (pid, i["manifest"]["name"]),
            ).fetchone() == (i["manifest"]["version"], d["digest"], 1)
    if k == "n013":
        import json

        brief = json.loads((p / "brief.json").read_bytes())
        return (
            brief["purpose"] == i["purpose"]
            and brief["audience"] == i["audience"]
            and set(brief["graph"]["nodes"])
            == {t["对象"] for t in r}
            == {"knowledge/sheet", "asset/part"}
        )
    if k == "n041":
        import hashlib
        import struct

        raw = (p / "finish.glb").read_bytes()
        start = 28 + struct.unpack_from("<I", raw, 12)[0]
        return (
            hashlib.sha256(raw[start:]).hexdigest() == d["binary"]
            and d["mesh"] != d["finish"] == hashlib.sha256(raw).hexdigest()
        )
    if k == "n095":
        import json

        inv = json.loads((p / "inventory.json").read_bytes())
        return (
            len(inv["files"]) == 2
            and len({t["path_hash"] for t in inv["files"]}) == 2
            and inv["archive"] == i["archive"]["sha256"]
            and not inv["issues"]
            and not d["published"]
        )
    return None

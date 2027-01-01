"""Compare a native camera rail with independently observed screen landmarks."""

import math

from ..advisor.plant import _id, _int, _items, _num, _table, _vector, plant_views
from ..production import need


def project(camera, point):
    matrix = [_vector(r, 4) for r in _items(camera["matrix"], 4, 4)]
    proj = [_vector(r, 4) for r in _items(camera["projection"], 4, 4)]
    need(matrix[3] == (0, 0, 0, 1), "要求齐次刚体变换")
    cols = list(zip(*matrix[:3], strict=True))
    axes = cols[:3]
    x, y, z = axes
    det = sum(
        x[j] * (y[(j + 1) % 3] * z[(j + 2) % 3] - y[(j + 2) % 3] * z[(j + 1) % 3])
        for j in range(3)
    )
    need(
        abs(det - 1) < 1e-5
        and all(
            abs(sum(i * j for i, j in zip(a, b, strict=True)) - int(m == n)) < 1e-5
            for m, a in enumerate(axes)
            for n, b in enumerate(axes)
        ),
        "相机含镜像、缩放或非正交变换",
    )
    delta = [u - v for u, v in zip(_vector(point), cols[3], strict=True)]
    local = [sum(u * v for u, v in zip(delta, a, strict=True)) for a in axes] + [1]
    a, b, c, w = [sum(i * j for i, j in zip(row, local, strict=True)) for row in proj]
    need(w > 0 and max(abs(a), abs(b), abs(c)) <= w, "标记不可见或落在裁切范围外")
    return [960 * (1 + a / w), 540 * (1 - b / w)]


def cameras(d):
    events = d["events"]
    names = ("main", "cutaway", "detail")
    ref = _table(events["main"])
    views = {
        k: plant_views(
            {
                "exterior": events["main"],
                "cutaway": events[k],
                "tolerance_frames": 0,
                "tolerance_deg": 0.1,
            }
        )
        for k in names[1:]
    }
    issues = [k + " 的部件、时点或相位不一致" for k, v in views.items() if not v["ok"]]
    cams = _table(d["cameras"], "name", 8)
    observations = _table(d["observations"], "name", 8)
    markers = _table(d["markers"], limit=128)
    need(
        len(cams) == 8 and len({_vector(p["xyz"]) for p in markers.values()}) >= 3,
        "需要八个机位与至少三个标记",
    )
    need(
        len({_int(c["frame"]) for c in cams.values()}) == 8
        and len(
            {
                tuple(_vector(r, 4) for r in _items(c["matrix"], 4, 4))
                for c in cams.values()
            }
        )
        == 8,
        "机位或切点重复",
    )
    if set(cams) != set(observations):
        issues.append("机位标识缺失或多余")
    errors = []
    projections = {}
    occlusion = []
    export = []
    source = _id(d["revision"])
    for name, cam in sorted(cams.items(), key=lambda x: x[1]["frame"]):
        frame = _int(cam["frame"])
        lens = _num(cam["lens"], 0.001, 5000)
        obs = observations.get(name, {})
        if (
            obs.get("revision") != source
            or obs.get("frame") != frame
            or type(obs.get("frame")) is not int
        ):
            issues.append(name + " 观察版本或帧号不符")
        pts = _table(obs["points"], limit=128) if obs.get("points") else {}
        acq = obs.get("acquisition")
        if acq is not None:
            near, far = _vector(acq["clip"], 2)
            need(
                0 < near < far and min(_vector(acq["sensor_mm"], 2)) > 0,
                "相机裁剪与传感器尺寸无效",
            )
            _num(acq["unit_m"], 1e-9)
            _num(acq["focus"], 0)
            _num(acq["shutter"], 0)
            if (
                abs(_num(acq["lens_mm"]) - lens) > 1e-4
                or abs(_num(acq["fps"]) - d["fps"]) > 1e-5
            ):
                issues.append(name + " 焦距或时基变化")
        if set(pts) != set(markers):
            issues.append(name + " 标记缺失或多余")
        export.append(
            {
                "name": name,
                "frame": frame,
                "lens_mm": lens,
                "acquisition": acq,
                "world": cam["matrix"],
                "projection": cam["projection"],
            }
        )
        for k, row in markers.items():
            point = project(cam, row["xyz"])
            projections[name, k] = point
            if k not in pts:
                continue
            obs_point = _vector(pts[k]["xy"], 2)
            if acq is not None:
                if not near <= _num(pts[k]["depth"]) <= far:
                    issues.append(name + " 标记深度越界")
                gap = _num(pts[k]["front_gap"], 0)
                if row.get("require_surface", False) and (
                    pts[k].get("surface") != row["part"]
                    or _num(pts[k]["distance_to_sample"], 0) > 1e-4
                ):
                    issues.append(f"{name} · {k} 首个相交面不在指定零件的标记处")
                hit = pts[k]["occluder"]
                if hit is not None:
                    need(
                        type(hit) is str and 0 < len(hit) <= 200 and gap > 0,
                        "遮挡记录不完整",
                    )
                    occlusion.append(
                        {"camera": name, "marker": k, "front_gap": gap, "object": hit}
                    )
                else:
                    need(gap == 0, "射线未命中时不应有遮挡深度")
            elif row.get("require_surface", False):
                issues.append(f"{name} · {k} 缺射线回读")
            distance = math.dist(obs_point, point)
            if distance > 2 or _id(pts[k]["part"]) != _id(row["part"]):
                issues.append(f"{name} · {k} 漂移超限或错件")
            errors.append(
                {
                    "camera": name,
                    "marker": k,
                    "expected": point,
                    "observed": obs_point,
                    "error_px": distance,
                }
            )
    if occlusion:
        issues.append(f"{len(occlusion)} 条视线前有几何体，需复核标记是否位于零件内部")
    raster = None
    if "raster" in d:
        from .raster import evaluate

        raster = evaluate(d["raster"], cams, observations, markers, source, projections)
        if set(events) != set(names) or any(
            x["part"] not in d["raster"]["parts"] for x in ref.values()
        ):
            issues.append("事件身份没有对应三视图和部件通道")
        issues.extend(raster["issues"])
    return {
        **({"raster": raster} if raster else {}),
        "issues": issues,
        "state": "blocked" if issues else "review",
        "events": views,
        "max_px": max((r["error_px"] for r in errors), default=None),
        "landmarks": errors,
        "ray_hits": occlusion,
        "ray_cameras": sum(
            o.get("acquisition") is not None for o in observations.values()
        ),
        "source_events": list(ref),
        "ue": {
            "status": "未启动，待引擎回读",
            "space": "Blender world, Z up",
            "canvas": [1920, 1080],
            "fps": _int(d["fps"], 1, 240),
            "revision": source,
            "rail": export if not issues else [],
        },
        "scope": raster["scope"]
        if raster
        else "几何射线只检查声明的采样点和帧，不含材质透明度、渲染可见性和 UE 回片。",
    }


def example():
    cameras = []
    observations = []
    points = [(0, 0), (0.25, 0), (0, 0.25)]
    markers = [
        {"id": f"M{i}", "xyz": [x, y, -1], "part": "rotor"}
        for i, (x, y) in enumerate(points)
    ]
    for i in range(8):
        name = f"CAM{i + 1}"
        offset = i / 32
        cameras.append(
            {
                "name": name,
                "frame": i * 12,
                "lens": 50,
                "matrix": [[1, 0, 0, offset], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
                "projection": [
                    [1, 0, 0, 0],
                    [0, 16 / 9, 0, 0],
                    [0, 0, -1, -0.1],
                    [0, 0, -1, 0],
                ],
            }
        )
        observations.append(
            {
                "name": name,
                "frame": i * 12,
                "revision": "R1",
                "points": [
                    {
                        "id": f"M{m}",
                        "part": "rotor",
                        "xy": [960 + 960 * (x - offset), 540 - 960 * y],
                    }
                    for m, (x, y) in enumerate(points)
                ],
            }
        )
    events = {
        k: [{"id": "turn", "part": "rotor", "frame": 24, "deg": a}]
        for k, a in zip(("main", "cutaway", "detail"), (359.99, 0.01, 0), strict=True)
    }
    return {
        "revision": "R1",
        "fps": 24,
        "cameras": cameras,
        "observations": observations,
        "markers": markers,
        "events": events,
    }

from ..production import *

from .. import cad
from .n017 import previous

SPEC = spec(
    "多视图尺寸联查",
    "同一字段多处出现必须完全一致。仅处理毫米制对称公差及通孔，不推测未注公差。",
    grid("region", '可选按页、行筛选显示，例如 {"page":1,"line":10}', {}),
)


def run(ctx, d):
    sheet = previous(ctx, "n029")
    meta = sheet["meta"]
    issues = list(sheet["issues"])
    a = {}
    anchors = {}
    provenance = {key: [] for key in meta}
    for o in sheet["observations"]:
        k, sep, _ = o["value"].replace(" ", "").partition("=")
        if sep and k.lower() in meta:
            provenance[k.lower()].append(
                {field: o[field] for field in ("page", "line", "box", "confidence")}
            )
    rows = []
    params = {}
    tol = {}
    region = d["region"]
    need(type(region) == dict and region.keys() <= {"page", "line"}, "区域字段错误")
    if meta.get("kind") in cad.SCHEMAS:
        params = dict(kind=meta["kind"], unit=meta.get("unit"))
        fields = set(cad.defaults(meta["kind"])) - {"kind", "unit"}
        for o in sheet["observations"]:
            k, sep, v = o["value"].replace(" ", "").partition("=")
            k = k.lower()
            if not o["value"].strip() or k in meta and sep:
                continue
            where = f"{o['page']}.{o['line']}"
            m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:±|\+/-)(\d+(?:\.\d+)?)", v)
            if k not in fields or not sep:
                issues.append(where + " · 未归属标注")
                continue
            if k in ("hole_count", "rows") and re.fullmatch("[1-9][0-9]{0,2}", v):
                pair = (int(v), 0)
            elif (
                k not in ("hole_count", "rows")
                and m
                and 0 < float(m[2]) < float(m[1]) < 100000
            ):
                pair = (float(m[1]), float(m[2]))
            else:
                issues.append(where + " · " + k + " 缺公差或格式错误")
                continue
            if k in a and a[k] != pair:
                issues.append(where + " · " + k + " 视图冲突")
            a[k] = pair
            params[k], tol[k] = pair
            anchors.setdefault(k, []).append(
                dict(
                    page=o["page"],
                    line=o["line"],
                    box=o["box"],
                    confidence=o["confidence"],
                )
            )
            if all(o[key] == val for key, val in region.items()):
                rows.append(dict(位置=where, 字段=k, 值=pair[0], 公差=pair[1]))
        issues.extend("缺少 " + k for k in sorted(fields - a.keys()))
        if not issues:
            try:
                params = cad.validate(params)
            except ValueError as e:
                issues.append(str(e))
    fields = {}
    for name, entries in (provenance | anchors).items():
        row = dict(
            field=name,
            extractor="callout-2" if name in anchors else "title-1",
            engine=sheet["engine"],
            raw=sheet["raw"],
            sheet=sheet["id"],
            anchors=entries,
            value=params.get(name, meta.get(name)),
            tolerance=tol.get(name),
        )
        row["id"] = fingerprint(row)
        fields[name] = row
    out = dict(
        sheet=sheet["id"],
        params=params,
        tolerance=tol,
        anchors=anchors,
        issues=issues,
        extractor="callout-2",
        fields=fields,
    )
    out["id"] = fingerprint(out)
    dump(ctx, "callouts.json", out)
    return result(
        f"{len(a)} 个字段 · " + ("需修订" if issues else "等待独立录入"),
        rows,
        issues,
        **out,
    )

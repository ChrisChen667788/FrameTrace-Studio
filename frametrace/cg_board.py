"""Read the internal roadmap. Never enumerate project volumes from the public route."""

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs/cg"


def catalog(root=DOCS):
    items = []
    for file, area in (
        ("field", "实测与矿样"),
        ("fluid", "流固耦合"),
        ("render", "工程与精渲"),
        ("review", "审片与交接"),
        ("sound", "声音与混音"),
    ):
        in_plan = False
        first = len(items)
        for row in (root / (file + ".md")).read_text().splitlines():
            if not row.startswith("|"):
                in_plan = False
                continue
            if re.match(r"^\|\s*序号\s*\|\s*目标版本(?:与功能增量)?\s*\|", row):
                in_plan = True
                continue
            if not in_plan or not re.match(r"^\|\s*\d{3}\s*\|", row):
                continue
            cols = [c.strip().replace("`", "") for c in row.strip("|").split("|")]
            if len(cols) == 4:
                cols[1:2] = cols[1].split(" ", 1)
            n, v, title, test, gap = cols
            n = int(n)
            if (
                n != 551 + len(items)
                or not all((title, test, gap))
                or v != f"{21 + (n - 551) // 50}.{(n - 551) % 50}.0"
            ):
                raise ValueError("开发序号、证据或版本表不完整")
            items.append(
                {
                    "id": n,
                    "version": v,
                    "area": area,
                    "title": title,
                    "test": test,
                    "gap": gap,
                }
            )
        if len(items) != first + 20:
            raise ValueError(f"{area} 开发记录数量不符")
    if len(items) != 100:
        raise ValueError("待补开发记录")
    return items


def production_catalog(root=DOCS):
    """Keep the historic 551–650 API stable."""
    result = []
    for page, area in (
        ("optics", "实拍测量"),
        ("refine", "矿样与收敛"),
        ("negative", "EXR 调色"),
        ("casting", "配音优选"),
        ("gates", "审片交付"),
    ):
        start = len(result)
        catalog = False
        for line in (root / (page + ".md")).read_text().splitlines():
            if not line.startswith("|"):
                catalog = False
                continue
            if re.match(r"^\|\s*序号\s*\|\s*目标版本\s*\|", line):
                catalog = True
                continue
            if not catalog:
                continue
            if not re.match(r"^\|\s*\d{3}\s*\|", line):
                continue
            n, v, title, test, gap = [
                c.strip().replace("`", "") for c in line.strip("|").split("|")
            ]
            i = len(result)
            if (
                int(n) != 651 + i
                or v != f"{23 + i // 50}.{i % 50}.0"
                or not all((title, test, gap))
            ):
                raise ValueError("开发记录缺项")
            result.append(
                {
                    "id": int(n),
                    "version": v,
                    "area": area,
                    "title": title,
                    "test": test,
                    "gap": gap,
                }
            )
        if len(result) != start + 20:
            raise ValueError(f"{area} 开发记录数量不符")
    return result


NEXT_GROUPS = (
    ("assembly-next", "装配与计量"),
    ("dynamics-next", "湿磨与运动"),
    ("edit-next", "专业剪辑"),
    ("delivery-next", "离线交付"),
)


STAGE_GROUPS = (
    ("coupling-stage", "流固耦合"),
    ("precision-stage", "实体装配"),
    ("playback-stage", "媒体剪辑"),
    ("finishing-stage", "画质复验"),
)


def next_catalog(root=DOCS, limit=950):
    return _goals(root, limit, NEXT_GROUPS, 751, 25)


def stage_catalog(root=DOCS, limit=1150):
    return _goals(root, limit, STAGE_GROUPS, 951, 29)


def _goals(root, limit, groups, first, major):
    """Each 50-item plan is independent of later revisions. Do not infer acceptance."""
    if type(limit) is not int or limit not in range(first + 49, first + 200, 50):
        raise ValueError("需指定完整批次")
    rows = []
    for group, (page, area) in enumerate(groups):
        start = first + 50 * group
        if start > limit:
            break
        active = False
        titles = set()
        for line in (root / (page + ".md")).read_text(encoding="utf-8").splitlines():
            if not line.startswith("|"):
                active = False
                continue
            if re.match(r"^\|\s*序号\s*\|\s*目标版本\s*\|", line):
                active = True
                continue
            if not active or not re.match(r"^\|\s*\d", line):
                continue
            cells = [x.strip().replace("`", "") for x in line.strip("|").split("|")]
            if len(cells) != 5:
                raise ValueError(f"{page} 版本表字段不完整")
            key, version, title, test, gap = cells
            n = first + len(rows)
            match = re.match(rf"^(test_v{n}_[a-zA-Z0-9_]+)\s+\S", test)
            if not (
                key == str(n)
                and version == f"{major + group}.{n - start}.0"
                and match
                and title
                and title not in titles
                and gap
            ):
                raise ValueError(f"{page} 第 {n} 项序号、目标、测试方法或待验记录有误")
            titles.add(title)
            stem = page.replace("-", "_")
            rows.append(
                {
                    "id": n,
                    "version": version,
                    "area": area,
                    "title": title,
                    "test": test,
                    "gap": gap,
                    "module": "tools.cg_" + stem,
                    "node": f"tests/production_workshop/test_cg_{stem}.py::{match[1]}",
                }
            )
        if len(titles) != 50:
            raise ValueError(f"{page} 需 50 个独立目标")
    return rows

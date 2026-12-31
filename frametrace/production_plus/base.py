"""Second set of local production tools, kept separate from the frozen first worksheet."""

from ..production_lab.core import Feature, Result

__all__ = ["Result", "Task"]

FAMILIES = ("工程深化", "成片制作", "交付复核")
GROUPS = (
    "三维零件与检具",
    "装配干涉与公差",
    "选矿回路",
    "能源与管网",
    "工程交接",
    "专业剪辑",
    "摄影机与景别",
    "工程动效",
    "讲解与本地化",
    "声画质检",
    "模型评测与数据片",
    "业务流程复核",
    "模型采购与盲评",
    "渲染调度与复开",
    "证据与交付审核",
)


class Task(Feature):
    def describe(self):
        offset = self.step - 251
        if not 0 <= offset < 150:
            raise ValueError("扩展工具编号不在 251–400 范围内")
        return {
            "step": self.step,
            "target": self.target,
            "family": FAMILIES[offset // 50],
            "group": GROUPS[offset // 10],
            "title": self.title,
            "goal": self.goal,
            "fields": [
                {"key": k, "label": label, "example": value}
                for k, (label, value) in self.fields.items()
            ],
            "acceptance": self.acceptance,
            "negative": self.negative,
        }

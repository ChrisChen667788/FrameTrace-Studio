"""Workshop tool contract. Earlier catalogue generations retain their own IDs."""

from ..production_lab.core import Feature, Result

__all__ = ["Result", "Task"]
FAMILIES = ("现场工程", "剪辑工坊", "企业运营")
GROUPS = (
    "工业设备实体",
    "装配测量与出图",
    "选矿与水系统",
    "热力与油气计量",
    "设备状态与检修",
    "精剪与交换",
    "运镜轨迹",
    "工业过程动效",
    "旁白与多语字幕",
    "音画处理与诊断",
    "企业知识与评测",
    "业务时效与容量",
    "创意决策与复核",
    "生产资源与成本",
    "项目交接与差异",
)


class Task(Feature):
    def describe(self):
        idx = self.step - 401
        if not 0 <= idx < 150:
            raise ValueError("工坊任务应在 401 至 550 之间")
        return {
            "step": self.step,
            "target": self.target,
            "family": FAMILIES[idx // 50],
            "group": GROUPS[idx // 10],
            "title": self.title,
            "goal": self.goal,
            "fields": [
                {"key": k, "label": label, "example": value}
                for k, (label, value) in self.fields.items()
            ],
            "acceptance": self.acceptance,
            "negative": self.negative,
        }

# 自动化工作单入口

先启动本机镜证工作台。在工作台当前项目中核对工程编号和修订号。也可从本机的 `GET /api/projects` 读取未归档工程的 `pid` 与 `v`。以下命令在仓库根目录运行，环境变量 `PID` 和 `REV` 分别表示这两个值。命令只直连 `127.0.0.1:8826`，不跟随重定向，不使用代理，不访问模型服务。

## 先检查计划

把以下虚构工作单另存为 UTF-8 编码的 `order.json`。其中的 `task` 是制作需求，`inputs` 按动作编号存放匿名材料。

```json
{
  "task": "净用电与锁定量复算",
  "inputs": {
    "power_balance": {
      "unit": "MWh",
      "basis": "net",
      "load": 80,
      "locked": 63
    }
  }
}
```

```sh
.venv/bin/python -m frametrace.advisor.cli --project "$PID" --revision "$REV" order.json
```

命令先调用项目的 `/plan`，默认不执行。工作单也可只填任务，按需要用 `--export 新文件.json` 查看计划中的 `steps[].missing` 补料。若指定 `manual`，请传有序的动作编号数组。只接受工作单字段 `task`、`inputs`、`manual`、`demo`。项目、修订、是否执行和输出路径始终由调用方显式指定。

## 执行与留档

```sh
.venv/bin/python -m frametrace.advisor.cli --project "$PID" --revision "$REV" --run --export receipt.json order.json
```

本次命令重新生成计划。只有状态 matched、无待补字段、工程修订和样例标志一致、各项材料与动作对应且未提示受限，才带该次计划摘要提交 `/execute`。服务端会重新校验权限范围、材料限制与计划摘要。上例成功时 `receipt.json` 的 `result.steps[0].output.exposure` 为字符串 `"17"`。输入结构错误或校验不通过时可保留本机复核记录，后续依赖步骤停止。

标准输出只有一行摘要，包括阶段、状态、工程、修订、样例标志、动作编号，已执行时另有记录编号 `rid`。完整导出包含计划和执行结果，可能含讲师专用材料。仅放入已授权的内部目录，不能把该回执直接作为学员包。目标文件须不存在，目录须已存在。若执行期间其他进程抢先创建目标文件，原文件受保护，已执行的记录仍需在工作台核查。

## 样例试跑

省略文件或指定 `-` 时读取标准输入。使用 `--demo` 或工作单内的 `"demo": true` 调用内置样例。不能同时提交非空 inputs，不能用命令行覆盖工作单内显式的 demo 关闭值。

```sh
printf '%s\n' '{"task":"净用电与锁定量复算"}' | .venv/bin/python -m frametrace.advisor.cli --project "$PID" --revision "$REV" --demo --run
```

## Python 接口

```python
import json
import os
from pathlib import Path

from frametrace.advisor.cli import OrderError, submit

order = json.loads(Path("order.json").read_text(encoding="utf-8"))
try:
    result = submit(os.environ["PID"], int(os.environ["REV"]), order, run=True)
except OrderError:
    raise SystemExit("请先核实镜证的本机记录") from None
print(result["phase"], result["status"])
```

`submit` 默认只规划，返回包含 `plan` 的字典，执行后另含 `rid` 与 `result`。可传 `demo=True` 或 `export=Path(...)`。只有执行状态 ok 表示全部本地步骤通过。审批、真实制造或客户签收另行留证。

| 命令退出码 | 含义 | 调用方处理 |
|---|---|---|
| 0 | 计划 matched 或执行 ok | 查看 phase 区分阶段 |
| 2 | 输入、服务响应、连接或文件错误 | 核查当前修订、运行记录和导出目录 |
| 3 | ask、needs_input 或 blocked | 确认意图、补齐输入或处理限制 |
| 4 | 已执行并需复核 | 按 result.steps 查看 review、invalid 或 skipped |

工作单限 900,000 字节，单次读取响应不超过 16,000,000 字节，连接与套接字操作超时 45 秒。服务错误不回显响应原文，客户端不自动重试。连接中断或导出失败时，先核对工作台记录，不能由退出码推断服务端未执行。

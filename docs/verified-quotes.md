# 第 82、83 项 · 用本机原件核对报价

适用于已经拿到报价原件的操作员。只在本机核对，不发起请求、预占、采购、付款或退款。没有已审来源时，可保留手填估算或做演练，不能将其计作供应商核价。三家盲评使用独立的候选与评分流程。

## 上限、报价与费用

假设同一场景每家每次的上限都是 11 分，同题做 2 组。Codex Image、Seedream、MiniMax 的假设单价各为 6、7、11 分。核对后 `source.quoted[动作]` 为 48 分，预算仍按 66 分检查。某家报价改为 12 分，即使三家合计未超 66 分，仍会拦截。价格不会决定胜者。这是一组算术示例。

| 来源 | 能验证的内容 | 仍需确认 |
|---|---|---|
| 手填，无 `source` | 金额、合计、到期、整单预算 | 原件及报价来源 |
| `fixture` | 固定演练包、字段、三家同题计划和项目预算 | 不得用于宣称真实报价 |
| `reviewed` | 主管另行固定的报价簿、逐行记录、各家原件摘要与本机账本状态 | 审阅者身份、原件真实性、原文转录、发票与实扣 |

`reviewed` 表示管理员已声明审核原件。服务不解析任意厂商 PDF，不做厂商身份认证。应由有权查阅原报价的复核人逐行确认币种、含税口径、模型、版本、规格、数量、单价与有效期。按量动态计费、外币或不能提供固定每组上限的报价应先交采购核对。来源结果始终保留 `dispatched=false` 和 `independent_acceptance=false`。

## 准备工作区与范围

准备一份已有工作单 `order.json`，至少包含 `task` 和 `scene`。例如用以下合成练习确定范围。

```json
{"task":"检查三角网格绕序","scene":{"user":"operator1","stage":"model","evidence":"mesh"}}
```

先在仓库根目录设置既有 `WORKSPACE`、`PROJECT` 和 `REVISION`，对应工作区目录、32 位小写十六进制工程号、当前修订。运行以下命令生成范围字段，不会创建数据库。

```sh
quote_check() {
  .venv/bin/python -m frametrace.advisor.quotes \
    --workspace "$WORKSPACE" --project "$PROJECT" --revision "$REVISION" \
    --input order.json "$@"
}
quote_check --scope
```

将 `project`、`revision`、`task` 和 `scene` 四项原样写入报价簿。后两项是规范化摘要。换项目、用户、任务、修订、阶段或材料类别都须另行核对。

## 主管归档

单独使用工作区外的受控本机目录。目录中不放密钥、客户材料或公开仓库副本。文件按原始字节计算 SHA-256，不改编码、换行或空白。主管通过独立渠道固定报价簿摘要，拒绝自动信任操作者递交的文件及自报摘要。

1. 保存供应商原始文件，扩展名统一为 `.source`，文件名为原始文件的小写 SHA-256。单件最多 8 MiB，合计最多 32 MiB。各家须各有原件。同一家同一份合同可包含多条动作。原件只在本机读字节核摘要，不复制到浏览器或偏好表。
2. 逐供应商逐动作准备一份 UTF-8 JSON，文件名为该 JSON 的小写 SHA-256 加 `.json`。单份最多 16 KiB。每份字段按下表填写。演练时使用 `fixture` 并省略 `original`。
3. 生成 `book.json`。每份来源 JSON 的摘要只列一次。报价簿最大 900000 字节。所有文件均须为普通文件，拒绝符号链接。时间为 UTC Unix 整秒，金额均为人民币整数分。

| 逐行记录字段 | 填写规则 |
|---|---|
| `schema`、`mode` | 固定 `ft-quote-line/1`，模式与整簿相同 |
| `ref`、`id`、`provider` | 本机报价单代号、动作 ID、供应商代号。三家图像任务分别为 `codex`、`seedream`、`minimax` |
| `issued`、`expires` | 签发不迟于主管复核。单行有效期须覆盖整单到期时刻 |
| `currency`、`quantity`、`unit`、`total` | `CNY`、正整数数量、非负整数单价、精确乘积。单家报价可低于同题统一上限 |
| `unit_yuan`、`total_yuan` | 仅限三家同题的来源行，成对替代 `unit` 和 `total`。人民币元的十进制字符串，最多六位小数。例如数量 2，单价 `"0.025"`、小计 `"0.05"`。不接受浮点数、科学计数法或同一行混用两种单位 |
| `model`、`revision`、`contract`、`referenceSha256` | 三家同题必填，逐项对照当前 `art` 计划。无参考图填 `null`。普通动作省略这四项 |
| `original` | `reviewed` 必填，原始文件摘要。演练禁止填写 |

若任一家使用小数元，该动作的三家原报价合计见 `source.quoted_yuan[动作]`，按百万分之一元整数计算。不要与按分计的 `source.quoted` 重复累加。预算和账本仍以整分核对。

下面为报价簿结构示意，占位字符串不具备核价效力。`sheet` 使用经验助手报价单的原始格式，无 `source`。`reviewer` 为复核人内部代号。`checked` 不得晚于当前时间。`sheet.expires` 须晚于当前时间且不超过 366 天。

```json
{
  "schema":"ft-quote-book/1","mode":"fixture",
  "project":"工程号","revision":1,"task":"任务摘要","scene":"场景摘要",
  "reviewer":"R1","checked":1800000000,
  "sheet":{
    "ref":"Q-TEST","currency":"CNY","cap":200,"spent":4,"expires":1800000600,
    "items":[{"id":"plant_winding","quantity":2,"unit":11}]
  },
  "sources":["单价来源 JSON 摘要"]
}
```

普通动作的 `unit` 必须与单据单价一致。三家同题用 `art` 代替 `unit`，值为 `frametrace.art_review.bridge.estimate` 的完整结果。使用当前工作区下 `工程号/art-review/修订号` 为计划根目录，以同一场景和本机 `FT_ART_CONFIG` 生成。三家 `maxCents` 必须相同。不得拆成普通动作规避整组核对。三条来源的 `quantity` 都等于组数。变更端口、版本、限额、参考摘要或计划后要重新核对。参考图及其上游原件均需在本工程存在当前有效的内部或展示许可。对外提交仍需按[原规则](../frametrace/art_review/README.md)另验权限。

## 复核与登记

由主管为本机命令行及工作台服务进程分别指定同一份配置。下面的 `APPROVED_BOOK_SHA256` 取自独立审批记录。每个进程在同一时间使用一份报价簿，切换来源会使仍在使用其他摘要的报价进入待核对状态。

```sh
export FT_QUOTE_BOOK="/absolute/path/to/book.json"
export FT_QUOTE_SHA256="$APPROVED_BOOK_SHA256"
quote_check
quote_check --sheet-only
```

默认输出原始报价单和逐行核对记录。`--sheet-only` 仅返回可供工作台录入的 `sheet`，已附来源摘要。命令只读，退出码 2 表示暂停并检查原因。先按[服务目录说明](pipeline-registry.md)预演，确认后再登记。工作台只接收摘要和结构化报价，不能指定原件路径。

本机工作台也可向 `POST /api/advisor/{pid}/{v}/evidence` 提交 `op=quote`、任务、场景、当前偏好序号 `epoch`、`current=true` 和 `preview=true` 读取当前单。读取时不接受 `sheet`。明确登记时去掉 `current`，回传刚收到的整份 `sheet`，由服务重新检查。

核对时如果已有项目账本，则 `spent` 必须等于预占加已付，`cap` 不能高于项目上限，三家须有足够并行名额。争议冻结会阻断。未配置的项目显示 `ledger=not_configured`，无法证明实际余额。每次读取当前有效报价重新比较原件、期限、许可、连接器、项目账本和已登记合计。发生变化时保留错误原因，恢复经确认的文件或重新申请报价。撤销偏好不会释放预算。

有预算反馈时，使用自己的材料需要重新核价。新报价必须合规、足额，并且该动作至少有一份经复核的供应商原件在反馈后首次登记。按任务、场景和动作回查同工程记录，包括已撤销的报价。修改编号、价格或复核人后重交相同原件不能解除反馈。若原价确可接受，可由操作者显式撤销该条反馈。

```sh
.venv/bin/python -m pytest -q tests/advisor/test_quotes.py
```

专项测试只用临时目录、演练金额和虚构身份。即使覆盖 `reviewed` 分支，也没有真实订单、供应商鉴真或独立验收。

# 在本机补充语义候选

当工作单需要用户澄清时，服务可以在本机比较任务和 60 项动作说明，列出至多四个候选。默认关闭。路由器会排除工程已禁用、任务已否定或已标记避开的动作。候选只帮助选择，不改变追问状态，也不自动执行。

## 启动

先准备受信任的本机 Python 3.12 模型环境和 BAAI/bge-large-zh 快照。模型环境只存在于独立子进程。工作台依赖无需变更。以下命令均从仓库根目录执行，供本机已有依赖缓存的环境使用。第一条启动本轮工作台，不占用旧版端口。

```sh
FT_ADVISOR_EMBED=1 uv run --offline --no-project --no-python-downloads --python 3.12 \
  --with torch==2.11.0 --with transformers==4.57.6 \
  --with safetensors==0.8.0 --with numpy==2.5.5 \
  -- sh -c 'export FT_ADVISOR_EMBED_PYTHON="$(command -v python)"
            exec .venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826'
```

如已有独立环境，直接指定对应的本机解释器。下例假定环境位于项目旁的 `.venv-bge`。不设置解释器路径时沿用工作台当前 Python。

```sh
FT_ADVISOR_EMBED=1 FT_ADVISOR_EMBED_PYTHON="$PWD/.venv-bge/bin/python" \
  .venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
```

如需从外置盘读取模型，先设置 `FT_ADVISOR_EMBED_DIR` 为模型快照目录。该目录下必须直接包含 `config.json`、`tokenizer.json` 和 `model.safetensors`，三份内容均需通过指定快照的 SHA-256 校验。复制缓存时需保留符号链接的真实目标，或复制为三个普通文件。

默认从 `HF_HUB_CACHE` 寻找，没有配置时使用 `HF_HOME/hub`，最后使用 `~/.cache/huggingface/hub`。模型相对位置如下。

```text
models--BAAI--bge-large-zh/snapshots/b5d9f5c027e87b6f0b6fa4b614f8f9cdc45ce0e8
```

本功能不会下载模型和运行时依赖。上面的 uv 命令仅从本机缓存构造临时环境。缓存缺失时 uv 自身会在启动工作台前报错。此时可使用既有解释器，或按常规方式启动工作台并保留默认关闭状态。

## 无需启动服务器的验证

```sh
.venv/bin/python -m pytest -q tests/advisor/test_semantic.py
FT_ADVISOR_EMBED=1 uv run --offline --no-project --no-python-downloads --python 3.12 \
  --with torch==2.11.0 --with transformers==4.57.6 \
  --with safetensors==0.8.0 --with numpy==2.5.5 \
  -- sh -c 'export FT_ADVISOR_EMBED_PYTHON="$(command -v python)"
            exec .venv/bin/python -' <<'PY'
from frametrace.advisor.semantic import suggest
from time import monotonic
for task in ("确认圆盘滤扇的工作步骤", "让学生看不到教师的答案", "确认圆盘滤扇的工作步骤"):
    start = monotonic()
    rows = suggest(task)
    print(round(monotonic() - start, 3), rows)
    assert len(rows) == 4
PY
```

第一条用隔离的替身和失效输入检验协议、关闭状态、并发与超时。第二条实际加载模型，首次需读取约 1.3 GB 权重并编码动作说明。首次和末次相同问句应得到相同的排序。模型和索引只在当前服务进程存活期间复用。多进程部署会按进程分别占用内存。

## 计算和故障处理

- 只索引动作的标题、提示和标签。查询按模型说明增加中文检索前缀。CPU 以 FP32 提取首个词元向量，归一化后计算余弦相似度。结果字段为 `id` 和 `similarity`。分值不表示动作正确的概率，候选可能全部不适用。
- 模型子进程只收到本次问句和首次构建索引所需的说明文本，不接收原件、用户工程历史、偏好表、鉴权材料或 API 凭据。问句不写入命令行或索引文件。程序只使用固定 BERT 类和 safetensors 解析器，禁用遥测，拦截 Python 套接字连接与域名查询。该限制不替代针对不受信任原生代码的系统级网络隔离。
- 单服务进程串行预热并复用同一工作进程。总等待限额 50 秒，热查询的进程通信限额 5 秒。超时或响应无效时清理进程，相同配置冷却 30 秒。关闭、材料无效、模型缺失、运行时故障均返回空候选，原有规则路由继续工作。
- 更换模型文件后重启工作台，以确保重新读取并核对内容。停用时移除 `FT_ADVISOR_EMBED` 后重启即可释放模型内存。

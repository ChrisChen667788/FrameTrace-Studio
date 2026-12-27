# 镜证制作管线的服务目录与离线安装

以下为版本目标 8.7.0、8.8.0、8.9.0、8.13.0 及 8.16.0 的实现和本机复验范围。生产服务、真实订单、制造质量和商业发行仍需独立验收。

## 用户与管理员的边界

项目在单机模式启动。16 个工序分别保存执行端引用，预置 9 个本地选项。静帧的默认选择是同一场景的 Codex Image、Seedream、MiniMax 三份候选，三家都可由人工导入。选择顺序仅用于核对完整性。少一家、重复渠道或禁用其中一家时不能自动改成单家优先。

- 工程保存部署方式、所选端点 ID、禁用项与明确约束。管理员单独管理端点的地址、版本、模型 ID、协议、超时、并发和凭据别名。
- 注册表仅说明端点已登记、可用于配置。列表里的 enabled 说明策略是否允许选择，verified 为 false 表示没有供应商生产结果。端点连通、生成质量、报价和实际付款各自单独取证。
- 外部同题生图要求管理员开关、混合模式、三个完整渠道、发单前一致的项目和目录指纹、用户本次同意图像外发。另需 art_review 的受信本机连接器、当前场景、价格和素材许可核对。配置三家自定义静帧协议不自动获得现有连接器的发单资格。
- 整片托管生效后只保留本地分流、质检和交接，分段采购不再执行。控制台和目录不会自动尝试下一个供应商。
- 安装入口属于本机管理员。工作区目录必须设置为仅管理员和服务进程可写。SQLite 中各项目按 pid 隔离。这没有提供企业多租户或操作系统用户隔离。

## 离线目录管理

命令从仓库根目录执行，PROJECT_ID 为既有工程编号。默认只读显示当前目录修订和公开参数。首次空目录为修订 0。

```sh
.venv/bin/python -m frametrace.pipeline_registry --root workspace
.venv/bin/python -m frametrace.pipeline_registry --root workspace --revision 0 --install endpoints.json
.venv/bin/python -m frametrace.pipeline_registry --root workspace --project "$PROJECT_ID"
```

管理员文件 endpoints.json 示例。两条服务同名，协议与适用工序分开登记。地址为本机或内网示意值。初始禁网时只可选回环或本地目标，明确禁止联网的任务进一步禁用回环 HTTP。

```json
[
  {
    "id": "studio_voice_v1", "label": "工作室", "model": "Voice-A",
    "version": "2026.1", "steps": ["voice"], "zone": "machine",
    "protocol": "http", "address": "http://127.0.0.1:9070/Speech",
    "auth_ref": "broker.voice", "timeout_s": 120, "max_inflight": 1
  },
  {
    "id": "studio_motion_v1", "label": "工作室", "model": "Motion-A",
    "version": "2026.1", "steps": ["motion","render"], "zone": "lan",
    "protocol": "job", "address": "https://10.0.0.8/Render",
    "auth_ref": "broker.render", "timeout_ms": 600000, "max_inflight": 2
  }
]
```

安装前复核端点合法性和目标地址。协议 http、job、rpc、sse 分别表示同步 HTTP、异步任务、内网 RPC、会话流。登记只建立契约。此模块的真实探测支持受信路径内的 FFmpeg 和 FFprobe 版本检查，以及明确同意后的回环或私网 IP 的 HTTP HEAD。它不跟随跳转、不自动附带鉴权、不在启动时测试网络。其余适配能力需对接专用执行器。

替换版本须登记新 ID，在工程内切换，避免旧文件引用悄然改变。命令的 --revision 必须匹配当前目录修订。--restore 0 会建立新的恢复修订，收回远程美术许可，卸载的服务显示缺项。只有本机管理员能通过 --art-external on 或 --art-external off 更改远程图像的总许可。开关本身不会发送请求。

## 工程、迁移与重试

后端可以使用 Registry(root).view(pid) 查看有效选择，preview(pid, patch) 预演，save(pid, patch) 以预期 revision 保存。另可传入 catalog_revision 阻止配置时目录被更换。下例只在新建的临时工作区内运行。

```python
from tempfile import TemporaryDirectory
from frametrace.pipeline_registry import Registry

with TemporaryDirectory() as folder:
    registry = Registry(folder)
    state = registry.save("demo", {"revision": 0, "profile": "intranet",
                                    "constraints": ["no_external"],
                                    "selections": {"voice": ["speech"]}})
    trial = registry.preview("demo", {"task": {"profile": "desktop"},
                                      "instruction": "禁用音色，保留字幕"})
    assert next(s for s in trial["steps"] if s["id"] == "voice")["status"] == "blocked"
    config = registry.export("demo")
    registry.save("copy", {"revision": 0, "import": config})
```

子任务采用 task 层，只能收紧部署与授权。每次重试应传入原有任务禁令和范围，保留已存项目约束。receipt、工程导出和普通视图都不含原始凭据。ReadOnlyBroker 在受信后端按工程、工序、端点、版本、地址、凭据引用六个条件查找，返回只读映射。禁止把该映射序列化给客户端。

内置限制项有 no_network、no_external、no_voice、no_music、no_object_change。自然语言提取只覆盖明确词形，复杂或矛盾指令应另设结构化禁令并人工核对。retry 列明阻断原因，仅接受 confirmed_local 指定未被禁止的本地候选，返回计划，不委托执行。失联和已扣款不明的原订单应先核查。

导入到既有工程会保留禁令与禁用项，不能扩大已有工程的部署范围。旧版 review-only 预演稿可以导回，样例外部地址不被认可，原美术单选转为三家同题，旧版整片托管须重新审核。服务路径、模型大小写和原始任务内容保留。规范化只适用于已知别名、部署模式、协议地址默认端口与整秒超时。凭据字段、重复 ID、任意脚本和未登记能力拒绝导入。inspect_material 递归检查 JSON、日志、文本及 ZIP 附件，仅返回文件名、长度与摘要。非文本、加密包和其他不支持格式须独立审核。此接口需由附件入口显式调用，不宣称已覆盖整个产品的所有上传通道。

## 断网安装

使用同版本的 CPython 3.12 和同一系统架构，制作机已有按 uv.lock 安装的运行环境、uv 的 wheels-v6 已展开缓存和完成构建的 client/release。先运行 audit 仅读检查，再生成安装目录。

```sh
.venv/bin/python -B tools/offline_kit.py audit
.venv/bin/python -B tools/offline_kit.py prepare --kit /data/FrameTraceKit
python3.12 -B tools/offline_kit.py verify --kit /data/FrameTraceKit --sha256 "$TRUSTED_DIGEST"
python3.12 -B tools/offline_kit.py install --kit /data/FrameTraceKit --sha256 "$TRUSTED_DIGEST" --target /data/FrameTraceInstall
cd /data/FrameTraceInstall
.venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
```

TRUSTED_DIGEST 应从可信制作机独立取得 prepare 的 manifest_sha256。准备时匹配 uv.lock 的发行文件名及缓存中记录的原轮子摘要，再独立校验展开文件的 RECORD。缓存无原始压缩包，不能据此声称重新计算了原轮子摘要。验证逐项检查清单、当前锁、平台与文件完整性。已有目标目录拒绝覆盖。可用 --copies 在不支持符号链接的 exFAT 上安装，macOS 同一 APFS 卷可选 --clone。不要把复制的 Python 环境直接当成跨操作系统安装器。

安装包含运行依赖、编译后的工作台、运行源码及指定常量文件。未含工程、凭据、模型、系统字体、FFmpeg、Blender、UE 或第三方授权。可执行环境依赖本机 Python。若需分发原生依赖，应另核对许可、平台和签名。

## 本轮复验记录

运行命令为 .venv/bin/python -B -m pytest -q tests/pipeline_registry 与 .venv/bin/python -B -m frametrace.pipeline_registry.benchmark。以下为单台 macOS ARM64 样本。每项 100 次，P95 取排序后的第 95 项，拦截 Python 构造 socket。重载每次新建目录实例，文件系统可能有页缓存。

| 任务 | P50 | P95 | 最大值 |
|---|---:|---:|---:|
| 500 个自定义端点及 9 个内置选项重开 | 37.344 ms | 83.292 ms | 124.267 ms |
| 约 1 MiB 表单预检 | 87.546 ms | 99.149 ms | 212.492 ms |
| 旧预演稿解析和预览 | 3.777 ms | 4.207 ms | 31.012 ms |
| 双次保存与回读核对 | 9.339 ms | 13.397 ms | 69.797 ms |

100 份配置迁移前后无差异，测试期间未创建 socket。初版双次迁移曾出现 661.361 ms 的 P95，已改为按目录完整内容缓存验证结果，目录变化会失效，读取返回独立副本。不能把单次重测差异全部归因于缓存，机器负载、磁盘余量和文件系统缓存也会影响延时。单元和集成组另测受控回环 HTTP，未访问云端。30 条否定、10 条冲突均阻断相应步骤。

### 外置盘实际复验

设备为本机 macOS ARM64、CPython 3.12 与一块 exFAT 外置 SSD。使用 sandbox-exec 的 deny network* 约束，生产工作区未进入测试目录。验证通过时外部网络仍被系统禁止。安装器使用 --copies，未依赖 exFAT 创建符号链接。本轮涉及多个开发快照，不能用本轮的安装包摘要代表后续修改的发行版本。

1. 先在 3 个独立新目录中安装相同快照。运行依赖 22 个，含应用和 Web 文件共 1,712 个文件。逐次验证 Python 服务能注册 61 条路由、16 个制作工序、4 个预置案例，以及原生 OCP 实体构造与客户端入口。
2. 第一次实片渲染暴露外盘故障。文件系统将 ._S01.mp4 附加属性随主文件移动，遍历残留列表时出现 FileNotFoundError。现改为仅移动预期镜头，ZIP 和摘要不收录 Finder 元数据。复制两处修复代码到上述 3 个独立环境后再次验证。
3. 每次用独立生成的两页教学 PDF，通过 pypdf 读取 20 kW 及 40 C 两行数据，生成两镜后调整第二镜显示值到 35 C，保留原文 40 C，重读工程与字幕。三次 S01 无损复用，S02 单独重建，成片 1280 × 720、24 fps、154 帧，SHA-256 均为 5fa0a5b29ce555ebc94cf1a3fa7fc950b5d41c3423fc5f718aa0c43ced875e37。故意将语音工具从 PATH 去除，每次明确标为 unavailable 和 review。本例验证无声预演、变更警示和改稿，不代表业务复算、原声或成片准交。
4. 复验脚本见 tests/pipeline_registry/offline_smoke.py，在新安装目录执行 .venv/bin/python -B - 并将脚本重定向至标准输入。镜头涉及 FFmpeg、FFprobe 和本机字体，测试资料自动生成并在结束后清理。

随后另做包含 exFAT 修复的新快照，从新的空目录安装并重新完成上述实片复检。安装包 286,108,166 字节，1,712 个文件，安装清单 SHA-256 为 49767caf55ce2be736e3ac8ba04625583d414409f95aad84ef1660952293d4d5。新安装环境产物摘要与前述三次一致，交付 ZIP 经读取校验，未带入 ._ 文件或 .DS_Store。测试目录四次均位于同一台物理工作站，不能视为跨设备验收。安装快照后续又有工程导入策略和其他模块改动，正式交付需基于最终代码重新制作。

单独使用 deny network* 执行 tests/pipeline_registry 共 86 项通过。禁止回环网络时探测用例使用模拟 HTTP 传输。另在允许本机回环的环境运行 tests/pipeline_registry 和 tests/test_media.py，共 90 项及 6 个子测试通过，实际回环 HTTP 仅发出一次 HEAD，未跟随 302。测试结果区分上述两种环境。

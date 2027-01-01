# 可选的外盘工作区

仅对启用了本机配置的 macOS 检出目录生效。配置位于 Git 忽略的 `workspace.local/storage.json`。未配置的检出目录仍沿用原来的工作区，导出时仍须指定目标。

## 启用前

1. 停止写入和后台任务。先备份，按项目核对原件及引用，再将完整工作区复制到已挂载的外盘。数据库有活动事务或日志文件时不做裸拷贝。对源和副本逐文件核对 SHA-256，再核对 SQLite 完整性、外键和项目修订。保留回退原件。
2. 外盘根目录下应已存在 `workspace/workspace.sqlite`、`projects/`、`render/`、`tests/` 和 `tmp/`，目录不可指向其他卷，不接受符号链接替代。不要在空挂载点手工补目录。
3. 用 `diskutil info` 确认挂载点和卷 UUID。配置为 JSON 对象，三个必填字符串分别为 `mount`（完整挂载点）、`uuid`（Volume UUID）与 `root`（该卷内的完整工作根目录）。不要把本机路径、卷信息或客户资料提交到 Git。
4. 执行 `.venv/bin/python -B -m frametrace.storage_profile root`。若外盘未挂载、同名卷身份不同或工作区损坏，排查后再继续。预检核对卷、目录和数据库文件的存在性及可写性，并不代替数据库内容校验。

## 运行与输出

| 入口 | 默认行为 |
|---|---|
| 双击 `启动镜证.command` | 启动前校验外盘，使用 `workspace/` 和外盘临时目录。已有服务占用端口时请先确认其工作区并停服，避免误开旧服务。 |
| `.venv/bin/python -B -m uvicorn frametrace.app:app` | 默认工作区读写外盘。独立恢复演练仍可通过显式 `FT_POINTER` 或另一个 `FT_HOME` 选择工作区。 |
| `.venv/bin/python -B -m tools.mill_3d --frames 3` | 省略输出时在 `projects/` 新建唯一命名的 JSON，返回输出路径。 |
| `.venv/bin/python -B -m tools.cinema_pass --shot wet` | 省略输出时在 `render/` 创建新目录。该命令会实际运行渲染器。 |
| `.venv/bin/python -B -m pytest` | 使用 `tests/` 下的测试临时目录、独立应用工作区和默认 pytest 缓存。保留显式指定的 pytest 输出设置。 |

其他工具可以使用 `.venv/bin/python -B -m frametrace.storage_profile run <命令及参数>`，其子进程获得 `FT_HOME`、`FT_PROJECTS`、`FT_RENDER_DIR`、`TEMP`、`TMP` 与 `TMPDIR` 等变量。包装器清除继承的工作区指针，只影响当前子进程。仍需输出路径的脚本可以先在外层运行 `ROOT="$(.venv/bin/python -B -m frametrace.storage_profile root)" || exit 1`，再将带引号的 `"$ROOT/projects/新工程"` 或 `"$ROOT/render/新镜头"` 作为参数。工具的显式输出参数、绝对路径和独立应用的偏好设置不会自动被改写。

操作期间保持卷在线。意外断开后停止服务，重新挂载并复核文件和数据库后再启动。不要热切换卷。要停用本机配置，先停服务及所有写入，对新增内容做经校验的备份，再将本机配置移出识别位置；旧副本不会自动获得外盘后续编辑。

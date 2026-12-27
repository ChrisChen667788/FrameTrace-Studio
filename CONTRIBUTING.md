# 贡献指南 · Contributing

可以用中文或英文提交。请选择一个能用合成材料复现的问题。优先说明用户操作、想保留的工程结果和实际偏差。请勿提交未授权的图纸、录音、凭据或真实业务资料。

## 本地验证

按 [README](README.md) 准备工具。从根目录执行下列命令。完整媒体测试需要本机渲染环境，运行时间较长。

```sh
uv sync --locked --python 3.12
(cd client && npm ci && npm run build && node --test ./*.test.mjs)
.venv/bin/python -m pytest -q tests/test_cad.py tests/pipeline_registry/test_registry.py tests/art_review/test_scene.py
# Full local suite
.venv/bin/python -m pytest -q
```

- 几何改动请同时提供一个正常尺寸和一个越界反例，保留 STEP 回读记录。
- 时间线改动须核对帧率、入出点与撤销。界面改动附宽屏与窄屏截图，说明键盘操作、焦点去向和失败恢复。
- 外部服务用离线夹具，测试中不得真实扣费。保留缺少一个候选或端点不可用的测试。
- PR 说明验证命令、未测范围和回退办法。遇到敏感问题请使用[私密报告](SECURITY.md)。

English contributions are welcome. Include minimal synthetic inputs, expected and observed behavior, tests and rollback instructions. Keep credentials, proprietary material and live vendor calls out of tests. Cloud checks cover the web build, client tests and a focused offline Python suite. The full local suite also exercises media workflows.

# 阶段 C 自检

- 版本：0.3.0
- 自评：92 / 100（代码、UI、文档与本地合成冒烟已过；远端同 SHA CI 结果以报告为准）
- 审核状态：等批次统一 Codex 审核（`review_gate_open=false`）

| 维度 | 分值 | 证据 |
| --- | --- | --- |
| 核心任务可编程 | 10 | 6 行/93 字/22.2 秒/目标 22.0±2.6/`on_target` 全部由程序复算 |
| 工具取证 | 10 | 7 个只读工具；`storyboard_overview`、`duration_detail` 等观测带 SHA |
| 计划协议 | 10 | tool-or-final、最多 5 步、final 前两个不同工具；单工具 final 被拒 |
| 终稿门禁 | 10 | 22/22 门禁；篡改时长触发 G3-1/G3-2 |
| 确认可靠性 | 10 | 逐工具重放摘要比对 + 重跑门禁；幂等确认；篡改摘要报 digest mismatch |
| 多页 UI | 10 | 8 页均 HTTP 200；10 张截图；390 宽无横向溢出 |
| BYOK | 9 | SQLite 异或密文、末四位掩码、单次探活、清除；环境变量兜底 |
| 失败语义 | 9 | 未配置 503、超时 504、计划/门禁 422、未知 404、重放/篡改 409 |
| 测试与证据 | 8 | 89 例（新增 8 例 Agent）；合成 HTTP 与 Agent 证据脚本；CI 新增校验 |
| 文档 | 8 | README / CHANGELOG / PAGES / AI_CAPABILITIES / BUILD_STATUS / 本文件 |

## 本地已执行

- `ruff check .`：通过。
- `python -m compileall -q storyboard_script scripts tests`：通过。
- 领域层合成冒烟：Agent 生成 `SB-DB56022128AC`，6 镜、22.2 秒、22/22 门禁，确认后 `confirmed` / v2。
- `scripts/agent_evidence.py`：3 步、2 工具、22/22，计划/终稿/轨迹 SHA 均为 64 位。
- `scripts/ci_evidence.py`：合成 HTTP 1 次、成品 5901B/1009B、确定性通过、`G3-1` 失败模式通过、未配置 `ModelConfigError`。
- Web TestClient 冒烟：8 个页面与 `/intake`、`/sheet`、`/voiceover`、`/settings/api` 均通过。
- 8 个页面 HTTP 200；截图尺寸 8 张 1440×1000/1200、2 张 390×844。

## 约束

- 本机不跑项目 pytest/E2E；测试在远端同 SHA CI 的双 Python 版本执行。
- 不使用真实 Key；截图使用合成 `sk-demo-1234`。
- 不移动旧 tag；本阶段只新增 `v0.3.0`。
- 40 仓齐备前不开放单仓 Codex 审核。


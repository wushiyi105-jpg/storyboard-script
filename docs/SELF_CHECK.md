# 阶段 C 自检

- 版本：0.3.2（STB-R1/R2/R3 整改 + STB-R3 第2轮完整对象补证）
- 自评：92 / 100（代码、UI、文档与本地合成冒烟已过；远端同 SHA CI 结果以报告为准）
- 审核状态：等批次统一 Codex 审核（`review_gate_open=false`），整改结论不自行声明通过

| 维度 | 分值 | 证据 |
| --- | --- | --- |
| 核心任务可编程 | 10 | 6 行/93 字/22.2 秒/目标 22.0±2.6/`on_target` 全部由程序复算 |
| 工具取证 | 10 | 7 个只读工具；`storyboard_overview`、`duration_detail` 等观测带 SHA |
| 计划协议 | 10 | tool-or-final、最多 5 步、final 前两个不同工具；完整键集/连续步号/唯一 final/成功失败重放 |
| 终稿门禁 | 10 | 22/22 门禁；确认与编辑均从原 case 重算，篡改时长触发 G3-1/G3-2 |
| 确认可靠性 | 10 | 完整 case/draft/模型稿/计划/摘要/编辑日志绑定；base 与 Agent 共用验真；confirmed 幂等也先验真；篡改 409/CLI 8 |
| 多页 UI | 10 | 8 页均 HTTP 200；10 张截图；390 宽无横向溢出 |
| BYOK | 9 | SQLite 异或密文、末四位掩码；外部环境值按字段优先；空 Key 不发 Bearer；清 Key 保留地址/模型与外部 Key |
| 失败语义 | 9 | 未配置 503、超时 504、计划/门禁 422、未知 404、重放/篡改 409 |
| 测试与证据 | 8 | 新增 provenance/BYOK 负例；28 个核心证据文件、9 个完整 `Store.get()` 快照、双合法稿、实际 loopback Agent HTTP、失败恢复与编辑链；manifest 原始字节复核 |
| 文档 | 8 | README / CHANGELOG / PAGES / AI_CAPABILITIES / BUILD_STATUS / 本文件 |

## 本地已执行

- `python -m ruff check storyboard_script tests scripts`：通过。
- `python -m compileall -q storyboard_script scripts tests`：通过。
- 领域层合成冒烟：base 生成 `SB-DE5E5BC964B7`，6 镜、22.2 秒、22/22 门禁；编辑 v2/v3 后确认 `confirmed`。
- `scripts/agent_evidence.py`：3 步、2 工具、3 次真实 loopback HTTP、22/22，计划/终稿/轨迹 SHA 均为 64 位。
- `scripts/ci_evidence.py`：合成 HTTP 1 次、成品 5901B/1009B、确定性通过、`G3-1` 失败模式通过、未配置 `ModelConfigError`。
- `scripts/stb_evidence.py`：28 个核心证据文件、9 个完整 `Store.get()` 快照、双合法分镜稿、失败恢复、编辑/确认、BYOK 与单字节负例；manifest 28/28 复核通过。
- 本机未运行项目 pytest/E2E；Web TestClient、截图与双版本测试留给远端 CI。

## 约束

- 本机不跑项目 pytest/E2E；测试在远端同 SHA CI 的双 Python 版本执行。
- 不使用真实 Key；证据使用合成 `synthetic-key-a` / `external-key-bbbb`。
- 不移动旧 tag；0.3.2 为新增版本，不改写 0.3.0/0.3.1 的已发布结果。
- 40 仓齐备前不开放单仓 Codex 审核；本整改只提交证据等待统一复验。

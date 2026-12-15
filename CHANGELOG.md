# Changelog

## 0.3.2 - 2026-12-15

- 修复 STB-R3 第2轮：provenance evidence 改为直接读取 `Store.get()` 的完整对象，覆盖 base A/B 草稿与确认、Agent 原稿与确认、编辑前/后与编辑确认，不再以 `*-review`/`*-confirm` 投影摘要代替完整存储快照。
- 新增 `record-index.json`，逐条绑定报告号、阶段、版本、状态、输入/输出摘要、实际分镜/口播文件；核心证据由 27 个增至 28 个，manifest 原始字节复核和单字节负例保留。
- CI 校验扩展为完整对象键集、状态/版本、payload/plan/case/draft/facts、22 门禁及实际文本一致性；版本 0.3.2，仅证据脚本与 CI 变化，不改已验证产品功能。

## 0.3.1 - 2026-12-15

- 修复 STB-R1：保存完整原始 case、草稿、模型稿/原稿、计划、摘要、阶段和编辑日志；确认与编辑从原 case 重建 facts、输入摘要、22 门禁、分镜与口播，并逐字节比较。
- base 普通确认、Agent 确认共用同一完整验真入口；confirmed 重复确认也先验真。Agent 计划严格校验完整键集、连续步号、唯一 final、成功/失败工具重放、摘要/说明/请求数和来源绑定。
- 人工编辑保留原计划与模型稿，记录逐字段 before/after、前后摘要和连续版本；编辑日志可重放，篡改返回 409/CLI 8。
- 修复 STB-R2：base/Agent/Web/CLI/探活逐次解析有效配置，外部环境值按字段优先于 SQLite，绝不把保存值写入全局环境；空 Key 不发 Authorization；清应用 Key 保留地址/模型和外部 Key。
- 修复 STB-R3：新增 27 个核心证据文件、双合法分镜稿、真实 Agent HTTP 交换、失败恢复、编辑/确认链、BYOK 观察、manifest 原始字节复核和单字节损坏负例。
- 版本 0.3.1；测试新增 provenance/BYOK 负例，CI 新增 provenance-evidence artifact。

## 0.3.0 - 2026-12-14

- 阶段 C：运行时模型先调 7 个只读工具取证，再一次性给出分镜终稿；至少两个不同工具成功后才允许 final。
- 新增工具注册表、tool-or-final 计划协议、轨迹/计划/终稿 SHA、确认前逐工具重放与重跑门禁。
- 新增 Agent Web 入口与轨迹查询、BYOK 本地 SQLite 异或密文保存、探活和末四位掩码。
- 多页 UI 扩到 8 个页面（首页、工作台、分镜库、录入、Agent、详情、BYOK、边界），新增 10 张桌面/移动截图。
- 测试增至 89 例；CI 新增 Agent 证据、22 门禁/两工具校验与 agent-evidence artifact。
- 存储新增 `agent_plan / plan_sha256 / final_sha256` 列，旧库自动迁移。

## 0.2.0 - 2026-12-11

- 阶段 B：运行时模型接入核心任务，程序先算字数/每镜秒数/总时长判定，模型只排镜头。
- 新增 spec / facts / model / gate / render / store 分层与 22 项门禁。
- CLI 扩到 8 命令，Web 扩到 12 端点，新增 SQLite 存储、改稿、确认与两种格式导出。
- 新增合成 HTTP 证据脚本与 19 步双版本 CI（含事实、确定性、门禁、失败模式、成品与证据校验）。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。

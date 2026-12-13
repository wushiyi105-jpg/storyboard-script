# 页面与截图

| # | 页面 | 路由 | 截图 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | 首页 | `/` | `01-home.png` | 阶段 C 定位、统计、核心模型任务与六入口 |
| 2 | 工作台 | `/workbench` | `02-workbench.png` | 分镜单统计、最近记录与详情入口 |
| 3 | 脚本录入 | `/intake-page` | `03-intake.png` | 粘贴案件 JSON，生成不调模型的草稿 |
| 4 | 分镜库 | `/reports-page` | `04-reports.png` | 全部记录、判定与状态 |
| 5 | Agent 执行 | `/agent` | `05-agent.png` | 7 个只读工具、最多 5 步、运行入口 |
| 6 | 分镜详情 | `/page?report_id=…` | `06-detail.png` | 分镜、口播、Agent 轨迹、22 项门禁、计划/终稿 SHA |
| 7 | BYOK 设置 | `/settings` | `07-settings.png` | 接口、模型、密文 Key 末四位、探活与清除 |
| 8 | 边界与可靠性 | `/about` | `08-about.png` | 程序/模型分工、失败语义与 Agent 协议 |

移动端：

- `09-home-mobile.png`：390×844 首页。
- `10-agent-mobile.png`：390×844 Agent 页，工具列表单列。

桌面截图为 1440×1000（详情页 1440×1200），由 Edge headless + Puppeteer `setViewport` 生成；样例数据库由 `scripts/seed_ui.py` 写入 `build/ui-demo.sqlite3`，只使用合成 Key `sk-demo-1234`。

## 复核要点

- 首页六入口均可点击，均指向对应路由。
- Agent 页明确列出 7 个工具及“最多 5 步 / 两个不同工具”约束。
- 详情页同时展示计划 SHA 与终稿 SHA，门禁逐项显示通过/失败。
- BYOK 页只显示 `****1234` 形态的末四位，不显示明文。
- 390 宽下无横向溢出，统计卡与工具卡改为单列。

# 分镜脚本

脚本→分镜表与口播稿。本仓从「内容/创作」场景的独立任务出发，不做通用聊天壳。

## 当前阶段

阶段 C：运行时模型真实参与核心任务，先只读取证、再归因/解释/生成/规划。Agent 先调 7 个只读工具核对行级事实（总览、单镜、时长、口播、必保词、来源、候选镜头），至少两个不同工具成功后才允许给出最终分镜；程序重算 22 项门禁，确认前逐工具重放观测并重跑门禁。计划、轨迹、终稿 SHA 全部入库。

支持多页 UI（首页、工作台、分镜库、录入、Agent、详情、BYOK、边界）、BYOK 本地密文保存与探活，以及 8 个 CLI 命令。产物经 22 项门禁校验后才允许确认保存。

## 核心模型任务

> 把用户脚本生成可编辑的镜头口播序列并校验总时长

正式产物：分镜表（Markdown 表格）与口播稿（纯文本）。

模型负责镜头设计与文字组织；时长、数字、字幕截取范围、总时长达标与否都由程序先算。Agent 的每次结论必须建立在只读工具观测上，工具失败记为失败观测并可换工具重试。无模型、超时、非法输出、改数字或改写口播都会显式失败，不会伪造成成功。

## 硬事实与来源

样例为合成茶叶品牌短片：6 行脚本、93 字、按每秒 4.2 字算出 22.2 秒，目标 22 秒 ±2.6 秒，判定「达标」。样例只用于链路与门禁验证，不代表真实拍摄记录。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m storyboard_script run --input examples/storyboard-script-case.json
python -m storyboard_script export --report-id SB-XXXXXXXXXXXX --format md
uvicorn storyboard_script.iface.web:app --reload
```

- CLI 8 命令：`intake / run / show / export / revise / confirm / history / doctor`。
- Web 24 路由：入口 `/`、`/workbench`、`/reports-page`、`/intake-page`、`/agent`、`/settings`、`/about`；数据 `/intake`、`GET|POST /reports`、`/reports/{id}`、`/agent/reports`、`/agent/plan`、`/agent/confirm`、`/page`、`/sheet`、`/voiceover`、`/edits`、`/confirm`、`/settings/api`、`/settings/test`、`/settings/clear`、`/sample`、`/healthz`。
- 退出码：2 输入无效、3 模型未配置、4 超时、5 输出或门禁失败、6 改稿被拒、7 找不到、8 已确认或篡改。

## 门禁（22 项）

结构 4（镜数、镜号、枚举、覆盖）、口播 3（逐字、拼接、字幕）、时长 4（每镜、自洽、合计、判定）、画面 3（长度、禁数字、相邻不重复）、覆盖 3（数字、必保词组、来源）、文字 3（标题、摘要长度、锚点）、一致性 2（checks/risks、表格行数）。

## 目录

```text
storyboard_script/
  domain/       spec / facts / model / gate / render / store / engine
                tools / plan / agent / ai_settings
  iface/        Typer CLI / FastAPI Web
  templates/    首页 / 工作台 / 分镜库 / 录入 / Agent / 详情 / BYOK / 边界
examples/       合成输入
scripts/        CI 合成证据、Agent 证据、UI 种子
docs/           商用标准、AI 能力边界、页面、自检、构建状态、截图
tests/          契约 / 事实 / 模型 / 门禁 / 流程 / Agent
```

## 开发边界

- Python 3.10+；依赖区分运行与开发，见 `pyproject.toml`。
- 不在仓库内提交真实 Key；`.env.example` 只列变量名。
- CI 用合成 OpenAI 兼容 HTTP 端点跑真实模型路径；真实模型效果另行记录。
- 商用标准见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

Ophelia Hartwell · GitHub @wushiyi105-jpg · CandiceUrbanova@outlook.com

# 分镜脚本

脚本→分镜表与口播稿。本仓从「内容/创作」场景的独立任务出发，不做通用聊天壳。

## 当前阶段

阶段 B：运行时模型已接入核心任务。程序先算清每行字数、每镜秒数、总时长与目标区间判定，再把行与硬事实交给模型排镜头；模型只决定景别、运镜、节奏、画面、字幕与表演提示，**不能改字数、秒数和判定**。产物经 22 项门禁校验后才允许确认保存。

## 核心模型任务

> 把用户脚本生成可编辑的镜头口播序列并校验总时长

正式产物：分镜表（Markdown 表格）与口播稿（纯文本）。

模型负责镜头设计与文字组织；时长、数字、字幕截取范围、总时长达标与否都由程序先算。无模型、超时、非法输出、改数字或改写口播都会显式失败，不会伪造成成功。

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
- Web 12 端点：`/`、`/intake`、`GET|POST /reports`、`/reports/{id}`、`/page`、`/sheet`、`/voiceover`、`/edits`、`/confirm`、`/sample`、`/healthz`。
- 退出码：2 输入无效、3 模型未配置、4 超时、5 输出或门禁失败、6 改稿被拒、7 找不到、8 已确认或篡改。

## 门禁（22 项）

结构 4（镜数、镜号、枚举、覆盖）、口播 3（逐字、拼接、字幕）、时长 4（每镜、自洽、合计、判定）、画面 3（长度、禁数字、相邻不重复）、覆盖 3（数字、必保词组、来源）、文字 3（标题、摘要长度、锚点）、一致性 2（checks/risks、表格行数）。

## 目录

```text
storyboard_script/
  domain/       spec / facts / model / gate / render / store / engine
  iface/        Typer CLI / FastAPI Web
  templates/    首页与分镜明细页
examples/       合成输入
scripts/        CI 合成证据脚本
docs/           商用标准、AI 能力边界、构建状态
tests/          契约 / 事实 / 模型 / 门禁 / 流程
```

## 开发边界

- Python 3.10+；依赖区分运行与开发，见 `pyproject.toml`。
- 不在仓库内提交真实 Key；`.env.example` 只列变量名。
- CI 用合成 OpenAI 兼容 HTTP 端点跑真实模型路径；真实模型效果另行记录。
- 商用标准见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

大钊 · GitHub @wushiyi105-jpg · 17382987315

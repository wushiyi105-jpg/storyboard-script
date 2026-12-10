# 分镜脚本

脚本→分镜结构化. This repository is an independent task tool for the "内容/创作" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 把用户脚本生成可编辑的镜头口播序列并校验总时长

Formal artifact: 分镜表与口播稿

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m storyboard_script intake --input examples/storyboard-script-case.json --out draft.json
uvicorn storyboard_script.iface.web:app --reload
```

## Author

Dazhao · GitHub @wushiyi105-jpg · 17382987315

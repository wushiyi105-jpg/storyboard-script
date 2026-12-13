# Storyboard Script

Script to storyboard and voiceover script for short vertical video. Independent task tool for content production, not a chat wrapper.

## Stage B

The runtime model now drives the core task. Code measures every line (characters, per-shot seconds, total seconds, target verdict) first; the model only designs shots: framing, camera move, pace, visual, subtitle, performance notes. It cannot change characters, seconds, or the verdict. Results must pass 22 gates before confirmation.

## Core model task

> 把用户脚本生成可编辑的镜头口播序列并校验总时长

Formal artifacts: storyboard table and voiceover script.

## Quick start

```bash
pip install -e ".[dev]"
python -m storyboard_script run --input examples/storyboard-script-case.json
python -m storyboard_script export --report-id SB-XXXXXXXXXXXX --format txt
uvicorn storyboard_script.iface.web:app --reload
```

## Author

Ophelia Hartwell · GitHub @wushiyi105-jpg · CandiceUrbanova@outlook.com

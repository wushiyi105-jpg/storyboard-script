"""FastAPI entry point for storyboard_script."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from storyboard_script import __version__
from storyboard_script.domain.engine import CaseValidationError, build_draft

app = FastAPI(title="分镜脚本", version=__version__)
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "分镜脚本",
            "difference": "脚本→分镜结构化",
            "model_task": "把用户脚本生成可编辑的镜头口播序列并校验总时长",
            "artifact": "分镜表与口播稿",
            "stage": "A · 原创骨架，模型路径待实现",
        },
    )


@app.post("/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}

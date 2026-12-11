"""FastAPI entry point for storyboard_script."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from storyboard_script import __version__
from storyboard_script.domain.engine import (
    AlreadyConfirmedError,
    CaseValidationError,
    EditRejectedError,
    TamperError,
    apply_edits,
    build_draft,
    confirm_report,
    run_report,
)
from storyboard_script.domain.gate import GateFailure
from storyboard_script.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeoutError,
)
from storyboard_script.domain.store import Store

app = FastAPI(title="分镜脚本", version=__version__)
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))
SAMPLE_PATH = Path(__file__).resolve().parents[2] / "examples" / "storyboard-script-case.json"


def _open_store() -> Store:
    return Store()


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, CaseValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, ModelConfigError):
        return HTTPException(status_code=503, detail=f"model not configured: {exc}")
    if isinstance(exc, ModelTimeoutError):
        return HTTPException(status_code=504, detail=str(exc))
    if isinstance(exc, (ModelHTTPError, ModelOutputError)):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, GateFailure):
        failed = [item for item in exc.gates if not item["passed"]]
        return HTTPException(
            status_code=422,
            detail={"message": "gate failure", "failed": failed},
        )
    return HTTPException(status_code=500, detail=str(exc))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    store = _open_store()
    try:
        counts = store.counts()
        recent = store.history(5)
    finally:
        store.close()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "分镜脚本",
            "difference": "脚本→分镜表与口播稿",
            "model_task": "把用户脚本生成可编辑的镜头口播序列并校验总时长",
            "artifact": "分镜表与口播稿",
            "counts": counts,
            "recent": recent,
        },
    )


@app.post("/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise _translate(exc) from exc


@app.get("/reports")
def list_reports(limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
    store = _open_store()
    try:
        rows = store.history(limit)
        counts = store.counts()
    finally:
        store.close()
    return {"counts": counts, "items": rows}


@app.post("/reports")
def create_report(case: dict[str, Any]) -> dict[str, Any]:
    store = _open_store()
    try:
        record = run_report(case, store)
    except Exception as exc:  # noqa: BLE001 - mapped to explicit HTTP codes
        raise _translate(exc) from exc
    finally:
        store.close()
    return {
        "report_id": record["report_id"],
        "title": record["title"],
        "version": record["version"],
        "status": record["status"],
        "shot_count": record["shot_count"],
        "total_seconds": record["total_seconds"],
        "verdict": record["verdict"],
        "gates": len(record["gates"]),
        "proof": record["proof"],
    }


@app.get("/reports/{report_id}")
def get_report(report_id: str) -> dict[str, Any]:
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}")
    return {
        "report_id": record["report_id"],
        "title": record["title"],
        "version": record["version"],
        "status": record["status"],
        "shot_count": record["shot_count"],
        "total_seconds": record["total_seconds"],
        "verdict": record["verdict"],
        "gates": record["gates"],
        "edits": record["edits"],
        "proof": record["proof"],
    }


@app.get("/page", response_class=HTMLResponse)
def page(request: Request, report_id: str = Query(...)) -> HTMLResponse:
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}")
    return templates.TemplateResponse(
        request=request,
        name="card.html",
        context={
            "record": record,
            "shots": record["payload"]["shots"],
            "lines": record["facts"]["lines"],
            "gates": record["gates"],
            "anchors": record["facts"]["anchors"],
        },
    )


@app.get("/sheet", response_class=HTMLResponse)
def sheet(report_id: str = Query(...)) -> HTMLResponse:
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}")
    text = record["storyboard"].replace("&", "&amp;").replace("<", "&lt;")
    return HTMLResponse(
        f"<html><head><meta charset='utf-8'><title>{report_id}</title></head>"
        f"<body><pre>{text}</pre></body></html>"
    )


@app.get("/voiceover", response_class=HTMLResponse)
def voiceover(report_id: str = Query(...)) -> HTMLResponse:
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}")
    text = record["voiceover"].replace("&", "&amp;").replace("<", "&lt;")
    return HTMLResponse(
        f"<html><head><meta charset='utf-8'><title>{report_id}</title></head>"
        f"<body><pre>{text}</pre></body></html>"
    )


@app.post("/edits")
def edits(payload: dict[str, Any]) -> JSONResponse:
    report_id = str(payload.get("report_id", "")).strip()
    changes = payload.get("edits")
    if not report_id or not isinstance(changes, dict):
        raise HTTPException(status_code=422, detail="report_id and edits are required")
    store = _open_store()
    try:
        record = apply_edits(store, report_id, changes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}") from exc
    except AlreadyConfirmedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EditRejectedError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "failed": [g for g in exc.gates if not g["passed"]]},
        ) from exc
    finally:
        store.close()
    return JSONResponse({"report_id": report_id, "version": record["version"]})


@app.post("/confirm")
def confirm(payload: dict[str, Any]) -> JSONResponse:
    report_id = str(payload.get("report_id", "")).strip()
    if not report_id:
        raise HTTPException(status_code=422, detail="report_id is required")
    store = _open_store()
    try:
        record = confirm_report(store, report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"report not found: {report_id}") from exc
    except AlreadyConfirmedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TamperError, GateFailure) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        store.close()
    return JSONResponse({"report_id": report_id, "status": record["status"]})


@app.get("/sample")
def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}

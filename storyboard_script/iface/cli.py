"""Typer command line for storyboard_script."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from storyboard_script import __version__
from storyboard_script.domain.agent import confirm_agent, run_agent_report
from storyboard_script.domain.engine import (
    AlreadyConfirmedError,
    CaseValidationError,
    EditRejectedError,
    ModelOutputError,
    TamperError,
    apply_edits,
    build_draft,
    confirm_report,
    load_case,
    run_report,
)
from storyboard_script.domain.gate import GateFailure
from storyboard_script.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelTimeoutError,
)
from storyboard_script.domain.plan import PlanError
from storyboard_script.domain.store import Store

app = typer.Typer(help="分镜脚本：脚本→分镜表与口播稿")
console = Console()


def _open_store() -> Store:
    return Store()


def _fail(message: str, code: int) -> None:
    console.print(f"[red]{message}[/red]")
    raise typer.Exit(code)


@app.command()
def intake(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Validate a case and write a model-pending draft with hard facts."""
    try:
        case = load_case(input_path)
        draft = build_draft(case)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        _fail(f"输入无效：{exc}", 2)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = draft["hard_fact_summary"]
    console.print(f"[green]已写出草稿：{out}[/green]")
    console.print(
        f"行数 {summary['line_count']} / {summary['total_chars']} 字 / "
        f"{summary['total_seconds']} 秒 / 判定 {summary['verdict']}"
    )


@app.command()
def run(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
) -> None:
    """Call the runtime model once, gate the result and store the report."""
    store = _open_store()
    try:
        record = run_report(load_case(input_path), store)
    except CaseValidationError as exc:
        _fail(f"输入无效：{exc}", 2)
    except ModelConfigError as exc:
        _fail(f"模型未配置：{exc}", 3)
    except ModelTimeoutError as exc:
        _fail(f"模型超时：{exc}", 4)
    except (ModelHTTPError, ModelOutputError, GateFailure) as exc:
        _fail(f"模型输出或门禁失败：{exc}", 5)
    finally:
        store.close()
    console.print(
        f"[green]已生成 {record['report_id']}：{record['shot_count']} 个镜头，"
        f"{record['total_seconds']:.1f} 秒，判定 {record['verdict']}[/green]"
    )
    console.print(record["report_id"])


@app.command()
def agent(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
) -> None:
    """Run the read-only-tool agent, then store the validated storyboard."""
    store = _open_store()
    try:
        record = run_agent_report(load_case(input_path), store)
    except CaseValidationError as exc:
        _fail(f"输入无效：{exc}", 2)
    except ModelConfigError as exc:
        _fail(f"模型未配置：{exc}", 3)
    except ModelTimeoutError as exc:
        _fail(f"模型超时：{exc}", 4)
    except (ModelHTTPError, ModelOutputError, GateFailure, PlanError) as exc:
        _fail(f"模型输出、计划或门禁失败：{exc}", 5)
    finally:
        store.close()
    console.print(
        f"[green]已生成 {record['report_id']}：{record['shot_count']} 个镜头，"
        f"{record['total_seconds']:.1f} 秒，判定 {record['verdict']}[/green]"
    )
    console.print(record["report_id"])


@app.command("agent-confirm")
def agent_confirm(report_id: Annotated[str, typer.Option("--report-id", "-r")]) -> None:
    """Confirm an agent report through the same full provenance check as Web."""
    store = _open_store()
    try:
        record = confirm_agent(store, report_id)
    except KeyError:
        _fail(f"找不到报告：{report_id}", 7)
    except (TamperError, GateFailure, PlanError) as exc:
        _fail(f"确认失败：{exc}", 8)
    finally:
        store.close()
    console.print(f"[green]已确认 {record['report_id']}[/green]")


@app.command()
def show(report_id: Annotated[str, typer.Option("--report-id", "-r")]) -> None:
    """Print one report header."""
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        _fail(f"找不到报告：{report_id}", 7)
    console.print(f"{record['report_id']} v{record['version']} {record['status']}")
    console.print(f"标题：{record['title']}")
    console.print(
        f"镜头 {record['shot_count']} / {record['total_seconds']:.1f} 秒 / "
        f"判定 {record['verdict']} / 门禁 {len(record['gates'])}"
    )
    console.print(f"证据哈希：{record['proof']}")


@app.command()
def export(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    fmt: Annotated[str, typer.Option("--format", "-f")] = "md",
    out: Annotated[Path | None, typer.Option("--out", "-o", dir_okay=False)] = None,
) -> None:
    """Export the storyboard markdown or the plain voiceover script."""
    store = _open_store()
    try:
        record = store.get(report_id)
    finally:
        store.close()
    if record is None:
        _fail(f"找不到报告：{report_id}", 7)
    if fmt not in ("md", "txt"):
        _fail("--format 只能是 md 或 txt", 2)
    text = record["storyboard"] if fmt == "md" else record["voiceover"]
    target = out or Path(f"{report_id}.{fmt}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    console.print(f"[green]已导出 {fmt}：{target}[/green]")
    console.print(text)


@app.command()
def revise(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    edits: Annotated[str, typer.Option("--edits", "-e", help="JSON 编辑指令")],
) -> None:
    """Apply a manual edit and re-run all gates."""
    try:
        payload = json.loads(edits)
    except json.JSONDecodeError as exc:
        _fail(f"编辑指令不是 JSON：{exc}", 2)
    store = _open_store()
    try:
        record = apply_edits(store, report_id, payload)
    except KeyError:
        _fail(f"找不到报告：{report_id}", 7)
    except AlreadyConfirmedError as exc:
        _fail(str(exc), 8)
    except TamperError as exc:
        _fail(f"校验失败：{exc}", 8)
    except EditRejectedError as exc:
        _fail(f"编辑被拒：{exc}", 6)
    finally:
        store.close()
    console.print(f"[green]已更新 {record['report_id']} 到 v{record['version']}[/green]")


@app.command()
def confirm(report_id: Annotated[str, typer.Option("--report-id", "-r")]) -> None:
    """Lock a gated report after verifying its proof hash."""
    store = _open_store()
    try:
        record = confirm_report(store, report_id)
    except KeyError:
        _fail(f"找不到报告：{report_id}", 7)
    except AlreadyConfirmedError as exc:
        _fail(str(exc), 8)
    except (TamperError, GateFailure) as exc:
        _fail(f"确认失败：{exc}", 8)
    finally:
        store.close()
    console.print(f"[green]已确认 {record['report_id']}[/green]")


@app.command()
def history(limit: Annotated[int, typer.Option("--limit", "-n")] = 10) -> None:
    """List recent reports."""
    store = _open_store()
    try:
        rows = store.history(limit)
        counts = store.counts()
    finally:
        store.close()
    console.print(
        f"报告 {counts['sheets']} / 已确认 {counts['confirmed']} / 镜头累计 {counts['shots']}"
    )
    for row in rows:
        console.print(
            f"{row['report_id']} v{row['version']} {row['status']} "
            f"{row['shot_count']} 镜 {row['total_seconds']:.1f}s {row['verdict']}"
        )


@app.command()
def doctor() -> None:
    """Report package, sample and database availability."""
    sample = Path(__file__).resolve().parents[2] / "examples" / "storyboard-script-case.json"
    store = _open_store()
    try:
        counts = store.counts()
    finally:
        store.close()
    console.print(f"package=storyboard_script version={__version__}")
    console.print(f"sample={'ok' if sample.exists() else 'missing'} path={sample}")
    console.print(f"db={store.path} sheets={counts['sheets']}")
    if not sample.exists():
        raise typer.Exit(1)


if __name__ == "__main__":
    app()

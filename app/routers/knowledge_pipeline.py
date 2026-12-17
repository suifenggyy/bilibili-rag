"""Local web controls for the Obsidian Inbox pipeline."""

import asyncio
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from pydantic import BaseModel, Field

from app.services.content_storage import ContentStorageManager
from app.services.knowledge_pipeline.orchestrator import KnowledgePipelineOrchestrator


def require_local_workspace(request: Request) -> None:
    localhost = {"localhost", "127.0.0.1", "::1"}
    origin = request.headers.get("origin")
    try:
        valid_origin = origin is None or urlsplit(origin).hostname in localhost
        valid_host = request.url.hostname in localhost
    except ValueError:
        valid_origin = valid_host = False
    if not request.client or request.client.host not in localhost or not valid_host or not valid_origin:
        raise HTTPException(403, "知识流水线仅允许在本机工作台使用")


router = APIRouter(
    prefix="/api/knowledge-pipeline",
    tags=["Obsidian Knowledge Pipeline"],
    dependencies=[Depends(require_local_workspace)],
)


class FileFailure(BaseModel):
    path: str
    error: str


class RunState(BaseModel):
    status: Literal["idle", "running", "finished", "failed"] = "idle"
    total: int | None = None
    completed: int = 0
    failed: int = 0
    failures: list[FileFailure] = Field(default_factory=list)
    error: str | None = None


_state = RunState()
_task: asyncio.Task[None] | None = None


def _display_path(path: Path, inbox: Path) -> str:
    return path.relative_to(inbox).as_posix()


async def _run_inbox(state: RunState) -> None:
    try:
        pipeline = KnowledgePipelineOrchestrator()
        inbox = ContentStorageManager().get_inbox_dir()
        paths = await pipeline.list_pending_paths()
        state.total = len(paths)
        for path in paths:
            result = await pipeline.process_single_file(path)
            if result.success:
                state.completed += 1
            else:
                state.failed += 1
                state.failures.append(FileFailure(path=_display_path(path, inbox), error=result.error))
        state.status = "finished"
    except Exception:
        logger.exception("Obsidian Inbox 流水线运行失败")
        state.error = "无法完成本次 Inbox 处理，请查看后端日志"
        state.status = "failed"


@router.get("/run")
async def get_run() -> RunState:
    return _state


@router.post("/run", status_code=202)
async def start_run() -> RunState:
    global _state, _task
    if _task is not None and not _task.done():
        raise HTTPException(409, "流水线正在运行")
    _state = RunState(status="running")
    _task = asyncio.create_task(_run_inbox(_state))
    return _state

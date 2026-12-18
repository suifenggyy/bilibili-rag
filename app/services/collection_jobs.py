import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import TypeVar

from loguru import logger
from pydantic import BaseModel, Field

from app.database import get_db_context
from app.services.processing_status import ProcessingStatusService


T = TypeVar("T")


class SelectedCollectionItems(BaseModel):
    item_ids: list[str] | None = Field(default=None, min_length=1)


def select_items(items: list[T], ids: list[str] | None, key: Callable[[T], str]) -> list[T]:
    if ids is None:
        return items
    by_id = {}
    for item in items:
        by_id.setdefault(key(item), item)
    return [by_id[item_id] for item_id in dict.fromkeys(ids) if item_id in by_id]


def item_state(task: dict, item_id: str, state: str) -> None:
    if item_id in task.get("item_states", {}):
        task["item_states"][item_id] = state


async def record_collection_result(
    task: dict, platform: str, item_id: str, title: str, *, md_path: str | None = None,
) -> None:
    if not item_id or ("retry_scope" not in task and item_id not in task.get("item_states", {})):
        return
    service = ProcessingStatusService()
    try:
        async with get_db_context() as db:
            record = await service.get_or_create(db, platform, item_id, title)
            if md_path is not None:
                await service.mark_completed(db, record, md_path)
                record.collection_retry_scope = None
            else:
                if record.stage != "failed":
                    await service.mark_failed(db, record, "export", "未能写入 Markdown，请查看收录日志")
                record.collection_retry_scope = task.get("retry_scope")
            await db.commit()
    except Exception as exc:
        logger.warning("[Collection] 无法记录 {} 条目状态：{}", platform, type(exc).__name__)


async def run_collection_export(
    task: dict, platform: str, worker: Callable[..., Awaitable[None]], *args, **kwargs,
) -> None:
    selected = task.get("item_states", {})
    task["saving_outcome"] = bool(selected) and "retry_scope" in task
    try:
        await worker(*args, **kwargs)
    finally:
        try:
            if task["saving_outcome"]:
                for item_id, state in selected.items():
                    if state in {"pending", "running"}:
                        await record_collection_result(task, platform, item_id, "")
        finally:
            task["saving_outcome"] = False


async def job_events(task: dict, interval: float = 0.25):
    previous = None
    quiet = 0
    while True:
        status = task["status"]
        if status in {"completed", "failed"} and task.get("saving_outcome"):
            status = "running"
        terminal = status in {"completed", "failed"}
        message = task.get("message", "")
        logs = task.get("logs", [])
        raw_states = task.get("item_states", {})
        states = {
            key: "failed" if terminal and state in {"pending", "running"} else state
            for key, state in raw_states.items()
        }
        if terminal and states:
            missing = sum(state in {"pending", "running"} for state in raw_states.values())
            completed = sum(state == "completed" for state in states.values())
            failed = len(states) - completed
            if failed:
                status = "failed" if not completed else status
                summary = f"收录结束：{completed} 条已收录，{failed} 条失败"
                if missing:
                    summary += f"（其中 {missing} 条未处理）"
                if message and task["status"] == "failed":
                    summary += f"：{message}"
                message = summary
                logs = [*logs, summary]
        event = json.dumps({
            "status": status,
            "progress": task.get("progress", 0),
            "message": message,
            "logs": logs,
            "item_states": states,
        }, ensure_ascii=False)
        if event != previous:
            yield f"data: {event}\n\n"
            previous = event
            quiet = 0
        elif quiet * interval >= 10:
            yield ": heartbeat\n\n"
            quiet = 0
        if terminal:
            return
        quiet += 1
        await asyncio.sleep(interval)

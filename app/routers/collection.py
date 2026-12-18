import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db, get_db_context
from app.models import ContentProcessingRecord, DouyinSession, InstapaperSession, PodcastSubscription, YoutubeSession, YoutubeSource
from app.routers import douyin_export, export, favorites, instapaper_export, xiaoyuzhou_knowledge, youtube_knowledge
from app.routers.knowledge_pipeline import require_local_workspace
from app.services.collection_jobs import job_events
from app.services.content_storage import ContentStorageManager
from app.services.douyin import DouyinService
from app.services.instapaper import InstapaperService
from app.services.processing_status import ProcessingStatusService
from app.services.xiaoyuzhou import XiaoyuzhouService
from app.services.youtube import YouTubeService


Platform = Literal["bilibili", "douyin", "instapaper", "youtube", "xiaoyuzhou"]
router = APIRouter(prefix="/api/collection", dependencies=[Depends(require_local_workspace)])


class CandidateRequest(BaseModel):
    session_id: str = ""
    source_ids: list[int] = Field(default_factory=list)
    folders: list[str] = Field(default_factory=list)
    cookie: str = ""
    consumer_key: str = ""
    consumer_secret: str = ""
    email: str = ""
    password: str = ""


class Candidate(BaseModel):
    id: str
    title: str
    status: Literal["pending", "completed", "failed"] = "pending"


class RecordRequest(BaseModel):
    content_id: str = Field(min_length=1)


class RetryRecordRequest(RecordRequest):
    session_id: str = ""


def _record_markdown(record: ContentProcessingRecord) -> Path | None:
    if not record.md_path:
        return None
    try:
        path = Path(record.md_path).expanduser().absolute()
        configured_inbox = ContentStorageManager().get_inbox_dir().absolute()
        inbox = configured_inbox.resolve()
        base = configured_inbox if path.is_relative_to(configured_inbox) else inbox
        relative = path.relative_to(base) if path.is_relative_to(base) else None
        resolved = path.resolve()
        if (relative is None or ".." in relative.parts or resolved != inbox / relative or path.is_symlink() or
                resolved.suffix.lower() != ".md" or (resolved.exists() and not resolved.is_file())):
            raise HTTPException(409, "关联文件不是当前 Inbox 内的普通 Markdown 文件，操作已取消")
        return resolved
    except (OSError, RuntimeError) as exc:
        logger.warning("[Collection] 无法解析 Markdown 路径：{}", type(exc).__name__)
        raise HTTPException(409, "无法确认关联文件的位置，操作已取消") from None


def _open_folder(folder: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(folder))
    else:
        command = ["/usr/bin/open", "-a", "Finder"] if sys.platform == "darwin" else ["xdg-open"]
        subprocess.run([*command, str(folder)], check=True, timeout=10, capture_output=True)


async def _show_folder(folder: Path) -> Response:
    if not folder.is_dir():
        raise HTTPException(404, "本地文件夹不存在")
    try:
        await asyncio.to_thread(_open_folder, folder)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("[Collection] 打开文件夹失败：{}", type(exc).__name__)
        raise HTTPException(500, "无法打开本地文件夹，请检查系统文件管理器") from None
    return Response(status_code=204)


async def _get_record(db: AsyncSession, platform: Platform, content_id: str) -> ContentProcessingRecord:
    record = await db.scalar(select(ContentProcessingRecord).where(
        ContentProcessingRecord.platform == platform, ContentProcessingRecord.content_id == content_id,
    ))
    if record is None:
        raise HTTPException(404, "收录记录不存在")
    return record


# A missing value means the request is still starting or deleting the record.
_record_actions: dict[tuple[Platform, str], dict | None] = {}


def _reserve_record(platform: Platform, content_id: str) -> tuple[Platform, str]:
    key = (platform, content_id)
    if key in _record_actions:
        task = _record_actions[key]
        if task is None or task.get("saving_outcome") or task["status"] not in {"completed", "failed"}:
            raise HTTPException(409, "该条目正在处理，请稍后再试")
    _record_actions[key] = None
    return key


@router.post("/inbox/open", status_code=204)
async def open_inbox():
    return await _show_folder(ContentStorageManager().get_inbox_dir().resolve())


@router.post("/{platform}/records/open", status_code=204)
async def open_record_folder(platform: Platform, req: RecordRequest, db: AsyncSession = Depends(get_db)):
    record = await _get_record(db, platform, req.content_id)
    if not record.md_path:
        raise HTTPException(404, "该记录没有关联的 Markdown 路径")
    return await _show_folder(Path(record.md_path).expanduser().parent.absolute())


@router.delete("/{platform}/records", status_code=204)
async def delete_failed_record(platform: Platform, req: RecordRequest, db: AsyncSession = Depends(get_db)):
    key = _reserve_record(platform, req.content_id)
    try:
        record = await _get_record(db, platform, req.content_id)
        if record.stage != "failed":
            raise HTTPException(409, "只能删除失败记录")
        await db.delete(record)
        await db.flush()
        path = _record_markdown(record)
        if path is not None:
            try:
                if path.exists() and (
                    not record.md_sha256 or ProcessingStatusService.markdown_digest(path) != record.md_sha256
                ):
                    raise HTTPException(409, "关联 Markdown 已修改或无法核对原文件，收录记录和文件均已保留")
                path.unlink(missing_ok=True)
            except OSError as exc:
                await db.rollback()
                logger.warning("[Collection] 删除 Markdown 失败：{}", type(exc).__name__)
                raise HTTPException(500, "无法删除本地 Markdown，收录记录已保留") from None
        await db.commit()
        return Response(status_code=204)
    finally:
        _record_actions.pop(key, None)


@router.post("/{platform}/records/retry")
async def retry_failed_record(
    platform: Platform, req: RetryRecordRequest, request: Request,
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db),
):
    key = _reserve_record(platform, req.content_id)
    try:
        record = await _get_record(db, platform, req.content_id)
        if record.stage != "failed":
            raise HTTPException(409, "只能重试失败记录")
        scope = record.collection_retry_scope
        if scope is None:
            raise HTTPException(409, "此记录没有可复用的来源或会话信息，请到原来源页重新勾选收录")
        item_ids = [req.content_id]
        if platform == "bilibili":
            result = await export.start_export(
                export.ExportRequest(folder_ids=scope["source_ids"], item_ids=item_ids),
                background_tasks, session_id=req.session_id,
            )
            job_id = result["job_id"]
        elif platform == "douyin":
            cookie = ""
            if scope.get("use_saved_session"):
                cookie = await db.scalar(select(DouyinSession.cookie_str).where(DouyinSession.session_id == req.session_id))
                if not cookie:
                    raise HTTPException(409, "没有可复用的抖音会话，请先在抖音收录页登录，或在原页面重新勾选")
            result = await douyin_export.start_douyin_export(
                douyin_export.DouyinExportRequest(cookie=cookie, item_ids=item_ids, refresh_collection_cache=True),
                background_tasks, request,
            )
            job_id = result["job_id"]
        elif platform == "instapaper":
            credentials = instapaper_export.InstapaperCredentials(consumer_key="", consumer_secret="", email="", password="")
            if scope.get("use_saved_session"):
                saved = await db.scalar(select(InstapaperSession).where(InstapaperSession.session_id == req.session_id))
                if not saved or not all((saved.consumer_key, saved.consumer_secret, saved.email, saved.password)):
                    raise HTTPException(409, "没有可复用的 Instapaper 会话，请先在收录页验证登录")
                credentials = instapaper_export.InstapaperCredentials(
                    consumer_key=saved.consumer_key, consumer_secret=saved.consumer_secret,
                    email=saved.email, password=saved.password,
                )
            result = await instapaper_export.start_instapaper_export(
                instapaper_export.InstapaperExportRequest(
                    **credentials.model_dump(), folders=scope["folders"], item_ids=item_ids,
                ),
                background_tasks, request,
            )
            job_id = result["job_id"]
        elif platform == "youtube":
            result = await youtube_knowledge.start_markdown_export(
                youtube_knowledge.BuildRequest(
                    session_id=req.session_id, source_ids=scope["source_ids"], item_ids=item_ids,
                ), background_tasks, db,
            )
            job_id = result.task_id
        else:
            result = await xiaoyuzhou_knowledge.start_markdown_export(
                xiaoyuzhou_knowledge.BuildRequest(
                    session_id=req.session_id, subscription_ids=scope["source_ids"], item_ids=item_ids,
                ), background_tasks, db,
            )
            job_id = result.task_id
        task = _get_job(platform, job_id)
        _record_actions[key] = task

        async def release():
            if _record_actions.get(key) is task:
                _record_actions.pop(key, None)

        background_tasks.add_task(release)
        return {"job_id": job_id}
    finally:
        if _record_actions.get(key) is None:
            _record_actions.pop(key, None)


async def _discover(
    platform: Platform, req: CandidateRequest, request: Request, db: AsyncSession,
) -> list[tuple[str | int | None, str | None]]:
    if platform == "bilibili":
        rows = []
        for folder_id in req.source_ids:
            data = await favorites.get_all_favorite_videos(folder_id, req.session_id)
            rows.extend((video["bvid"], video.get("title")) for video in data["videos"])
        return rows
    if platform == "douyin":
        cookie = req.cookie.strip() or settings.douyin_cookie
        if not cookie:
            raise HTTPException(400, "请先配置抖音 Cookie")
        service = DouyinService(cookie=cookie)
        try:
            raw = await service.get_all_collection_videos(
                after_date=settings.douyin_after_date or None, refresh_cache=True,
            )
            videos = map(service.parse_video_info, raw)
            return [(video["aweme_id"], video.get("title")) for video in videos]
        finally:
            await service.close()
    if platform == "instapaper":
        creds = instapaper_export.resolve_workspace_credentials(
            request, req.consumer_key, req.consumer_secret, req.email, req.password,
        )
        if not all(creds.model_dump().values()):
            raise HTTPException(400, "请先配置 Instapaper 凭据")
        service = InstapaperService(creds.consumer_key, creds.consumer_secret)
        try:
            await service.login(creds.email, creds.password)
            rows = []
            for folder in req.folders:
                bookmarks = await service.get_all_bookmarks(folder)
                rows.extend((bookmark.get("bookmark_id"), bookmark.get("title") or bookmark.get("url")) for bookmark in bookmarks)
            return rows
        finally:
            await service.close()
    if platform == "youtube":
        sources = (await db.scalars(select(YoutubeSource).where(
            YoutubeSource.session_id == req.session_id, YoutubeSource.id.in_(req.source_ids),
        ).order_by(YoutubeSource.id))).all()
        if len(sources) != len(set(req.source_ids)):
            raise HTTPException(404, "部分 YouTube 来源不存在，请刷新来源")
        credentials = await db.scalar(select(YoutubeSession.cookie_content).where(YoutubeSession.session_id == req.session_id))
        with TemporaryDirectory() as directory:
            cookie_file = None
            if credentials:
                cookie_file = Path(directory) / "cookies.txt"
                cookie_file.write_text(credentials, encoding="utf-8")
            service = YouTubeService(cookie_file=str(cookie_file) if cookie_file else None)
            rows = []
            for source in sources:
                if source.source_type == "video":
                    video = await service.extract_video_info(source.source_url)
                    if not video:
                        raise HTTPException(502, "无法读取 YouTube 视频")
                    videos = [video]
                else:
                    videos = await service.extract_playlist_videos(
                        source.source_url, after_date=source.after_date, raise_on_error=True,
                    )
                rows.extend((video.get("video_id"), video.get("title")) for video in videos)
            return rows
    subs = (await db.scalars(select(PodcastSubscription).where(
        PodcastSubscription.session_id == req.session_id, PodcastSubscription.id.in_(req.source_ids),
    ).order_by(PodcastSubscription.id))).all()
    if len(subs) != len(set(req.source_ids)):
        raise HTTPException(404, "部分小宇宙订阅不存在，请刷新订阅")
    service = XiaoyuzhouService()
    rows = []
    for sub in subs:
        episodes = await service.get_episodes_from_rss(
            sub.rss_url or service.build_rss_url(sub.podcast_id), limit=0, raise_on_error=True,
        )
        rows.extend((episode.get("episode_id"), episode.get("title")) for episode in episodes)
    return rows


async def _discover_candidates(
    platform: Platform, req: CandidateRequest, request: Request, db: AsyncSession,
) -> dict[str, Candidate]:
    try:
        rows = await _discover(platform, req, request, db)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("[Collection] {} 刷新失败：{}", platform, type(exc).__name__)
        raise HTTPException(502, "无法获取可收录内容，请检查平台连接或登录状态") from None

    candidates: dict[str, Candidate] = {}
    for item_id, title in rows:
        if item_id:
            key = str(item_id)
            candidates.setdefault(key, Candidate(id=key, title=title or key))
    return candidates


async def _check_candidate_status(platform: Platform, candidates: dict[str, Candidate], db: AsyncSession) -> None:
    ids = list(candidates)
    for offset in range(0, len(ids), 500):
        records = await db.scalars(select(ContentProcessingRecord).where(
            ContentProcessingRecord.platform == platform,
            ContentProcessingRecord.content_id.in_(ids[offset:offset + 500]),
        ))
        for record in records:
            if record.md_path and Path(record.md_path).is_file():
                candidates[record.content_id].status = "completed"
            elif record.stage == "failed":
                candidates[record.content_id].status = "failed"
    if candidates:
        source_dir = ContentStorageManager().get_inbox_dir() / platform
        for path in source_dir.glob("*/*.md"):
            # YouTube IDs can contain underscores. Check each possible suffix.
            parts = path.stem.split("_")
            for index in range(len(parts) - 1, 0, -1):
                item_id = "_".join(parts[index:])
                if item_id in candidates:
                    candidates[item_id].status = "completed"
                    break


async def _candidate_events(platform: Platform, req: CandidateRequest, request: Request):
    def line(event_type: str, message: str, **fields) -> str:
        return json.dumps({"type": event_type, "message": message, **fields}, ensure_ascii=False) + "\n"

    label = {"bilibili": "B 站", "douyin": "抖音", "instapaper": "Instapaper", "youtube": "YouTube", "xiaoyuzhou": "小宇宙"}[platform]
    yield line("log", f"正在获取 {label} 来源列表…")
    try:
        # FastAPI 0.115 closes yield dependencies before the response body runs.
        async with get_db_context() as db:
            candidates = await _discover_candidates(platform, req, request, db)
            yield line("log", f"获取到 {len(candidates)} 条内容，正在核对收录记录和 Markdown 文件…")
            await _check_candidate_status(platform, candidates, db)
    except HTTPException as exc:
        if exc.status_code in {400, 401, 404} and isinstance(exc.detail, str):
            yield line("error", exc.detail)
        else:
            yield line("error", "无法获取可收录内容，请检查平台连接或登录状态")
        return
    except Exception as exc:
        logger.warning("[Collection] {} 核对收录状态失败：{}", platform, type(exc).__name__)
        yield line("error", "无法核对收录状态，请查看后端日志")
        return
    completed = sum(item.status == "completed" for item in candidates.values())
    failed = sum(item.status == "failed" for item in candidates.values())
    pending = len(candidates) - completed - failed
    yield line("result", f"刷新完成：未收录 {pending} 条，已收录 {completed} 条，失败 {failed} 条",
               items=[item.model_dump() for item in candidates.values()])


@router.post("/{platform}/candidates", response_model=list[Candidate])
async def list_candidates(platform: Platform, req: CandidateRequest, request: Request, db: AsyncSession = Depends(get_db)):
    media_type = "application/x-ndjson"
    if media_type in [value.strip() for value in request.headers.get("accept", "").split(",")]:
        return StreamingResponse(_candidate_events(platform, req, request), media_type=media_type, headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "Vary": "Accept",
        })
    candidates = await _discover_candidates(platform, req, request, db)
    await _check_candidate_status(platform, candidates, db)
    return list(candidates.values())


def _get_job(platform: Platform, job_id: str) -> dict:
    jobs = {
        "bilibili": export.export_tasks,
        "douyin": douyin_export.douyin_export_tasks,
        "instapaper": instapaper_export.instapaper_export_tasks,
        "youtube": youtube_knowledge._build_tasks,
        "xiaoyuzhou": xiaoyuzhou_knowledge._build_tasks,
    }
    task = jobs[platform].get(job_id)
    if task is None:
        raise HTTPException(404, "收录任务不存在或已过期")
    return task


@router.head("/{platform}/jobs/{job_id}/events", status_code=204)
async def collection_job_available(platform: Platform, job_id: str):
    _get_job(platform, job_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/{platform}/jobs/{job_id}/events")
async def collection_events(platform: Platform, job_id: str):
    return StreamingResponse(job_events(_get_job(platform, job_id)), media_type="text/event-stream", headers={
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
    })

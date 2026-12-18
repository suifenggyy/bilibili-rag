"""Local settings editor for existing workbench configuration."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from loguru import logger
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import YoutubeSession
from app.routers.knowledge_pipeline import require_local_workspace
from app.services.workspace_settings import SettingsConflict, WorkspaceSettings

class WorkspaceSettingsRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(
                    422, "配置请求格式无效", headers={"Cache-Control": "no-store"}
                ) from None

        return handle


router = APIRouter(
    prefix="/api/settings", dependencies=[Depends(require_local_workspace)], route_class=WorkspaceSettingsRoute
)


class SaveSettings(BaseModel):
    version: str
    changes: dict[str, str | None]


class RevealSetting(BaseModel):
    key: str


class ExistingYoutubeCookie(BaseModel):
    session_id: str


@router.get("/env")
async def read_settings(response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        return WorkspaceSettings().read()
    except (OSError, ValueError):
        logger.warning("无法读取工作台配置")
        raise HTTPException(500, "无法读取配置；请检查本机 .env") from None


@router.put("/env")
async def save_settings(request: SaveSettings, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        store = WorkspaceSettings()
        store.save(request.version, request.changes)
        return store.read()
    except SettingsConflict:
        raise HTTPException(409, ".env 已在外部更新，请重新加载") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except OSError:
        logger.warning("无法写入工作台配置")
        raise HTTPException(500, "无法保存 .env；请检查文件权限") from None


@router.post("/env/reveal")
async def reveal_setting(request: RevealSetting, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"value": WorkspaceSettings().reveal(request.key)}
    except KeyError:
        raise HTTPException(404, "配置项不存在") from None
    except (OSError, ValueError):
        logger.warning("无法读取工作台配置项")
        raise HTTPException(500, "无法读取配置；请检查本机 .env") from None


@router.post("/youtube-cookie/reveal")
async def reveal_youtube_cookie(request: ExistingYoutubeCookie, response: Response, db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    result = await db.execute(select(YoutubeSession).where(YoutubeSession.session_id == request.session_id))
    session = result.scalar_one_or_none()
    return {"value": session.cookie_content if session else None}

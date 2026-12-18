"""
Bilibili RAG 知识库系统

主应用入口
"""
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
import sys

from app.config import settings, ensure_directories, use_settings
from app.database import init_db
from app.routers import auth, favorites, knowledge, chat, export, douyin_export, instapaper_export
from app.routers import youtube_knowledge, xiaoyuzhou_knowledge, content_retry, knowledge_pipeline
from app.routers import collection, workspace_settings
from app.services.workspace_settings import WorkspaceSettings
from fastapi.routing import APIRouter


# 配置日志
logger.remove()
logger.add(
    sys.stdout,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    level="DEBUG" if settings.debug else "INFO"
)
logger.add(
    "logs/app.log",
    rotation="10 MB",
    retention="7 days",
    level="DEBUG"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时
    logger.info("🚀 Bilibili RAG 知识库系统启动中...")
    ensure_directories()
    await init_db()
    logger.info("✅ 数据库初始化完成")
    
    yield
    
    # 关闭时
    logger.info("👋 应用关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title="Bilibili RAG 知识库系统",
    description="""
## 项目简介

将你的 B站收藏夹变成可对话的知识库！

### 功能特性

- 🔐 **B站扫码登录** - 安全便捷
- 📁 **收藏夹管理** - 查看和选择收藏夹
- 🤖 **AI 内容提取** - 自动获取视频摘要/字幕
- 💬 **智能问答** - 基于收藏内容回答问题
- 🔍 **语义搜索** - 快速找到相关视频

### 技术栈

- FastAPI + LangChain + ChromaDB
- B站 API (非官方)
    """,
    version="0.1.0",
    lifespan=lifespan
)


# 注册路由
app.include_router(auth.router)
app.include_router(favorites.router)
app.include_router(knowledge.router)
app.include_router(chat.router)
app.include_router(export.router)
app.include_router(douyin_export.router)
app.include_router(instapaper_export.router)
app.include_router(youtube_knowledge.router)
app.include_router(xiaoyuzhou_knowledge.router)
app.include_router(content_retry.router)
app.include_router(knowledge_pipeline.router)
app.include_router(workspace_settings.router)
app.include_router(collection.router)


_LIVE_SETTINGS_ROUTES = {
    ("POST", "/export/start"),
    ("POST", "/douyin-export/start"),
    ("POST", "/douyin-export/creators/sync"),
    ("POST", "/instapaper-export/start"),
    ("POST", "/instapaper-export/folders"),
    ("POST", "/youtube/export"),
    ("POST", "/xiaoyuzhou/export"),
    ("POST", "/api/knowledge-pipeline/run"),
    ("GET", "/api/settings/prefill"),
}


@app.middleware("http")
async def apply_workspace_settings(request: Request, call_next):
    path = request.url.path.rstrip("/")
    collection_action = path.startswith("/api/collection/") and (
        (request.method == "POST" and path.endswith(("/candidates", "/open", "/records/retry")))
        or (request.method == "DELETE" and path.endswith("/records"))
    )
    if (request.method, path) not in _LIVE_SETTINGS_ROUTES and not collection_action:
        return await call_next(request)
    try:
        snapshot = WorkspaceSettings().snapshot()
    except (OSError, ValueError):
        logger.warning("无法加载工作台配置，未启动任务")
        return JSONResponse({"detail": "无法加载 .env，请检查配置"}, status_code=503)
    with use_settings(snapshot):
        return await call_next(request)


# 让配置加载失败的响应也带有 CORS 响应头。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应该限制
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- 配置预填充接口 ----
_settings_router = APIRouter(
    prefix="/api/settings", tags=["settings"],
    dependencies=[Depends(knowledge_pipeline.require_local_workspace)],
)

@_settings_router.get("/prefill")
async def get_prefill(response: Response):
    """返回本机收录表单所需的预填充值。"""
    response.headers["Cache-Control"] = "no-store"
    return {
        "douyin_cookie": settings.douyin_cookie or "",
        "instapaper_consumer_key": settings.instapaper_consumer_key or "",
        "instapaper_consumer_secret": settings.instapaper_consumer_secret or "",
        "instapaper_email": settings.instapaper_email or "",
        "instapaper_password": settings.instapaper_password or "",
    }

app.include_router(_settings_router)


@app.get("/")
async def root():
    """API 根路径"""
    return {
        "message": "🎬 Bilibili RAG 知识库系统",
        "version": "0.1.0",
        "docs": "/docs",
        "status": "running"
    }


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.debug
    )

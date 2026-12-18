"""Read and update the workbench's existing dotenv file."""

import hashlib
import os
import re
import tempfile
from io import StringIO
from pathlib import Path
from threading import Lock

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from app.config import Settings

_KEY = re.compile(r"[A-Z_][A-Z0-9_]*\Z")
_SENSITIVE = re.compile(r"KEY|PASSWORD|SECRET|TOKEN|COOKIE|CREDENTIAL|DATABASE_URL")
_RESTART = {"APP_HOST", "APP_PORT", "DEBUG", "DATABASE_URL", "CHROMA_PERSIST_DIRECTORY"}
_LOCK = Lock()

_DESCRIPTIONS = {
    "OPENAI_API_KEY": "访问默认 OpenAI 兼容模型服务的密钥；也可使用 DASHSCOPE_API_KEY 别名。",
    "DASHSCOPE_API_KEY": "阿里云百炼 API 密钥，也是 OPENAI_API_KEY 的兼容别名。",
    "OPENAI_BASE_URL": "默认 OpenAI 兼容模型服务地址，用于文本生成或向量化，通常以 /v1 结尾。",
    "LLM_MODEL": "未为任务单独指定模型时使用的默认文本模型名称。",
    "EMBEDDING_MODEL": "旧向量知识库将文本转换为向量时使用的模型，不影响 Markdown 收录。",
    "ASR_BACKEND": "各视频和播客来源共用的语音转写方式：百炼、Ollama 或本地 Whisper。",
    "DASHSCOPE_BASE_URL": "阿里云百炼原生接口地址，用于语音转写，不是文本模型的兼容接口。",
    "ASR_MODEL": "百炼转写在线音频时使用的模型；可用逗号分隔备选模型。",
    "ASR_TIMEOUT": "单次百炼转写的最长等待时间，单位为秒。",
    "ASR_MODEL_LOCAL": "将下载到本地的音频交给百炼转写时使用的模型；不代表离线运行。",
    "ASR_INPUT_FORMAT": "提交给百炼的本地音频编码格式，例如 pcm。",
    "ASR_CONCURRENCY": "批量收录并行处理的音视频条目数；过高可能触发限流或占满本机资源。",
    "OLLAMA_BASE_URL": "本机或局域网 Ollama 服务的访问地址。",
    "OLLAMA_ASR_MODEL": "通过 Ollama 转写音频时使用的模型名称。",
    "OLLAMA_ASR_LANGUAGE": "Ollama 转写的音频语言，例如 zh 表示中文。",
    "TEXT_MODEL_CORRECTION_PROMPT": "指导文本模型修正转写错误、标点和段落的提示词。",
    "TEXT_MODEL_SUMMARY_PROMPT": "指导文本模型提炼摘要、要点和标签的提示词。",
    "TEXT_MODEL_CORRECTION_CHUNK_SIZE": "转写稿纠错时每段最多包含的字符数。",
    "TEXT_MODEL_SUMMARY_CHUNK_SIZE": "生成摘要时每段最多包含的字符数。",
    "TEXT_MODEL_BACKEND": "旧版文本后处理服务选项；当前统一模型配置优先使用任务角色。",
    "TEXT_MODEL_BASE_URL": "旧版文本后处理服务地址，供仍使用该配置的调用方使用。",
    "TEXT_MODEL_NAME": "旧版文本后处理模型名称，供仍使用该配置的调用方使用。",
    "LOCAL_OPENAI_BASE_URL": "名为 localopenai 的本地 OpenAI 兼容模型服务地址。",
    "LOCAL_OPENAI_MODEL": "localopenai 配置使用的模型名称。",
    "OMLX_BASE_URL": "本地 oMLX 模型服务地址。",
    "OMLX_MODEL": "oMLX 配置使用的模型名称。",
    "WHISPER_MODEL": "本地 Whisper 模型大小或名称，例如 small；更大的模型通常需要更多资源。",
    "WHISPER_LANGUAGE": "本地 Whisper 转写的音频语言，例如 zh 表示中文。",
    "DOUYIN_COOKIE": "读取抖音收藏的默认登录凭据；没有手动覆盖时使用，请勿泄露。",
    "DOUYIN_API_BASE_URL": "抖音收藏和作品请求使用的平台接口地址。",
    "DOUYIN_USER_AGENT": "访问抖音接口时发送的浏览器标识；通常无需修改。",
    "DOUYIN_OUTPUT_DIR": "旧版抖音导出目录配置；工作台收录写入 Obsidian Inbox。",
    "DOUYIN_AFTER_DATE": "抖音收藏收录的默认起始日期，格式为 YYYY-MM-DD；留空不限制。",
    "INSTAPAPER_AFTER_DATE": "Instapaper 导出脚本的默认起始日期，格式为 YYYY-MM-DD。",
    "YOUTUBE_AFTER_DATE": "YouTube 新增来源或脚本导出的默认起始日期，格式为 YYYY-MM-DD。",
    "XIAOYUZHOU_AFTER_DATE": "小宇宙导出脚本的默认起始日期，格式为 YYYY-MM-DD。",
    "BILIBILI_AFTER_DATE": "B 站收藏导出脚本的默认起始日期，格式为 YYYY-MM-DD。",
    "XHS_COOKIE": "小红书采集使用的登录 Cookie，请勿泄露。",
    "XHS_AFTER_DATE": "小红书采集的默认起始日期，格式为 YYYY-MM-DD。",
    "XHS_COMMENT_LIMIT": "每篇小红书笔记最多收录的评论条数。",
    "XHS_REQUEST_INTERVAL": "小红书请求之间的等待时间，单位为秒。",
    "XHS_SESSION_FILE": "保存小红书登录会话的本地文件路径。",
    "XIAOYUZHOU_ACCESS_TOKEN": "小宇宙导出脚本使用的访问令牌，不替代工作台短信登录。",
    "XIAOYUZHOU_REFRESH_TOKEN": "小宇宙导出脚本刷新访问令牌时使用的凭据。",
    "YOUTUBE_SOURCES": "YouTube 导出脚本读取的来源链接，多个链接以逗号分隔。",
    "YOUTUBE_COOKIES": "YouTube 导出脚本使用的 Cookie；工作台的 Cookie 另在 YouTube 面板管理。",
    "YOUTUBE_COOKIE_FILE": "YouTube 导出脚本使用的 Netscape 格式 Cookie 文件路径。",
    "YOUTUBE_LIMIT": "YouTube 导出脚本的处理条目上限；0 表示不限。",
    "COLLECTION_OUTPUT_DIR": "旧版收藏导出目录，供历史数据导入使用；当前工作台写入 Inbox。",
    "CONTENT_WORKSPACE_ROOT": "临时音频、转写中间文件等收录缓存所在的根目录。",
    "CONTENT_WORKSPACE_MAX_SIZE_BYTES": "触发收录缓存清理的空间阈值，单位为字节。",
    "CONTENT_WORKSPACE_RETENTION_DAYS": "达到空间清理阈值时，用于判断旧缓存文件的保留天数。",
    "OBSIDIAN_VAULT_ROOT": "Obsidian 仓库的本地根目录。",
    "OBSIDIAN_INBOX_DIR": "仓库内存放待处理收录 Markdown 的相对目录。",
    "OBSIDIAN_KNOWLEDGE_DIR": "仓库内保存知识流水线生成笔记的相对目录。",
    "OBSIDIAN_TOPICS_DIR": "仓库内保存主题索引页的相对目录。",
    "OBSIDIAN_DAILY_DIR": "仓库内保存日记或每日汇总的相对目录。",
    "OBSIDIAN_META_DIR": "仓库内保存知识流水线日志和元数据的相对目录。",
    "OBSIDIAN_LOCAL_REST_URL": "Obsidian Local REST API 插件的本地服务地址。",
    "OBSIDIAN_LOCAL_REST_API_KEY": "访问 Obsidian Local REST API 插件的密钥，请勿泄露。",
    "OBSIDIAN_WRITE_BACKEND": "知识流水线写入 Obsidian 时采用的后端，例如插件 API 或本地文件系统。",
    "TAVILY_API_KEY": "访问 Tavily 网页搜索服务时使用的密钥。",
    "KNOWLEDGE_CLASSIFICATION_TIMEOUT": "知识流水线等待分类模型的时间上限，单位为秒。",
    "KNOWLEDGE_TOPIC_PATH_PROMPT": "判断收录内容应归入哪条主题路径的提示词。",
    "KNOWLEDGE_NOTE_DISTILL_PROMPT": "把收录正文提炼成结构化知识笔记的提示词。",
    "KNOWLEDGE_TOPIC_SUMMARY_DECISION_PROMPT": "判断主题页是否需要更新摘要的提示词。",
    "KNOWLEDGE_TOPIC_SUMMARY_PROMPT": "生成或更新主题页摘要的提示词。",
    "KNOWLEDGE_TOPIC_DETAIL_PROMPT": "生成主题页详细内容的提示词。",
    "KNOWLEDGE_REPAIR_PROMPT": "知识库诊断时指导模型修复结构问题的提示词。",
    "KNOWLEDGE_TOPIC_DEDUP_PROMPT": "识别并合并重复主题时使用的提示词。",
    "KNOWLEDGE_MIN_BODY_CHARS": "知识流水线接受的最少正文字符数；低于该值的内容不进入正常提炼。",
    "INSTAPAPER_CONSUMER_KEY": "Instapaper API 应用的 Consumer Key，用于申请登录授权。",
    "INSTAPAPER_CONSUMER_SECRET": "与 Instapaper Consumer Key 配套的应用密钥。",
    "INSTAPAPER_EMAIL": "工作台未手动指定账号时使用的 Instapaper 登录邮箱。",
    "INSTAPAPER_PASSWORD": "默认 Instapaper 账号的密码，请勿泄露。",
    "APP_HOST": "后端监听的网络地址；127.0.0.1 仅本机可访问。",
    "APP_PORT": "后端监听的端口；变更后前端也需指向新端口。",
    "DEBUG": "是否开启开发调试行为，包括更详细的数据库日志。",
    "DATABASE_URL": "保存收录记录、登录会话等数据的数据库连接地址。",
    "CHROMA_PERSIST_DIRECTORY": "旧向量知识库 ChromaDB 的本地存储目录，不影响收录与知识流水线。",
}

_ROLE_LABELS = {
    "RAG_QA": "旧向量问答", "RAG_SUMMARIZE": "旧向量摘要", "RAG_EMBEDDING": "旧向量嵌入",
    "CHAT": "旧网页聊天", "CHAT_ROUTING": "旧聊天意图路由", "KNOWLEDGE_DISTILL": "知识笔记提炼",
    "KNOWLEDGE_TOPIC_PATH": "知识主题归类", "KNOWLEDGE_TOPIC_SUMMARY": "主题摘要",
    "KNOWLEDGE_TOPIC_DETAIL": "主题详情", "KNOWLEDGE_CLASSIFY": "知识分类",
    "KNOWLEDGE_TOPIC_DEDUP": "主题去重", "ASR_CORRECTION": "转写稿纠错", "CONTENT_SUMMARY": "收录摘要",
}


def _description(key: str) -> str:
    if key in _DESCRIPTIONS:
        return _DESCRIPTIONS[key]
    provider = re.fullmatch(r"LLM_PROVIDER_([A-Z0-9_]+)_(BASE_URL|API_KEY)", key)
    if provider:
        name, field = provider.groups()
        return f"模型提供方 {name} 的" + ("服务地址。" if field == "BASE_URL" else "访问密钥。")
    role = re.fullmatch(r"LLM_([A-Z0-9_]+)_(MODEL|TEMPERATURE|TIMEOUT|MAX_TOKENS)", key)
    if role:
        name, field = role.groups()
        meaning = {
            "MODEL": "模型，可用 提供方:模型名 指定服务和模型。",
            "TEMPERATURE": "采样温度；较低时输出通常更稳定。",
            "TIMEOUT": "请求超时时间，单位为秒。",
            "MAX_TOKENS": "单次响应最多输出的词元数。",
        }[field]
        return f"「{_ROLE_LABELS.get(name, name)}」任务的{meaning}"
    return "用途未知：此项来自现有 .env，工作台无法确认由哪个脚本或服务读取。"


class SettingsConflict(Exception):
    pass


def _known_keys() -> dict[str, str]:
    result = {}
    for name, field in Settings.model_fields.items():
        extra = field.json_schema_extra or {}
        key = extra.get("env", name.upper())
        result[key] = name
        for alias in getattr(field.validation_alias, "choices", ()):
            result[alias] = name
    return result


_KNOWN = _known_keys()


def _display_key(key: str) -> str:
    return key.upper() if key.upper() in _KNOWN else key


def _sensitive(key: str) -> bool:
    return key not in _KNOWN or bool(_SENSITIVE.search(key)) or key.endswith(("_URL", "_PROMPT"))


def _group(key: str) -> str:
    if key.startswith(("ASR_", "OLLAMA_", "WHISPER_", "DASHSCOPE_ASR_")):
        return "语音转写"
    if key.startswith(("LLM_", "TEXT_MODEL_", "OPENAI_", "DASHSCOPE_", "EMBEDDING_")):
        return "模型"
    if key.startswith(("OBSIDIAN_", "KNOWLEDGE_")):
        return "Obsidian 与知识流水线"
    if key.startswith(("BILI", "DOUYIN_", "INSTAPAPER_", "YOUTUBE_", "XIAOYUZHOU_", "XHS_")):
        return "收藏来源"
    return "其他"


class WorkspaceSettings:
    def __init__(self, path: Path = Path(".env")):
        self.path = path

    def _text(self) -> str:
        try:
            return self.path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            return ""

    @staticmethod
    def _version(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def snapshot(self) -> tuple[Settings, dict[str, str | None]]:
        return Settings(_env_file=self.path), dict(dotenv_values(self.path))

    def read(self) -> dict:
        text = self._text()
        stored = {_display_key(key): value for key, value in dotenv_values(stream=StringIO(text), interpolate=False).items()}
        process_env = {_display_key(key): value for key, value in os.environ.items()}
        try:
            effective = Settings(_env_file=self.path)
        except ValueError:
            effective = None
        items = []
        for key in sorted(set(_KNOWN) | set(stored)):
            if not _KEY.fullmatch(key):
                continue
            sensitive = _sensitive(key)
            raw = stored.get(key)
            override = key in process_env or any(
                alias in process_env for alias, field in _KNOWN.items() if field == _KNOWN.get(key)
            )
            value = process_env.get(key, raw)
            if effective is not None and key in _KNOWN and not sensitive:
                resolved = getattr(effective, _KNOWN[key])
                value = None if resolved is None else str(resolved)
            items.append({
                "key": key, "group": _group(key), "value": None if sensitive else value,
                "description": _description(key),
                "sensitive": sensitive, "configured": bool(raw or value), "stored": key in stored,
                "overridden": override, "restart_required": key in _RESTART,
            })
        return {"version": self._version(text), "items": items}

    def reveal(self, key: str) -> str | None:
        stored = {_display_key(key): value for key, value in dotenv_values(stream=StringIO(self._text()), interpolate=False).items()}
        if not _KEY.fullmatch(key) or (key not in _KNOWN and key not in stored):
            raise KeyError(key)
        if key in stored:
            return stored[key]
        return next((value for name, value in os.environ.items() if _display_key(name) == key), None)

    def save(self, version: str, changes: dict[str, str | None]) -> None:
        with _LOCK:
            original = self._text()
            if version != self._version(original):
                raise SettingsConflict
            existing = list(parse_stream(StringIO(original)))
            if any(binding.error for binding in existing):
                raise ValueError(".env 已有无法解析的配置行，请先修复")
            keys = {_display_key(binding.key) for binding in existing if binding.key is not None}
            if any(not _KEY.fullmatch(key) or (key not in _KNOWN and key not in keys) for key in changes):
                raise ValueError("包含不支持的配置项")
            if changes.get("ASR_BACKEND", "") not in (None, "", "auto", "dashscope", "ollama", "whisper"):
                raise ValueError("不支持的转写方式")

            def assignment(key: str, value: str) -> str:
                escaped = value.replace("\\", "\\\\").replace("'", "\\'")
                return f"{key}='{escaped}'"

            lines = []
            seen = set()
            for binding in reversed(existing):
                key = _display_key(binding.key) if binding.key is not None else None
                line = binding.original.string
                if key not in changes:
                    lines.append(line)
                    continue
                prefix = re.match(r"\s*", line).group()
                suffix = re.search(r"(?m)^[ \t]*(?:export[ \t]+)?[^=\r\n]+=[ \t]*(?:'(?:(?:\\.)|[^'])*'|\"(?:(?:\\.)|[^\"])*\"|[^#\r\n]*?)([ \t]+#[^\r\n]*)?(?:\r?\n)?\Z", line[len(prefix):])
                comment = (suffix.group(1) or "") if suffix else ""
                ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
                value = changes[key]
                if key not in seen and value is not None:
                    lines.append(prefix + assignment(key, value) + comment + ending)
                elif comment:
                    lines.append(prefix + comment.lstrip() + ending)
                else:
                    lines.append(prefix)
                seen.add(key)
            updated = "".join(reversed(lines))
            for key, value in changes.items():
                if key not in keys and value is not None:
                    if updated and not updated.endswith("\n"):
                        updated += "\n"
                    updated += assignment(key, value) + "\n"

            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=self.path.parent, delete=False) as file:
                candidate = Path(file.name)
                file.write(updated)
            try:
                try:
                    settings = Settings(_env_file=candidate)
                    if settings.asr_concurrency < 1:
                        raise ValueError("ASR_CONCURRENCY must be positive")
                except ValueError:
                    raise ValueError("配置值不符合后端要求") from None
                if self._text() != original:
                    raise SettingsConflict
                os.replace(candidate, self.path)
            finally:
                candidate.unlink(missing_ok=True)

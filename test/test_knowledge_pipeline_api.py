import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.routers import knowledge_pipeline
from app.services.knowledge_pipeline.orchestrator import FileProcessResult, KnowledgePipelineOrchestrator


class KnowledgePipelineApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pipeline = KnowledgePipelineOrchestrator(vault_root=self.root)
        patch.object(
            knowledge_pipeline, "KnowledgePipelineOrchestrator", return_value=self.pipeline
        ).start()
        patch.object(knowledge_pipeline.ContentStorageManager, "get_inbox_dir", return_value=self.root / "inbox").start()
        self.addCleanup(patch.stopall)
        app = FastAPI()
        app.include_router(knowledge_pipeline.router)
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )

    async def wait_for_finish(self):
        for _ in range(100):
            payload = (await self.client.get("/api/knowledge-pipeline/run")).json()
            if payload["status"] != "running":
                return payload
            await asyncio.sleep(0.01)
        self.fail("流水线没有完成")

    async def test_empty_inbox_finishes_with_zero_files(self):
        response = await self.client.post("/api/knowledge-pipeline/run")
        self.assertEqual(response.status_code, 202)
        result = await self.wait_for_finish()
        self.assertEqual((result["status"], result["total"]), ("finished", 0))

    async def test_reports_partial_failure_and_rejects_duplicate_run(self):
        inbox = self.root / "inbox" / "bilibili" / "2026-12-17"
        inbox.mkdir(parents=True)
        for name in ("a.md", "b.md"):
            (inbox / name).touch()
        release = asyncio.Event()

        async def process(path):
            if path.name == "a.md":
                return FileProcessResult(path, True, category="主题")
            await release.wait()
            return FileProcessResult(path, False, error="body_fetch_failed")

        with patch.object(self.pipeline, "process_single_file", side_effect=process):
            self.assertEqual((await self.client.post("/api/knowledge-pipeline/run")).status_code, 202)
            try:
                self.assertEqual((await self.client.post("/api/knowledge-pipeline/run")).status_code, 409)
                for _ in range(100):
                    progress = (await self.client.get("/api/knowledge-pipeline/run")).json()
                    if progress["completed"] == 1:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual((progress["status"], progress["total"], progress["completed"]), ("running", 2, 1))
            finally:
                release.set()
                result = await self.wait_for_finish()
        self.assertEqual((result["completed"], result["failed"]), (1, 1))
        self.assertEqual(result["failures"], [{"path": "bilibili/2026-12-17/b.md", "error": "body_fetch_failed"}])

    async def test_rejects_non_local_browser_origin(self):
        response = await self.client.post(
            "/api/knowledge-pipeline/run", headers={"Origin": "https://example.com"}
        )
        self.assertEqual(response.status_code, 403)

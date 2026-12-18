import asyncio
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.database import _migrate_content_processing_records
from app.main import apply_workspace_settings
from app.models import ContentProcessingRecord
from app.routers import collection
from app.services.collection_jobs import job_events, run_collection_export, select_items


class CollectionMigrationTests(unittest.TestCase):
    def test_existing_database_can_add_both_collection_columns_in_one_startup(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with engine.begin() as conn:
            ContentProcessingRecord.__table__.create(conn)
            conn.exec_driver_sql("ALTER TABLE content_processing_records DROP COLUMN md_sha256")
            conn.exec_driver_sql("ALTER TABLE content_processing_records DROP COLUMN collection_retry_scope")
        with engine.begin() as conn:
            _migrate_content_processing_records(conn)
        with engine.connect() as conn:
            columns = {column["name"] for column in inspect(conn).get_columns("content_processing_records")}
        self.assertTrue({"md_sha256", "collection_retry_scope"} <= columns)


class CollectionJobTests(unittest.IsolatedAsyncioTestCase):
    def test_selected_items_are_deduplicated_and_keep_selection_order(self):
        source = [{"id": "a"}, {"id": "b"}, {"id": "b"}, {"id": "c"}]
        self.assertEqual(select_items(source, ["c", "b"], lambda row: row["id"]), [
            {"id": "c"}, {"id": "b"},
        ])
        self.assertEqual(select_items(source, [], lambda row: row["id"]), [])

    async def test_stream_yields_running_logs_then_terminal_snapshot(self):
        task = {"status": "running", "logs": ["starting"], "item_states": {"a": "running"}}
        stream = job_events(task, interval=0)
        first = json.loads((await anext(stream)).removeprefix("data: "))
        self.assertEqual(first["logs"], ["starting"])
        self.assertEqual(first["item_states"], {"a": "running"})

        task["status"] = "completed"
        task["logs"].append("saved")
        task["item_states"]["a"] = "completed"
        last = json.loads((await anext(stream)).removeprefix("data: "))
        self.assertEqual((last["status"], last["logs"], last["item_states"]), (
            "completed", ["starting", "saved"], {"a": "completed"},
        ))
        with self.assertRaises(StopAsyncIteration):
            await anext(stream)

    async def test_terminal_stream_reports_missing_items_without_false_success(self):
        task = {"status": "completed", "message": "导出完成", "item_states": {"missing": "pending", "bad": "failed"}}
        stream = job_events(task, interval=0)
        event = json.loads((await anext(stream)).removeprefix("data: "))
        self.assertEqual(event["status"], "failed")
        self.assertEqual(event["item_states"], {"missing": "failed", "bad": "failed"})
        self.assertIn("1 条未处理", event["message"])


class CollectionRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(collection.router)
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(ContentProcessingRecord.__table__.create)
        self.sessions = async_sessionmaker(engine)

        async def db_override():
            async with self.sessions() as db:
                yield db

        app.dependency_overrides[collection.get_db] = db_override
        self.enterContext(patch.object(collection, "get_db_context", self.sessions))
        self.app = app
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost",
        ))

    async def add_failed(self, item_id, path=None, scope=None):
        async with self.sessions.begin() as db:
            record = ContentProcessingRecord(
                platform="bilibili", content_id=item_id, title=item_id, stage="failed",
                md_path=str(path) if path else None,
            )
            record.collection_retry_scope = scope
            record.md_sha256 = hashlib.sha256(path.read_bytes()).hexdigest() if path else None
            db.add(record)

    async def test_candidate_refresh_streams_progress_and_returns_status_checked_results(self):
        await self.add_failed("a")
        self.app.middleware("http")(apply_workspace_settings)
        snapshot = Settings(douyin_cookie="candidate-snapshot-fixture"), {}
        self.enterContext(patch("app.main.WorkspaceSettings.snapshot", return_value=snapshot))
        started = asyncio.Event()
        release = asyncio.Event()

        async def discover(*args):
            await release.wait()
            self.assertEqual(collection.settings.douyin_cookie, "candidate-snapshot-fixture")
            return [("a", "Test"), ("a", "Duplicate")]

        async def observe(scope, receive, send):
            async def observe_body(message):
                if message["type"] == "http.response.body" and message.get("body"):
                    started.set()
                await send(message)
            await self.app(scope, receive, observe_body)

        async with AsyncClient(transport=ASGITransport(app=observe), base_url="http://localhost") as client:
            with patch.object(collection, "_discover", side_effect=discover):
                async with asyncio.TaskGroup() as tasks:
                    request = tasks.create_task(client.post(
                        "/api/collection/bilibili/candidates", json={}, headers={"Accept": "application/x-ndjson"},
                    ))
                    await asyncio.wait_for(started.wait(), timeout=2)
                    self.assertFalse(request.done())
                    release.set()
                response = request.result()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        start, checking, result = map(json.loads, response.text.splitlines())
        self.assertEqual((start["type"], checking["type"], result["type"]), ("log", "log", "result"))
        self.assertIn("核对", checking["message"])
        self.assertEqual(result["items"], [{"id": "a", "title": "Test", "status": "failed"}])
        self.assertIn("失败 1 条", result["message"])

    async def test_candidate_stream_sends_safe_error_without_replacing_the_list(self):
        with patch.object(collection, "_discover", side_effect=RuntimeError("private-cookie-fixture")):
            response = await self.client.post(
                "/api/collection/douyin/candidates", json={}, headers={"Accept": "application/x-ndjson"},
            )
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual([event["type"] for event in events], ["log", "error"])
        self.assertNotIn("private-cookie-fixture", response.text)

    async def test_delete_removes_only_the_associated_inbox_markdown(self):
        with TemporaryDirectory() as directory:
            inbox = Path(directory)
            path = inbox / "selected.md"
            neighbor = inbox / "keep.md"
            for file in (path, neighbor):
                file.write_text("# Fixture", encoding="utf-8")
            await self.add_failed("a", path)
            with patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox):
                response = await self.client.request(
                    "DELETE", "/api/collection/bilibili/records", json={"content_id": "a"},
                )
            self.assertEqual(response.status_code, 204, response.text)
            self.assertFalse(path.exists())
            self.assertTrue(neighbor.is_file())
            async with self.sessions() as db:
                self.assertIsNone(await db.get(ContentProcessingRecord, 1))

    async def test_delete_does_not_follow_symlink_outside_inbox(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = root / "inbox"
            inbox.mkdir()
            outside = root / "protected.md"
            outside.write_text("# Fixture", encoding="utf-8")
            path = inbox / "selected.md"
            path.symlink_to(outside)
            await self.add_failed("a", path)
            with patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox):
                response = await self.client.request(
                    "DELETE", "/api/collection/bilibili/records", json={"content_id": "a"},
                )
            self.assertEqual(response.status_code, 409, response.text)
            self.assertTrue(outside.is_file())
            async with self.sessions() as db:
                self.assertIsNotNone(await db.get(ContentProcessingRecord, 1))

    async def test_unlink_failure_preserves_record(self):
        with TemporaryDirectory() as directory:
            inbox = Path(directory)
            path = inbox / "selected.md"
            path.write_text("# Fixture", encoding="utf-8")
            await self.add_failed("a", path)
            with (
                patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox),
                patch.object(Path, "unlink", side_effect=PermissionError),
            ):
                response = await self.client.request(
                    "DELETE", "/api/collection/bilibili/records", json={"content_id": "a"},
                )
            self.assertEqual(response.status_code, 500, response.text)
            self.assertTrue(path.is_file())
            async with self.sessions() as db:
                self.assertIsNotNone(await db.get(ContentProcessingRecord, 1))

    async def test_delete_keeps_replacement_markdown_and_its_record(self):
        with TemporaryDirectory() as directory:
            inbox = Path(directory)
            path = inbox / "selected.md"
            path.write_text("# Original", encoding="utf-8")
            await self.add_failed("a", path)
            path.write_text("# Another note", encoding="utf-8")
            with patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox):
                response = await self.client.request(
                    "DELETE", "/api/collection/bilibili/records", json={"content_id": "a"},
                )
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(path.read_text(encoding="utf-8"), "# Another note")
            async with self.sessions() as db:
                self.assertIsNotNone(await db.get(ContentProcessingRecord, 1))

    async def test_open_record_uses_markdown_parent_not_browser_path(self):
        with TemporaryDirectory() as directory:
            inbox = Path(directory)
            folder = inbox / "bilibili"
            folder.mkdir()
            path = folder / "test.md"
            path.write_text("# Fixture", encoding="utf-8")
            await self.add_failed("a", path)
            with (
                patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox),
                patch.object(collection, "_open_folder") as opener,
            ):
                response = await self.client.post("/api/collection/bilibili/records/open", json={"content_id": "a"})
            self.assertEqual(response.status_code, 204, response.text)
            opener.assert_called_once_with(folder.absolute())

    async def test_retry_uses_the_markdown_exporter_for_exactly_one_id(self):
        await self.add_failed("a", scope={"source_ids": [7]})
        with (
            patch.dict(collection.export.export_tasks, {"fixture": {"status": "completed"}}),
            patch.object(collection.export, "start_export", return_value={"job_id": "fixture"}) as start,
        ):
            response = await self.client.post("/api/collection/bilibili/records/retry", json={
                "content_id": "a", "session_id": "current",
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"job_id": "fixture"})
        self.assertEqual(start.call_args.args[0].item_ids, ["a"])
        self.assertEqual(start.call_args.args[0].folder_ids, [7])
        self.assertEqual(start.call_args.kwargs["session_id"], "current")

    async def test_legacy_record_without_scope_gets_actionable_retry_error(self):
        await self.add_failed("a")
        response = await self.client.post("/api/collection/bilibili/records/retry", json={"content_id": "a"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("原来源页", response.json()["detail"])

    async def test_selected_item_missing_upstream_is_persisted_for_retry(self):
        task = {"status": "pending", "item_states": {"missing": "pending"}, "retry_scope": {"source_ids": [7]}}

        async def worker():
            task["status"] = "completed"

        with patch("app.services.collection_jobs.get_db_context", self.sessions):
            await run_collection_export(task, "bilibili", worker)
        async with self.sessions() as db:
            record = await db.get(ContentProcessingRecord, 1)
            self.assertEqual((record.content_id, record.stage, record.collection_retry_scope), (
                "missing", "failed", {"source_ids": [7]},
            ))
        stream = job_events(task, interval=0)
        event = json.loads((await anext(stream)).removeprefix("data: "))
        self.assertEqual(event["status"], "failed")

    async def test_candidates_distinguish_existing_markdown_from_old_index_and_failure(self):
        with TemporaryDirectory() as directory:
            inbox = Path(directory)
            dated = inbox / "youtube" / "2026-01-01"
            dated.mkdir(parents=True)
            (dated / "Some_title_video_id.md").write_text("# Test", encoding="utf-8")
            async with self.sessions.begin() as db:
                db.add_all([
                    ContentProcessingRecord(platform="youtube", content_id="old", title="Old", stage="completed"),
                    ContentProcessingRecord(platform="youtube", content_id="bad", title="Bad", stage="failed"),
                ])
            with (
                patch.object(collection, "_discover", return_value=[
                    ("old", "Old"), ("video_id", "Video"), ("bad", "Bad"), ("old", "Duplicate"),
                ]),
                patch.object(collection.ContentStorageManager, "get_inbox_dir", return_value=inbox),
            ):
                response = await self.client.post("/api/collection/youtube/candidates", json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [
            {"id": "old", "title": "Old", "status": "pending"},
            {"id": "video_id", "title": "Video", "status": "completed"},
            {"id": "bad", "title": "Bad", "status": "failed"},
        ])

    async def test_job_events_route_returns_sse_and_rejects_unknown_job(self):
        with patch.dict(collection.export.export_tasks, {
            "fixture": {"status": "completed", "logs": ["saved"], "item_states": {"a": "completed"}},
        }):
            response = await self.client.get("/api/collection/bilibili/jobs/fixture/events")
            missing = await self.client.get("/api/collection/douyin/jobs/fixture/events")
            known_head = await self.client.head("/api/collection/bilibili/jobs/fixture/events")
            missing_head = await self.client.head("/api/collection/douyin/jobs/fixture/events")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(json.loads(response.text.removeprefix("data: "))["logs"], ["saved"])
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(known_head.status_code, 204)
        self.assertEqual(missing_head.status_code, 404)

import asyncio
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from app import config
from app.main import app
from app.routers import douyin_export, export, knowledge_pipeline, workspace_settings
from app.services.asr_factory import resolve_asr_backend
from app.services.workspace_settings import SettingsConflict, WorkspaceSettings


class WorkspaceSettingsTests(unittest.TestCase):
    def test_each_setting_has_chinese_help_without_exposing_values(self):
        self.store.path.write_text("LLM_KNOWLEDGE_DISTILL_MAX_TOKENS=512\nEXAMPLE_CUSTOM=private\n", encoding="utf-8")
        items = {item["key"]: item["description"] for item in self.store.read()["items"]}
        for key, description in items.items():
            with self.subTest(key=key):
                self.assertRegex(description, r"[\u4e00-\u9fff]")
                if key != "EXAMPLE_CUSTOM":
                    self.assertNotIn("用途未知", description)
        self.assertIn("用途未知", items["EXAMPLE_CUSTOM"])
        self.assertIn("输出", items["LLM_KNOWLEDGE_DISTILL_MAX_TOKENS"])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / ".env"
        self.path.write_text("# defaults\nASR_BACKEND=whisper  # mode\nDOUYIN_COOKIE='session=example'\nEXTRA='keep'\n")
        self.store = WorkspaceSettings(self.path)

    def test_existing_cookie_is_only_available_through_individual_read(self):
        settings = {item["key"]: item for item in self.store.read()["items"]}
        self.assertIsNone(settings["DOUYIN_COOKIE"]["value"])
        self.assertTrue(settings["DOUYIN_COOKIE"]["configured"])
        self.assertEqual(self.store.reveal("DOUYIN_COOKIE"), "session=example")

    def test_save_updates_new_task_without_changing_existing_snapshot(self):
        version = self.store.read()["version"]
        with config.use_settings(self.store.snapshot()):
            self.store.save(version, {"ASR_BACKEND": "ollama"})
            self.assertEqual(config.settings.asr_backend, "whisper")
            with config.use_settings(self.store.snapshot()):
                self.assertEqual(config.settings.asr_backend, "ollama")
        self.assertIn("ASR_BACKEND='ollama'  # mode", self.path.read_text())
        self.assertIn("EXTRA='keep'", self.path.read_text())

    def test_stale_edit_does_not_overwrite_external_change(self):
        version = self.store.read()["version"]
        self.path.write_text("ASR_BACKEND=dashscope\n")
        with self.assertRaises(SettingsConflict):
            self.store.save(version, {"ASR_BACKEND": "ollama"})
        self.assertEqual(self.path.read_text(), "ASR_BACKEND=dashscope\n")

    def test_invalid_backend_is_not_written(self):
        before = self.path.read_text()
        with self.assertRaises(ValueError):
            self.store.save(self.store.read()["version"], {"ASR_BACKEND": "invalid"})
        self.assertEqual(self.path.read_text(), before)

    def test_zero_workers_is_not_written(self):
        before = self.path.read_text()
        with self.assertRaises(ValueError):
            self.store.save(self.store.read()["version"], {"ASR_CONCURRENCY": "0"})
        self.assertEqual(self.path.read_text(), before)

    def test_lowercase_asr_key_displays_effective_setting_and_can_be_removed(self):
        self.path.write_text("asr_backend=ollama\n")
        listing = self.store.read()
        item = next(item for item in listing["items"] if item["key"] == "ASR_BACKEND")
        self.assertEqual((item["value"], item["stored"]), ("ollama", True))
        self.store.save(listing["version"], {"ASR_BACKEND": None})
        self.assertEqual(self.store.snapshot()[0].asr_backend, "whisper")

    def test_explicit_reveal_shows_stored_value_when_process_environment_overrides_it(self):
        with patch.dict(os.environ, {"DOUYIN_COOKIE": "session=override"}):
            self.assertEqual(self.store.snapshot()[0].douyin_cookie, "session=override")
            self.assertEqual(self.store.reveal("DOUYIN_COOKIE"), "session=example")


class WorkspaceSettingsApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / ".env"
        path.write_text("ASR_BACKEND=whisper\nDOUYIN_COOKIE='session=fixture'\n")
        store = WorkspaceSettings(path)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("app.main.WorkspaceSettings", return_value=store))
        self.enterContext(patch.object(workspace_settings, "WorkspaceSettings", return_value=store))
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )

    async def test_local_read_reveal_and_invalid_payload_does_not_echo_secret(self):
        endpoint = "/api/settings/env"
        listing = await self.client.get(endpoint)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.headers["Cache-Control"], "no-store")
        self.assertNotIn("session=fixture", listing.text)
        revealed = await self.client.post(f"{endpoint}/reveal", json={"key": "DOUYIN_COOKIE"})
        self.assertEqual(revealed.json(), {"value": "session=fixture"})
        self.assertEqual(revealed.headers["Cache-Control"], "no-store")
        blocked = await self.client.post(
            f"{endpoint}/reveal", json={"key": "DOUYIN_COOKIE"}, headers={"Origin": "https://example.test"}
        )
        self.assertEqual(blocked.status_code, 403)
        invalid = await self.client.put(
            endpoint,
            json={"version": listing.json()["version"], "changes": {"DOUYIN_COOKIE": ["session=fixture"]}},
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("session=fixture", invalid.text)

    async def test_saved_settings_reach_new_export_but_not_running_pipeline(self):
        release = asyncio.Event()
        received = []

        async def run_pipeline(state):
            try:
                await release.wait()
                received.append(("pipeline", config.settings.asr_backend))
            finally:
                state.status = "finished"

        async def run_export(job_id, request, cookies):
            received.append(("export", resolve_asr_backend(request.asr_backend)))

        with (
            patch.object(knowledge_pipeline, "_run_inbox", side_effect=run_pipeline),
            patch.object(knowledge_pipeline, "_task", None),
            patch.object(knowledge_pipeline, "_state", knowledge_pipeline.RunState()),
            patch.object(export, "get_session", return_value={"cookies": {}}),
            patch.object(export, "_run_export", side_effect=run_export),
            patch.object(export, "export_tasks", {}),
        ):
            start = await self.client.post("/api/knowledge-pipeline/run")
            self.assertEqual(start.status_code, 202)
            try:
                listing = await self.client.get("/api/settings/env")
                saved = await self.client.put("/api/settings/env", json={
                    "version": listing.json()["version"], "changes": {"ASR_BACKEND": "dashscope"},
                })
                self.assertEqual(saved.status_code, 200)
                started = await self.client.post("/export/start?session_id=test", json={"folder_ids": [1]})
                self.assertEqual(started.status_code, 200)
            finally:
                release.set()
                await asyncio.wait_for(knowledge_pipeline._task, timeout=1)
        self.assertEqual(received, [("export", "dashscope"), ("pipeline", "whisper")])

    async def test_douyin_reads_saved_cookie_when_no_override_is_supplied(self):
        endpoint = "/api/settings/env"
        listing = await self.client.get(endpoint)
        saved = await self.client.put(endpoint, json={
            "version": listing.json()["version"], "changes": {"DOUYIN_COOKIE": "session=updated"},
        })
        self.assertEqual(saved.status_code, 200)
        received = []

        async def run_export(job_id, request):
            received.append(request.cookie)

        with (
            patch("app.services.douyin.DouyinService.check_evil0ctal_available", return_value=True),
            patch("app.services.douyin.DouyinService.close"),
            patch.object(douyin_export, "_run_douyin_export", side_effect=run_export),
            patch.object(douyin_export, "douyin_export_tasks", {}),
        ):
            start = await self.client.post("/douyin-export/start", json={"cookie": ""})
            self.assertEqual(start.status_code, 200)
        self.assertEqual(received, ["session=updated"])

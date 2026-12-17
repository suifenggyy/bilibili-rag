import unittest
from unittest.mock import AsyncMock, patch

from app.routers import xiaoyuzhou_knowledge, youtube_knowledge


class PlatformMarkdownExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_clients_distinguish_empty_source_from_error_for_exports(self):
        youtube = youtube_knowledge.YouTubeService()
        podcast = xiaoyuzhou_knowledge.XiaoyuzhouService()
        with patch.object(youtube, "_extract_playlist_sync", return_value={"entries": []}):
            self.assertEqual(await youtube.extract_playlist_videos("playlist", raise_on_error=True), [])
        with patch.object(youtube, "_extract_playlist_sync", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                await youtube.extract_playlist_videos("playlist", raise_on_error=True)
            self.assertEqual(await youtube.extract_playlist_videos("playlist"), [])
        with patch.object(podcast, "_fetch_rss", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                await podcast.get_episodes_from_rss("feed", raise_on_error=True)
            self.assertEqual(await podcast.get_episodes_from_rss("feed"), [])

    async def test_youtube_markdown_export_does_not_initialize_vector_store(self):
        task_id = "youtube-export"
        task = {"logs": []}
        with (
            patch.dict(youtube_knowledge._build_tasks, {task_id: task}),
            patch.object(youtube_knowledge, "YouTubeService") as service,
            patch.object(youtube_knowledge, "create_asr_service"),
            patch.object(youtube_knowledge, "YouTubeContentFetcher"),
            patch.object(youtube_knowledge, "get_rag_service") as vectors,
            patch("scripts.export_youtube_to_md.export_videos", new_callable=AsyncMock) as export,
            patch("app.services.content_storage.ContentStorageManager"),
        ):
            service.return_value.extract_video_info = AsyncMock(return_value={"video_id": "video"})
            export.return_value = (1, 0)
            await youtube_knowledge._run_build(task_id, [{"source_type": "video", "source_url": "url"}], "auto", None, 0, markdown=True)
            vectors.assert_not_called()
            self.assertEqual(export.await_args.args[1], [{"video_id": "video"}])
            self.assertEqual((task["status"], task["processed_videos"]), ("completed", 1))

    async def test_podcast_export_reports_failure_without_indexing(self):
        task_id = "podcast-export"
        task = {"logs": []}
        with (
            patch.dict(xiaoyuzhou_knowledge._build_tasks, {task_id: task}),
            patch.object(xiaoyuzhou_knowledge, "XiaoyuzhouService") as service,
            patch.object(xiaoyuzhou_knowledge, "create_asr_service"),
            patch.object(xiaoyuzhou_knowledge, "XiaoyuzhouContentFetcher"),
            patch.object(xiaoyuzhou_knowledge, "get_rag_service") as vectors,
            patch("scripts.export_xiaoyuzhou_to_md.export_episodes", new_callable=AsyncMock) as export,
            patch("app.services.content_storage.ContentStorageManager"),
        ):
            service.return_value.get_episodes_from_rss = AsyncMock(return_value=[{"episode_id": "episode"}])
            export.return_value = (0, 1)
            await xiaoyuzhou_knowledge._run_build(task_id, [{"rss_url": "url", "title": "Podcast"}], "auto", 1, markdown=True)
            vectors.assert_not_called()
            self.assertEqual(export.await_args.args[1], [({"episode_id": "episode"}, "Podcast")])
            self.assertEqual((task["status"], task["processed_episodes"]), ("failed", 1))

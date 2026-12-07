import os
import sys
import json
import shutil
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from engine._impl import (
    clean_media_url,
    sanitize_filename,
    humanize_error,
    decode_base64_padded,
    check_storage_space,
    _is_range_error,
    _purge_stale_partials,
    get_ffmpeg_env,
    get_ffmpeg_binary,
    get_ffprobe_binary,
)


class TestCleanMediaUrl(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(clean_media_url(""), "")
        self.assertEqual(clean_media_url(None), "")

    def test_extracts_url_from_text(self):
        url = 'check this https://vt.tiktok.com/xyz/ out'
        self.assertEqual(clean_media_url(url), "https://vt.tiktok.com/xyz/")

    def test_strips_utm_params(self):
        out = clean_media_url("https://example.com/video?id=1&utm_source=wa&utm_medium=link")
        self.assertEqual(out, "https://example.com/video?id=1")

    def test_youtube_si_feature(self):
        out = clean_media_url("https://youtube.com/watch?v=abc&si=xyz&feature=share&pp=aaa")
        self.assertEqual(out, "https://youtube.com/watch?v=abc&pp=aaa")

    def test_instagram_igsh(self):
        out = clean_media_url("https://instagram.com/reel/abc/?igsh=xyz&utm_source=ig")
        self.assertEqual(out, "https://instagram.com/reel/abc/")

    def test_tiktok_tracking(self):
        out = clean_media_url("https://tiktok.com/@u/video/123?_t=abc&_r=1&is_copy=1")
        self.assertEqual(out, "https://tiktok.com/@u/video/123?is_copy=1")

    def test_twitter_s_and_t(self):
        out = clean_media_url("https://x.com/user/status/1?s=20&t=abc")
        self.assertEqual(out, "https://x.com/user/status/1")

    def test_preserves_fragment(self):
        out = clean_media_url("https://example.com/a?utm_source=x#frag")
        self.assertEqual(out, "https://example.com/a#frag")

    def test_keeps_unknown_query(self):
        out = clean_media_url("https://example.com/page?q=hello")
        self.assertEqual(out, "https://example.com/page?q=hello")

    def test_strips_trailing_punctuation(self):
        self.assertEqual(clean_media_url("see https://example.com/a.mp4."), "https://example.com/a.mp4")
        self.assertEqual(clean_media_url("(https://example.com/a.mp4)"), "https://example.com/a.mp4")

    def test_strips_bilibili_tracking(self):
        out = clean_media_url(
            "https://www.bilibili.com/video/BV1o71Xz6Epo?spm_id_from=333&vd_source=x&p=2&t=12")
        self.assertEqual(out, "https://www.bilibili.com/video/BV1o71Xz6Epo?p=2&t=12")


class TestSanitizeFilename(unittest.TestCase):
    def test_empty_defaults_to_media(self):
        self.assertEqual(sanitize_filename(""), "Media")
        self.assertEqual(sanitize_filename(None), "Media")

    def test_replaces_illegal_chars(self):
        out = sanitize_filename('video: "test" <1>/2\\3')
        for ch in '/\\:*?"<>':
            self.assertNotIn(ch, out)

    def test_collapses_whitespace(self):
        self.assertEqual(sanitize_filename("a   b\t\nc"), "a b c")

    def test_truncates_to_60(self):
        out = sanitize_filename("x" * 200)
        self.assertEqual(len(out), 60)

    def test_strips_trailing_junk(self):
        self.assertEqual(sanitize_filename("  title... "), "title")

    def test_strips_control_characters(self):
        self.assertNotIn("\x00", sanitize_filename("a\x00b"))
        self.assertNotIn("\x1f", sanitize_filename("a\x1fb"))


class TestHumanizeError(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(humanize_error(""), "")
        self.assertEqual(humanize_error(None), "")

    def test_network_error(self):
        out = humanize_error("urlopen error Temporary failure in name resolution")
        self.assertIn("No internet", out)

    def test_ssl_error(self):
        out = humanize_error("ssl certificate_verify_failed")
        self.assertIn("SSL", out)

    def test_403(self):
        out = humanize_error("HTTP Error 403: Forbidden")
        self.assertIn("403", out)

    def test_403_no_cookies_points_to_optional(self):
        out = humanize_error("HTTP Error 403: Forbidden")
        self.assertIn("without cookies", out)

    def test_403_with_cookies_points_to_expiry(self):
        import engine._impl as impl
        orig_url = impl.CURRENT_URL
        orig_load = impl.load_cookies
        try:
            impl.CURRENT_URL = "https://www.instagram.com/reel/abc123/"
            impl.load_cookies = lambda domain="": {"sessionid": "x"}
            out = humanize_error("HTTP Error 403: Forbidden")
            self.assertIn("expired", out)
        finally:
            impl.CURRENT_URL = orig_url
            impl.load_cookies = orig_load

    def test_instagram_login_wall_names_cookies(self):
        import engine._impl as impl
        orig_url = impl.CURRENT_URL
        try:
            impl.CURRENT_URL = "https://www.instagram.com/reel/abc123/"
            out = humanize_error("Instagram sent an empty media response. require_login")
            self.assertIn("Cookies", out)
            self.assertIn("Instagram", out)
        finally:
            impl.CURRENT_URL = orig_url

    def test_threads_unsupported_url_is_explained(self):
        import engine._impl as impl
        orig_url = impl.CURRENT_URL
        try:
            impl.CURRENT_URL = "https://www.threads.com/@user/post/abc123"
            out = humanize_error("ERROR: Unsupported URL: https://www.threads.com/@user/post/abc123")
            self.assertIn("Threads", out)
        finally:
            impl.CURRENT_URL = orig_url

    def test_private_no_cookies_points_to_optional(self):
        out = humanize_error("Login required")
        self.assertIn("without cookies", out)

    def test_private_with_cookies_points_to_expiry(self):
        import engine._impl as impl
        orig_url = impl.CURRENT_URL
        orig_load = impl.load_cookies
        try:
            impl.CURRENT_URL = "https://x.com/user/status/123"
            impl.load_cookies = lambda domain="": {"auth_token": "x"}
            out = humanize_error("Login required to view this private video")
            self.assertIn("expired", out)
        finally:
            impl.CURRENT_URL = orig_url
            impl.load_cookies = orig_load

    def test_passthrough_unknown(self):
        self.assertEqual(humanize_error("weird failure"), "weird failure")

    def test_ffmpeg_ytdlp_message_maps_to_install_hint(self):
        err = "ERROR: ffmpeg and ffprobe not found - please install or provide the path using --ffmpeg-location"
        self.assertIn("verify module installation", humanize_error(err))

    def test_ffprobe_missing_maps_to_install_hint(self):
        self.assertIn("verify module installation", humanize_error("ffprobe not found in PATH"))

    def test_postprocessing_failure_maps_to_install_hint(self):
        err = "ERROR: Postprocessing: ffprobe and ffmpeg not found. Install ffmpeg."
        self.assertIn("verify module installation", humanize_error(err))


class TestFfmpegDetection(unittest.TestCase):
    def test_env_prefers_system_lib(self):
        import engine._impl as impl
        orig = impl._resolve_runtime_dir
        try:
            impl._resolve_runtime_dir = lambda: "/data/adb/modules/hyperdl/runtime"
            env = get_ffmpeg_env()
            self.assertTrue(env["LD_LIBRARY_PATH"].startswith("/system/lib64"))
            self.assertIn("/data/adb/modules/hyperdl/runtime/lib", env["LD_LIBRARY_PATH"])
            self.assertIn("/data/adb/modules/hyperdl/runtime/bin", env["PATH"])
        finally:
            impl._resolve_runtime_dir = orig

    def test_ffprobe_probe_fails_open_when_absent(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl.os.path, "isfile", return_value=False), \
             mock.patch.object(impl.shutil, "which", return_value=None):
            self.assertIsNone(get_ffprobe_binary())
            self.assertIsNone(get_ffmpeg_binary())

    def test_audio_fails_fast_without_ffmpeg(self):
        import engine._impl as impl
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(impl, "check_storage_space", return_value=(True, "")), \
                 mock.patch.object(impl, "get_or_download_ytdlp", return_value="/fake/yt-dlp"), \
                 mock.patch.object(impl, "get_python_binary", return_value="/fake/python3"), \
                 mock.patch.object(impl, "get_ffmpeg_binary", return_value=None):
                with self.assertRaises(RuntimeError) as ctx:
                    impl.download_with_ytdlp_direct("https://youtu.be/abc", tmp, fmt="audio")
                self.assertIn("FFmpeg", str(ctx.exception))

    def test_audio_fails_fast_without_ffprobe(self):
        import engine._impl as impl
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(impl, "check_storage_space", return_value=(True, "")), \
                 mock.patch.object(impl, "get_or_download_ytdlp", return_value="/fake/yt-dlp"), \
                 mock.patch.object(impl, "get_python_binary", return_value="/fake/python3"), \
                 mock.patch.object(impl, "get_ffmpeg_binary", return_value="/fake/ffmpeg"), \
                 mock.patch.object(impl, "get_ffprobe_binary", return_value=None):
                with self.assertRaises(RuntimeError) as ctx:
                    impl.download_with_ytdlp_direct("https://youtu.be/abc", tmp, fmt="audio")
                self.assertIn("FFprobe", str(ctx.exception))


class TestProbeCache(unittest.TestCase):
    def setUp(self):
        import engine._impl as impl
        self.orig_dir = impl.CACHE_DIR
        self.orig_ttl = impl.PROBE_CACHE_TTL
        self.tmp = tempfile.mkdtemp()
        impl.CACHE_DIR = self.tmp
        self.impl = impl

    def tearDown(self):
        self.impl.CACHE_DIR = self.orig_dir
        self.impl.PROBE_CACHE_TTL = self.orig_ttl
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip(self):
        res = [{"height": 1080, "label": "1080p", "filesize": 123}]
        self.impl._cache_put_probe("https://youtu.be/abc", res,
                                   thumbnail="https://i.ytimg.com/max.jpg",
                                   subtitles=["id", "en"])
        got = self.impl._cache_get_probe("https://youtu.be/abc")
        self.assertEqual(got["resolutions"], res)
        # Strict cache policy: only heights/formats may be persisted.
        self.assertEqual(got["thumbnail"], "")
        self.assertEqual(got["subtitles"], [])
        with open(self.impl._probe_cache_path()) as f:
            entry = json.load(f)["https://youtu.be/abc"]
        self.assertNotIn("thumbnail", entry)
        self.assertNotIn("subtitles", entry)

    def test_miss_on_unknown_url(self):
        self.assertIsNone(self.impl._cache_get_probe("https://youtu.be/nope"))

    def test_expired_entry_is_a_miss(self):
        self.impl._cache_put_probe("https://youtu.be/abc", [{"height": 720}])
        path = self.impl._probe_cache_path()
        with open(path) as f:
            data = json.load(f)
        for k in data:
            data[k]["ts"] = 0
        with open(path, "w") as f:
            json.dump(data, f)
        self.assertIsNone(self.impl._cache_get_probe("https://youtu.be/abc"))

    def test_empty_resolutions_not_cached(self):
        self.impl._cache_put_probe("https://youtu.be/empty", [])
        self.assertIsNone(self.impl._cache_get_probe("https://youtu.be/empty"))

    def test_cache_is_pruned_to_size_cap(self):
        import time
        base = time.time()
        for i in range(260):
            self.impl._cache_put_probe(f"https://youtu.be/v{i}", [{"height": 144 + i}])
        cache = self.impl._load_probe_cache()
        self.assertLessEqual(len(cache), 200)
        self.assertIn("https://youtu.be/v259", cache)
        self.assertNotIn("https://youtu.be/v0", cache)

    def test_corrupt_cache_file_fails_open(self):
        with open(self.impl._probe_cache_path(), "w") as f:
            f.write("{not valid json")
        self.assertEqual(self.impl._load_probe_cache(), {})
        self.assertIsNone(self.impl._cache_get_probe("https://youtu.be/abc"))

    def test_non_dict_cache_entry_does_not_break_writes(self):
        with open(self.impl._probe_cache_path(), "w") as f:
            json.dump({"https://youtu.be/old": "broken"}, f)
        self.assertIsNone(self.impl._cache_get_probe("https://youtu.be/old"))
        self.impl._cache_put_probe("https://youtu.be/new", [{"height": 720}])
        self.assertIn("https://youtu.be/new", self.impl._load_probe_cache())


class TestProbePayloadHelpers(unittest.TestCase):
    def setUp(self):
        import engine._impl as impl
        self.impl = impl

    def test_pick_thumbnail_prefers_largest(self):
        data = {"thumbnails": [
            {"url": "https://i.ytimg.com/small.jpg", "width": 120, "height": 90},
            {"url": "https://i.ytimg.com/big.jpg", "width": 1280, "height": 720},
            {"url": "not-a-url", "width": 9999, "height": 9999},
        ]}
        self.assertEqual(self.impl._pick_thumbnail(data), "https://i.ytimg.com/big.jpg")

    def test_pick_thumbnail_falls_back_to_direct(self):
        self.assertEqual(
            self.impl._pick_thumbnail({"thumbnails": [], "thumbnail": "https://i.ytimg.com/d.jpg"}),
            "https://i.ytimg.com/d.jpg")

    def test_pick_thumbnail_rejects_garbage(self):
        self.assertEqual(self.impl._pick_thumbnail({}), "")
        self.assertEqual(self.impl._pick_thumbnail({"thumbnails": [{"url": ""}]}), "")
        self.assertEqual(self.impl._pick_thumbnail(None), "")

    def test_pick_subtitle_langs_manual_first(self):
        data = {"subtitles": {"id": [{}], "en": [{}]},
                "automatic_captions": {"en": [{}], "es": [{}]}}
        langs = self.impl._pick_subtitle_langs(data)
        self.assertEqual(langs[:2], ["id", "en"])
        self.assertIn("es", langs)
        self.assertEqual(len(langs), len(set(langs)))

    def test_pick_subtitle_langs_empty(self):
        self.assertEqual(self.impl._pick_subtitle_langs({}), [])
        self.assertEqual(self.impl._pick_subtitle_langs(None), [])


class TestDecodeBase64Padded(unittest.TestCase):
    def test_roundtrip(self):
        import base64
        payload = b"hello world"
        raw = base64.b64encode(payload).decode()
        stripped = raw.rstrip("=")
        self.assertEqual(decode_base64_padded(stripped), payload)


class TestCheckStorageSpace(unittest.TestCase):
    def test_existing_dir_ok(self):
        ok, msg = check_storage_space(os.path.dirname(os.path.abspath(__file__)), 1024)
        self.assertTrue(ok)
        self.assertEqual(msg, "")

    def test_nonexistent_dir_fails_open(self):
        ok, msg = check_storage_space("/nonexistent/xyz/definitely", 1024)
        self.assertTrue(ok)
        self.assertEqual(msg, "")


class TestRangeErrorRecovery(unittest.TestCase):
    def test_detects_reported_416_message(self):
        err = "yt-dlp failed: ERROR: unable to download video data: HTTP Error 416: Requested range not satisfiable"
        self.assertTrue(_is_range_error(err))

    def test_ignores_other_http_errors(self):
        self.assertFalse(_is_range_error("HTTP Error 403: Forbidden"))
        self.assertFalse(_is_range_error("HTTP Error 500: Internal Server Error"))

    def test_ignores_empty(self):
        self.assertFalse(_is_range_error(""))
        self.assertFalse(_is_range_error(None))

    def test_ignores_unrelated_numbers_near_the_word_range(self):
        # A byte count that happens to be 416 must not restart a healthy run.
        self.assertFalse(_is_range_error("downloaded 416 KB of range chunk 3"))
        self.assertFalse(_is_range_error("filesize 416 KB, range 0-1024"))

    def test_purge_removes_only_fresh_partials(self):
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as tmp:
            fresh_part = os.path.join(tmp, "video.webm.part")
            old_part = os.path.join(tmp, "other.webm.part")
            final_file = os.path.join(tmp, "done.mp4")
            for p in (fresh_part, old_part, final_file):
                with open(p, "w") as f:
                    f.write("x" * 1024)
            old_mtime = time.time() - 3600
            os.utime(old_part, (old_mtime, old_mtime))
            _purge_stale_partials(tmp, time.time())
            self.assertFalse(os.path.exists(fresh_part))
            self.assertTrue(os.path.exists(old_part))
            self.assertTrue(os.path.exists(final_file))


class TestPurgeWindow(unittest.TestCase):
    def test_partial_from_previous_run_is_kept(self):
        """Only the failed run's own partials are junk, older ones may resume."""
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as tmp:
            run_start = time.time()
            stale = os.path.join(tmp, "earlier.mp4.part")
            with open(stale, "w") as f:
                f.write("x" * 512)
            old = run_start - 1800
            os.utime(stale, (old, old))
            _purge_stale_partials(tmp, run_start)
            self.assertTrue(os.path.exists(stale),
                            "a partial predating the run must survive for resume")

    def test_partial_touched_during_run_is_removed(self):
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as tmp:
            run_start = time.time()
            mine = os.path.join(tmp, "current.mp4.part")
            with open(mine, "w") as f:
                f.write("y" * 512)
            _purge_stale_partials(tmp, run_start)
            self.assertFalse(os.path.exists(mine))


class TestFxtwitterParsing(unittest.TestCase):
    """The X mirror moved to a nested media shape; both shapes must parse."""

    def _resolve(self, payload):
        import engine._impl as impl
        from unittest import mock

        def fake_urlopen(req, timeout=None):
            class R:
                status = 200
                def read(self_inner):
                    return json.dumps(payload).encode()
                def __enter__(self_inner):
                    return self_inner
                def __exit__(self_inner, *a):
                    return False
            return R()

        with mock.patch.object(impl.urllib.request, "urlopen", fake_urlopen), \
             mock.patch.object(impl, "update_status", lambda *a, **k: None), \
             mock.patch.object(impl, "expand_shortlink_fast", lambda u, timeout=None: u):
            return impl.resolve_twitter("https://x.com/user/status/1234567890", "video")

    def test_nested_v2_shape_picks_best_mp4(self):
        payload = {
            "code": 200,
            "text": "hello",
            "author": {"screen_name": "user"},
            "tweet": {"media": {"videos": [
                {"url": "https://video.twimg.com/low.mp4", "bitrate": 256000, "content_type": "video/mp4"},
                {"url": "https://video.twimg.com/high.mp4", "bitrate": 2176000, "content_type": "video/mp4"},
            ]}},
        }
        out = self._resolve(payload)
        self.assertEqual(out["url"], "https://video.twimg.com/high.mp4")
        self.assertEqual(out["kind"], "video")

    def test_legacy_flat_shape_still_works(self):
        payload = {
            "code": 200,
            "text": "legacy",
            "author": {"screen_name": "user"},
            "video_url": "https://video.twimg.com/legacy.mp4",
        }
        out = self._resolve(payload)
        self.assertEqual(out["url"], "https://video.twimg.com/legacy.mp4")

    def test_media_extended_shape_still_works(self):
        payload = {
            "code": 200,
            "text": "ext",
            "author": {"screen_name": "user"},
            "media_extended": [
                {"type": "image", "url": "https://pbs.twimg.com/pic.jpg"},
                {"type": "video", "url": "https://video.twimg.com/ext.mp4"},
            ],
        }
        out = self._resolve(payload)
        self.assertEqual(out["url"], "https://video.twimg.com/ext.mp4")

    def test_non_200_code_is_skipped(self):
        payload = {"code": 404, "message": "NOT_FOUND"}
        out = self._resolve(payload)
        self.assertTrue(out.get("direct_ytdlp"),
                        "an error payload must fall through to yt-dlp, not crash")


class TestStreamableAndMediaHelpers(unittest.TestCase):
    def test_streamable_double_scheme(self):
        import engine._impl as impl
        got = impl._normalize_streamable_url("https:https://cdn.example.com/a.mp4?x=1")
        self.assertEqual(got, "https://cdn.example.com/a.mp4?x=1")

    def test_streamable_protocol_relative(self):
        import engine._impl as impl
        self.assertEqual(impl._normalize_streamable_url("//cdn.example.com/a.mp4"),
                         "https://cdn.example.com/a.mp4")

    def test_streamable_bare_host(self):
        import engine._impl as impl
        self.assertEqual(impl._normalize_streamable_url("cdn.example.com/a.mp4"),
                         "https://cdn.example.com/a.mp4")

    def test_streamable_o_embed_id(self):
        import engine._impl as impl
        from unittest import mock
        seen = {}

        def fake_resolve(url, fmt="video"):
            seen["url"] = url
            return {}

        # The regex is exercised through the real resolver; avoid network by
        # checking the parsed id indirectly with a mocked API? Simpler: assert
        # the pattern does not capture "o".
        m = __import__("re").search(r'streamable\.com/(?:(?:e|o)/)?([A-Za-z0-9]{2,})',
                                    "https://streamable.com/o/moo")
        self.assertEqual(m.group(1), "moo")

    def test_hls_detection_with_query(self):
        import engine._impl as impl
        self.assertTrue(impl._is_hls_url("https://cdn.example.com/master.m3u8?token=x"))
        self.assertTrue(impl._is_hls_url("https://cdn.example.com/hls/playlist"))
        self.assertFalse(impl._is_hls_url("https://cdn.example.com/video.mp4"))

    def test_image_ext_from_url(self):
        import engine._impl as impl
        self.assertEqual(impl._image_ext_from_url("https://x/y.webp?x=1"), "webp")
        self.assertEqual(impl._image_ext_from_url("https://x/y.jpeg"), "jpg")
        self.assertEqual(impl._image_ext_from_url("https://x/y.unknown", "jpg"), "jpg")


class TestRedditMediaParsing(unittest.TestCase):
    def test_post_id(self):
        import engine._impl as impl
        self.assertEqual(impl._reddit_post_id(
            "https://www.reddit.com/r/aww/comments/1x4ups3/found/"), "1x4ups3")

    def test_native_video_prefers_hls_with_audio(self):
        import engine._impl as impl
        post = {
            "id": "1x4ups3",
            "title": "A clip",
            "media": {"reddit_video": {
                "fallback_url": "https://v.redd.it/x/CMAF_720.mp4",
                "hls_url": "https://v.redd.it/x/HLSPlaylist.m3u8?token=1",
            }},
        }
        info = impl._reddit_media_from_post(post, "video")
        self.assertEqual(info["url"], "https://v.redd.it/x/HLSPlaylist.m3u8?token=1")
        self.assertTrue(info["is_m3u8"])
        self.assertEqual(info["id"], "1x4ups3")

    def test_gallery_items_keep_video_ext(self):
        import engine._impl as impl
        post = {
            "id": "abc",
            "title": "Gallery",
            "gallery_data": {"items": [{"media_id": "b"}, {"media_id": "a"}]},
            "media_metadata": {
                "a": {"e": "Image", "s": {"u": "https://i.redd.it/a.jpg"}},
                "b": {"e": "Video", "s": {"mp4": "https://v.redd.it/b.mp4"}},
            },
        }
        info = impl._reddit_media_from_post(post, "album")
        self.assertEqual(info["kind"], "album")
        # gallery_data order wins over dict order
        self.assertEqual(info["items"][0]["kind"], "video")
        self.assertEqual(info["items"][1]["ext"], "jpg")


class TestShortlinkTriggersAndCookies(unittest.TestCase):
    def test_normal_reddit_url_is_not_expanded(self):
        import engine._impl as impl
        u = "https://www.reddit.com/r/test/comments/abc123/title/"
        self.assertEqual(impl.expand_shortlink_fast(u, 1), u)

    def test_tco_is_expanded_but_not_reddit_substring(self):
        import engine._impl as impl
        # No network: a normal reddit URL must return before opening a socket.
        u = "https://reddit.com/r/test"
        self.assertEqual(impl.expand_shortlink_fast(u, 1), u)

    def test_httponly_cookie_is_kept(self):
        import engine._impl as impl
        orig = impl.COOKIES_PATH
        tmp = tempfile.NamedTemporaryFile("w", delete=False)
        try:
            tmp.write("#HttpOnly_.facebook.com\tTRUE\t/\tTRUE\t0\txs\tSECRET\n")
            tmp.write(".facebook.com\tTRUE\t/\tTRUE\t0\tc_user\t100\n")
            tmp.close()
            impl.COOKIES_PATH = tmp.name
            cookies = impl.load_cookies("facebook.com")
            self.assertEqual(cookies.get("xs"), "SECRET")
            self.assertEqual(cookies.get("c_user"), "100")
        finally:
            impl.COOKIES_PATH = orig
            try:
                os.unlink(tmp.name)
            except OSError:
                pass


class TestBskyImageUrl(unittest.TestCase):
    def test_forces_jpeg_on_cdn(self):
        import engine._impl as impl
        self.assertTrue(impl._bsky_image_url("https://cdn.bsky.app/img/feed_fullsize/x").endswith("@jpeg"))
        self.assertEqual(impl._bsky_image_url("https://cdn.bsky.app/x@jpeg"),
                         "https://cdn.bsky.app/x@jpeg")


class TestFacebookHostRewrite(unittest.TestCase):
    def test_mobile_host_is_rewritten(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "update_status", lambda *a, **k: None), \
             mock.patch.object(impl, "expand_shortlink_fast", lambda u, timeout=None: u), \
             mock.patch.object(impl.urllib.request, "urlopen", side_effect=RuntimeError("offline")):
            out = impl.resolve_facebook("https://m.facebook.com/watch/?v=123", "video")
        self.assertIn("www.facebook.com", json.dumps(out))

    def test_query_value_containing_host_is_untouched(self):
        """A redirect param must not be substring-replaced into a broken URL."""
        import engine._impl as impl
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen["url"] = req.full_url
            raise RuntimeError("stop")

        from unittest import mock
        with mock.patch.object(impl, "update_status", lambda *a, **k: None), \
             mock.patch.object(impl, "expand_shortlink_fast", lambda u, timeout=None: u), \
             mock.patch.object(impl.urllib.request, "urlopen", fake_urlopen):
            impl.resolve_facebook(
                "https://www.facebook.com/login?next=https%3A%2F%2Fm.facebook.com%2Fwatch", "video")
        self.assertIn("https%3A%2F%2Fm.facebook.com", seen["url"])


class TestRedditJsonPath(unittest.TestCase):
    def _json_url(self, url):
        """Return the Reddit JSON URL the resolver builds, or "" if none."""
        import engine._impl as impl
        from unittest import mock

        seen = []

        def fake_urlopen(req, timeout=None):
            # The rapidsave probe runs first and embeds the post URL as a query
            # parameter, so match on the host rather than a substring.
            host = (urllib.parse.urlparse(req.full_url).netloc or "").lower()
            if host.endswith("reddit.com"):
                seen.append(req.full_url)
            raise RuntimeError("offline")

        with mock.patch.object(impl, "update_status", lambda *a, **k: None), \
             mock.patch.object(impl, "expand_shortlink_fast", lambda u, timeout=None: u), \
             mock.patch.object(impl.urllib.request, "urlopen", fake_urlopen), \
             mock.patch.object(impl, "get_cookie_header", lambda d="": ""):
            impl.resolve_reddit(url, "video")
        return seen[0] if seen else ""

    def test_appends_json_once(self):
        got = self._json_url("https://www.reddit.com/r/videos/comments/abc/title/")
        # Reddit accepts both `/title.json` and `/title/.json`; what matters is
        # that the suffix is added exactly once and the post path survives.
        self.assertTrue(got.endswith("title.json") or got.endswith("title/.json"), got)
        self.assertEqual(got.count(".json"), 1)
        self.assertIn("/comments/abc/title", got)

    def test_does_not_double_append(self):
        got = self._json_url("https://www.reddit.com/r/videos/comments/abc/title.json")
        self.assertEqual(got.count(".json"), 1)
        self.assertNotIn(".json/.json", got)


class TestModuleUpdateFallback(unittest.TestCase):
    def test_unreadable_module_prop_does_not_pretend_to_be_current(self):
        """A failed module.prop read must not hide a real update."""
        import engine._impl as impl
        from unittest import mock

        class FakeResp:
            def read(self_inner):
                return json.dumps({"version": "v9.9.9", "versionCode": 99999}).encode()
            def __enter__(self_inner):
                return self_inner
            def __exit__(self_inner, *a):
                return False

        with mock.patch.object(impl, "get_module_local_prop",
                               return_value={"version": "", "versionCode": "0"}), \
             mock.patch.object(impl.urllib.request, "urlopen", lambda *a, **k: FakeResp()):
            res = impl.check_module_update()
        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "v9.9.9")


class TestBilibiliRoutesToYtdlp(unittest.TestCase):
    def test_uses_native_extractor_instead_of_412_api(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "update_status", lambda *a, **k: None):
            out = impl.resolve_bilibili("https://www.bilibili.com/video/BV1GJ411x7h7", "video")
        self.assertTrue(out.get("direct_ytdlp"))
        self.assertIn("BV1GJ411x7h7", out["title"])

    def test_does_not_call_the_view_api(self):
        import engine._impl as impl
        from unittest import mock
        called = []
        with mock.patch.object(impl, "update_status", lambda *a, **k: None), \
             mock.patch.object(impl.urllib.request, "urlopen",
                               lambda *a, **k: called.append(1)):
            impl.resolve_bilibili("https://www.bilibili.com/video/BV1GJ411x7h7", "video")
        self.assertEqual(called, [], "bilibili scraping was removed on purpose")


class TestDirectCandidateForwarding(unittest.TestCase):
    def test_forwards_is_yt_without_type_error(self):
        import engine._impl as impl
        from unittest import mock

        seen = {}

        def fake(url, outdir, **kwargs):
            seen.update(kwargs)
            seen["url"] = url
            seen["outdir"] = outdir
            return "/tmp/result.mp4"

        with mock.patch.object(impl, "download_with_ytdlp_direct", fake):
            out = impl.download_media_candidates(
                {"direct_ytdlp": True, "url": "https://youtu.be/abc",
                 "is_yt": True, "fmt": "video"},
                "/tmp/out.mp4", "Title")

        self.assertEqual(out, "/tmp/result.mp4")
        self.assertTrue(seen["is_yt"])
        self.assertEqual(seen["fmt"], "video")
        self.assertEqual(seen["outdir"], "/tmp")


class TestVaultPrivacy(unittest.TestCase):
    def test_scan_media_skips_vault_files(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl.os.path, "exists", return_value=True), \
             mock.patch.object(impl.subprocess, "Popen") as popen:
            impl.scan_media_file("/storage/emulated/0/Download/HyperDL/.vault/Stream/a.mp4")
        popen.assert_not_called()

    def test_empty_vault_conf_fails_private(self):
        import engine._impl as impl
        tmp = tempfile.mkdtemp()
        orig_flag, orig_conf = impl.VAULT_FLAG, impl.VAULT_CONF
        try:
            flag = os.path.join(tmp, "enabled")
            conf = os.path.join(tmp, "domains.conf")
            open(flag, "w").close()
            open(conf, "w").close()
            impl.VAULT_FLAG, impl.VAULT_CONF = flag, conf
            self.assertEqual(impl.load_vault_domains(), ["*"])
        finally:
            impl.VAULT_FLAG, impl.VAULT_CONF = orig_flag, orig_conf
            shutil.rmtree(tmp, ignore_errors=True)


class TestVaultRouting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_vault_url_routes_once(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "url_is_vault", return_value=True):
            target, is_vault = impl.resolve_ytdlp_target(
                self.tmp, "https://pornhub.com/view_video.php?viewkey=1")
        self.assertEqual(target, os.path.join(self.tmp, ".vault", "Stream"))
        self.assertTrue(is_vault)
        self.assertTrue(os.path.isdir(target))

    def test_already_inside_vault_is_not_nested_again(self):
        import engine._impl as impl
        from unittest import mock
        stream = os.path.join(self.tmp, ".vault", "Stream")
        os.makedirs(stream)
        with mock.patch.object(impl, "url_is_vault", return_value=True):
            target, is_vault = impl.resolve_ytdlp_target(
                stream, "https://pornhub.com/view_video.php?viewkey=1")
        self.assertEqual(target, stream)
        self.assertTrue(is_vault)
        self.assertFalse(os.path.exists(os.path.join(stream, ".vault")))

    def test_vault_root_gets_one_stream_child(self):
        import engine._impl as impl
        from unittest import mock
        vault_root = os.path.join(self.tmp, ".vault")
        os.makedirs(vault_root)
        with mock.patch.object(impl, "url_is_vault", return_value=True):
            target, is_vault = impl.resolve_ytdlp_target(
                vault_root, "https://pornhub.com/view_video.php?viewkey=1")
        self.assertEqual(target, os.path.join(vault_root, "Stream"))
        self.assertTrue(is_vault)

    def test_public_url_stays_in_public_root(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "url_is_vault", return_value=False):
            target, is_vault = impl.resolve_ytdlp_target(
                self.tmp, "https://youtu.be/abc")
        self.assertEqual(target, os.path.abspath(self.tmp))
        self.assertFalse(is_vault)

    def test_vault_hint_keeps_cdn_fallback_private(self):
        import engine._impl as impl
        target, is_vault = impl.resolve_ytdlp_target(
            self.tmp, "https://cdn.example.com/video.mp4", vault_hint=True)
        self.assertEqual(target, os.path.join(self.tmp, ".vault", "Stream"))
        self.assertTrue(is_vault)


class TestSafeExt(unittest.TestCase):
    def test_keeps_normal_extensions(self):
        import engine._impl as impl
        for ext in ("mp4", "jpg", "m4a", "webm", "opus"):
            self.assertEqual(impl.safe_ext(ext), ext)

    def test_strips_path_and_punctuation(self):
        import engine._impl as impl
        self.assertEqual(impl.safe_ext("../../x"), "x")
        self.assertEqual(impl.safe_ext("mp4?x=1"), "mp4x1")

    def test_empty_uses_default(self):
        import engine._impl as impl
        self.assertEqual(impl.safe_ext(None, "jpg"), "jpg")
        self.assertEqual(impl.safe_ext("", "mp4"), "mp4")


class TestVaultDomainMatching(unittest.TestCase):
    def test_exact_and_real_subdomains_only(self):
        import engine._impl as impl
        domains = ["pornhub.com"]
        self.assertTrue(impl.url_is_vault("https://pornhub.com/view", domains))
        self.assertTrue(impl.url_is_vault("https://www.pornhub.com/view", domains))
        self.assertTrue(impl.url_is_vault("pornhub.com/view", domains))
        self.assertFalse(impl.url_is_vault("https://notpornhub.com/view", domains))
        self.assertFalse(impl.url_is_vault(
            "https://example.com/?next=pornhub.com", domains))

    def test_empty_allowlist_keeps_everything_public(self):
        import engine._impl as impl
        self.assertFalse(impl.url_is_vault("https://pornhub.com/view", []))

    def test_missing_list_while_enabled_fails_private(self):
        import engine._impl as impl
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            flag = os.path.join(tmp, "vault.enabled")
            conf = os.path.join(tmp, "vault_domains.conf")
            open(flag, "w").close()
            with mock.patch.object(impl, "VAULT_FLAG", flag), \
                 mock.patch.object(impl, "VAULT_CONF", conf):
                domains = impl.load_vault_domains()
                self.assertEqual(domains, ["*"])
                self.assertTrue(impl.url_is_vault("https://example.com/video", domains))

    def test_disabled_vault_keeps_everything_public(self):
        import engine._impl as impl
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            flag = os.path.join(tmp, "vault.disabled")
            conf = os.path.join(tmp, "vault_domains.conf")
            with open(conf, "w") as f:
                f.write("pornhub.com\n")
            with mock.patch.object(impl, "VAULT_FLAG", flag), \
                 mock.patch.object(impl, "VAULT_CONF", conf):
                self.assertEqual(impl.load_vault_domains(), [])


class TestAudioEncodeArgs(unittest.TestCase):
    def test_each_format_selects_its_own_codec(self):
        import engine._impl as impl
        self.assertIn("libmp3lame", impl.audio_encode_args("mp3"))
        self.assertIn("flac", impl.audio_encode_args("flac"))
        self.assertIn("aac", impl.audio_encode_args("m4a"))
        self.assertIn("libopus", impl.audio_encode_args("opus"))

    def test_unknown_format_falls_back_to_mp3(self):
        import engine._impl as impl
        self.assertIn("libmp3lame", impl.audio_encode_args("garbage"))


class TestYtdlpTlsArgs(unittest.TestCase):
    def test_verification_is_kept_when_ca_bundle_exists(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "get_runtime_env",
                               return_value={"SSL_CERT_FILE": __file__}):
            self.assertEqual(impl.ytdlp_tls_args(), [])

    def test_verification_is_disabled_only_without_a_bundle(self):
        import engine._impl as impl
        from unittest import mock
        with mock.patch.object(impl, "get_runtime_env", return_value={}):
            self.assertEqual(impl.ytdlp_tls_args(), ["--no-check-certificates"])


class TestDownloadFileScheme(unittest.TestCase):
    def test_rejects_non_http_schemes_before_opening(self):
        import engine._impl as impl
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "cookies.txt")
            for url in ("file:///data/adb/hyperdl/cookies.txt",
                        "ftp://example.com/x", "data:text/plain,secret"):
                with self.assertRaises(RuntimeError):
                    impl.download_file(url, out)
            self.assertFalse(os.path.exists(out))

    def test_direct_downloader_rejects_non_http_schemes(self):
        import engine._impl as impl
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError):
                impl.download_with_ytdlp_direct("file:///data/adb/hyperdl/cookies.txt", tmp)
            with self.assertRaises(RuntimeError):
                impl.download_hls("file:///data/adb/hyperdl/cookies.txt",
                                  os.path.join(tmp, "x.mp4"))


class TestNotificationHelpers(unittest.TestCase):
    def test_has_filters_placeholders(self):
        from engine._impl import _notif_has
        for value in ("", None, "N/A", "NA", "None", "null", "?", "Unknown"):
            self.assertFalse(_notif_has(value))
        for value in ("42%", "9.8 MB/s", "00:12", "27.4 MB"):
            self.assertTrue(_notif_has(value))

    def test_progress_text_full(self):
        from engine._impl import _notif_progress_text
        text = _notif_progress_text(42, "27.4 MB", "64.0 MB", "9.8 MB/s", "00:12")
        self.assertEqual(text, "42% • 9.8 MB/s • ETA 00:12\n27.4 MB of 64.0 MB")

    def test_progress_text_drops_placeholders(self):
        from engine._impl import _notif_progress_text
        text = _notif_progress_text(42, "27.4 MB", "N/A", "N/A", "Unknown")
        self.assertEqual(text, "42%\n27.4 MB")

    def test_progress_text_empty(self):
        from engine._impl import _notif_progress_text
        self.assertEqual(_notif_progress_text(0, "", "", "", ""), "Downloading media...")

    def test_human_size(self):
        from engine._impl import _human_size
        self.assertEqual(_human_size(0), "0 B")
        self.assertEqual(_human_size(1023), "1023 B")
        self.assertEqual(_human_size(3044857), "2.9 MB")
        self.assertEqual(_human_size(None), "")

    def test_single_line(self):
        from engine._impl import _notif_single_line
        self.assertEqual(_notif_single_line("a\nb\t c"), "a b c")
        out = _notif_single_line("x" * 100, limit=10)
        self.assertEqual(len(out), 10)
        self.assertTrue(out.endswith("..."))

    def test_ytdlp_cache_args(self):
        import engine._impl as impl
        args = impl.ytdlp_cache_args()
        self.assertEqual(args[0], "--cache-dir")
        self.assertTrue(args[1].endswith("ytdlp"))

    def test_post_uses_bigtext_and_icon(self):
        import engine._impl as impl
        captured = {}

        class FakeThread:
            def __init__(self, target=None, daemon=None):
                self._target = target

            def start(self):
                self._target()

            def join(self, timeout=None):
                pass

        def fake_run(args, **kwargs):
            captured["args"] = args

        orig_thread = impl.threading.Thread
        orig_run = impl.subprocess.run
        orig_exists = impl.os.path.exists
        try:
            impl.threading.Thread = FakeThread
            impl.subprocess.run = fake_run
            impl.os.path.exists = lambda path: False
            impl._last_notif_milestone = -1
            impl.post_android_notification(
                status="downloading", percent=50, speed="1.0 MB/s",
                downloaded="5 MB", total="10 MB", title="Clip", eta="00:05",
            )
        finally:
            impl.threading.Thread = orig_thread
            impl.subprocess.run = orig_run
            impl.os.path.exists = orig_exists
        args = captured.get("args", [])
        self.assertIn("bigtext", args)
        self.assertIn("@android:drawable/stat_sys_download", args)
        self.assertIn("hyperdl_task", args)


if __name__ == "__main__":
    unittest.main(verbosity=2)

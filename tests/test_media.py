"""Offline unit tests and a short real FFmpeg end-to-end check."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from frametrace import media


def film():
    return {
        "title": "逆流换热原理",
        "heat": None,
        "theme": "paper",
        "voice": False,
        "shots": [
            {
                "id": "S01",
                "title": "安全预演",
                "source": "演示 / 1",
                "text": "先读原文，再看图解。",
                "narration": "先读原文，再看图解。",
            },
            {
                "id": "S02",
                "title": "按镜头改稿",
                "source": "演示 / 2",
                "text": "检查图文同步。",
                "narration": "检查图文同步。",
            },
        ],
    }


class MediaTests(unittest.TestCase):
    def test_invalid_references(self):
        for changes in (
            {"id": "../bad"},
            {"id": "s01"},
            {"background": "https://example.org/a.png"},
            {"background": "image.png"},
            {"text": "  "},
            {"text": " \x00"},
        ):
            project = film()
            project["shots"][1].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                media._validate(project)

    def test_collision_and_overflow(self):
        issues = media._issues(
            [
                ("title", (60, 121, 144, 180)),
                ("caption", (80, 136, 222, 198)),
                ("source", (1210, 691, 1289, 706)),
            ]
        )
        self.assertIn("caption:title:overlap", issues)
        self.assertIn("caption:outside_safe_area", issues)
        self.assertIn("source:clipped", issues)

    def test_audio_clocks_and_reuse(self):
        s = media._validate(film())[0]
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(media, "_speak", return_value=b"\x00\x05" * 2100) as say,
        ):
            cue, pcm, approx, hit = media._audio(s, Path(d), True)
            self.assertFalse(approx or hit)
            self.assertEqual(cue[0][0:2], (5, 7))  # 2100 samples need two frames
            self.assertEqual(len(pcm), 72 * media.FRAME_BYTES)
            self.assertTrue(media._audio(s, Path(d), True)[-1])
            self.assertEqual(say.call_count, 1)
            next(Path(d).glob("*.pcm")).write_bytes(b"damaged")
            self.assertFalse(media._audio(s, Path(d), True)[-1])
            self.assertEqual(say.call_count, 2)
            self.assertEqual(media._clock(24 * 3600 + 1), "01:00:00,042")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
    def test_render_verify_edit_and_recover(self):
        try:
            media._fonts()
        except ValueError:
            self.skipTest("A Chinese font is required")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            cache, out = base / "缓存", base / "first run"
            project = film()
            project["voice"] = True
            # Force the no-speech fallback independently of the host's installed voice.
            with patch.object(media.shutil, "which", return_value=None):
                r = media.render(project, out, cache)
            self.assertEqual(r["audio_status"], "unavailable")
            self.assertEqual(r["decision"], "review")
            self.assertFalse(r["release_approved"])
            self.assertEqual(r["rendered"], ["S01", "S02"])
            self.assertEqual([shot["panel"] for shot in r["shots"]], ["extract", "extract"])
            self.assertEqual(r["checks"]["verified_pts"], r["frames"])
            self.assertEqual(len(r["checks"]["sample_frames"]), 6)
            self.assertFalse(r["checks"]["black_samples"])
            self.assertFalse(r["checks"]["black_intervals_seconds"])
            self.assertIn("00:00:03,208", (out / "captions.srt").read_text(encoding="utf-8"))
            self.assertEqual(r["sha256"], media._hash(out / "movie.mp4"))
            self.assertEqual(r["sha256"], json.loads((out / "quality.json").read_text())["sha256"])
            with Image.open(out / "poster.jpg") as poster:
                self.assertEqual(poster.size, (1280, 720))

            project["voice"] = False
            project["shots"][1]["text"] = "重新检查本镜。"
            after = media.render(project, base / "revision", cache)
            self.assertEqual(after["decision"], "pass")
            self.assertEqual(after["rendered"], ["S02"])
            self.assertEqual(after["reused"], ["S01"])
            self.assertEqual(r["shots"][0]["sha256"], after["shots"][0]["sha256"])
            self.assertNotEqual(r["shots"][1]["sha256"], after["shots"][1]["sha256"])
            self.assertEqual(r["sha256"], media._hash(out / "movie.mp4"))

            project["shots"][0]["background"] = str(out / "poster.jpg")
            project["shots"][1]["background"] = str(out / "shots/S01.mp4")
            overlaid = media.render(project, base / "media", cache)
            self.assertEqual([x["panel"] for x in overlaid["shots"]], ["media", "media"])
            self.assertEqual(overlaid["shots"][0]["background_sha256"], media._hash(out / "poster.jpg"))
            self.assertFalse(overlaid["audio"])
            black = base / "black.png"
            Image.new("RGB", (320, 180), "black").save(black)
            project["shots"] = project["shots"][:1]
            project["shots"][0]["background"] = str(black)
            bad = media.render(project, base / "bad-insert", cache)
            self.assertEqual(bad["decision"], "review")
            self.assertEqual(bad["checks"]["black_media_samples"], bad["checks"]["sample_frames"])


if __name__ == "__main__":
    unittest.main()

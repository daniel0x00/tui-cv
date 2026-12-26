"""PDF exporter regression checks. Run with python3 -m unittest."""

import argparse
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build


class PdfBuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(build, HERE=root, PRINT_HTML=root / ".cv-print.html")
        paths.start()
        self.addCleanup(paths.stop)
        self.cfg = json.loads(build.CONFIG.read_text(encoding="utf-8"))
        self.avatar = root / "avatar.png"
        self.cfg["sidebar"]["avatar"] = self.avatar.name
        self.avatar.write_bytes(b"first")
        self.output = root / (self.cfg["outputs"]["pdf"]["filename"] + ".pdf")
        self.renderer = root / "renderer"
        self.renderer.touch()
        self.args = argparse.Namespace(chrome=str(self.renderer), incremental=True, skills=7,
                                       honours=4, max_pages=1, keep_html=False)
        self.pdf = b"%PDF-1.4\n/Type /Page\n%%EOF"
        renderer = patch.object(build.subprocess, "run", side_effect=self.render)
        self.chrome = renderer.start()
        self.addCleanup(renderer.stop)

    def render(self, command, **kwargs):
        target = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--print-to-pdf="))
        self.assertFalse(Path(target).exists())
        if self.pdf is not None:
            Path(target).write_bytes(self.pdf)
        return subprocess.CompletedProcess(command, 0, stderr="")

    def export(self):
        build.build_pdf(self.cfg, self.args)

    def test_reuse_keeps_preview_and_default_forces_render(self):
        self.export()
        self.cfg["theme"]["default"] = "light"
        self.args.keep_html = True
        self.export()
        self.assertEqual(self.chrome.call_count, 1)
        self.assertEqual(build.PRINT_HTML.read_text(encoding="utf-8"),
                         build.render_pdf_html(self.cfg, 7, 4))
        self.args.incremental = self.args.keep_html = False
        self.export()
        self.assertEqual(self.chrome.call_count, 2)
        self.assertFalse(build.PRINT_HTML.exists())

    def test_changed_inputs_or_output_force_render(self):
        self.export()
        self.avatar.write_bytes(b"other")
        self.export()
        self.args.skills = 0
        self.export()
        self.output.write_bytes(b"changed")
        self.export()
        self.output.unlink()
        self.export()
        self.renderer.write_bytes(b"updated")
        self.export()
        self.assertEqual(self.chrome.call_count, 6)
        self.assertEqual(self.output.read_bytes(), self.pdf)

    def test_external_image_bypasses_cache(self):
        self.cfg["sidebar"]["avatar"] = "https://example.org/avatar.png"
        self.export()
        self.export()
        self.assertEqual(self.chrome.call_count, 2)

    def test_page_limit_rechecked_on_hit(self):
        self.pdf = b"%PDF-1.4\n/Type /Page\n/Type /Page\n%%EOF"
        self.args.max_pages = 2
        self.export()
        self.args.max_pages = 1
        with self.assertRaisesRegex(ValueError, "PDF has 2 pages"):
            self.export()
        self.assertEqual(self.chrome.call_count, 1)

    def test_failed_render_preserves_previous_pdf_and_stamp(self):
        self.export()
        original = self.output.read_bytes()
        self.cfg["profile"]["title"] += " changed"
        for data in (None, b"%PDF-1.4\n/Type /Page", b"%PDF-1.4\n/Type /Page /Type /Page\n%%EOF"):
            with self.subTest(pdf=data):
                self.pdf = data
                with self.assertRaises(ValueError):
                    self.export()
                self.assertEqual(self.output.read_bytes(), original)
                self.assertFalse(build.PRINT_HTML.exists())
        self.cfg["profile"]["title"] = self.cfg["profile"]["title"].removesuffix(" changed")
        self.export()
        self.assertEqual(self.chrome.call_count, 4)

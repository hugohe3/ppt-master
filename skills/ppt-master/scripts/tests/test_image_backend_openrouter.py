#!/usr/bin/env python3
"""PPT Master - OpenRouter image response regression tests.

Exercise the real decoder and save path with mocked chat completions.

Usage:
    python3 -m unittest tests.test_image_backend_openrouter

Examples:
    python3 -m unittest tests.test_image_backend_openrouter.OpenRouterImageTests

Dependencies:
    Pillow, requests
"""

import base64
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from PIL import Image

from image_backends import backend_openrouter


class OpenRouterImageTests(unittest.TestCase):
    def setUp(self) -> None:
        buf = io.BytesIO()
        with Image.new("RGB", (1, 1), "red") as image:
            image.save(buf, "PNG")
        self.png = buf.getvalue()
        self.payload = base64.b64encode(self.png).decode("ascii")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "photo.png"
        self.log = io.StringIO()

    def _generate(self, message: dict) -> str:
        with patch.object(backend_openrouter.requests, "post") as post, redirect_stdout(self.log):
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"choices": [{"message": message}]}
            return backend_openrouter._generate_image(
                "test", "photo", output_dir=str(self.path.parent), filename=self.path.name,
            )

    def test_inline_wrapped_png_is_saved_byte_for_byte(self) -> None:
        encoded = quote(self.payload, safe="")
        uri = f"data:image/png;base64,{encoded[:16]}\n{encoded[16:]}"
        self.assertEqual(self._generate({"content": f"![image]({uri}) caption"}), str(self.path))
        self.assertEqual(self.path.read_bytes(), self.png)

    def test_dedicated_image_url_fragment_is_not_saved(self) -> None:
        uri = f"data:image/png;base64,{self.payload}#left"
        self._generate({"images": [{"image_url": {"url": uri}}]})
        self.assertEqual(self.path.read_bytes(), self.png)

    def test_invalid_responses_never_create_an_output_or_report_success(self) -> None:
        for uri in (
            "data:image/png;name=base64,SGVsbG8=",
            "data:image/png;base64,SGVsbG8=",
            "data:image/png;base64," + self.payload[:16],
            "data:image/png;base64," + self.payload[:16] + "!" + self.payload[16:],
        ):
            with self.subTest(uri=uri):
                with self.assertRaises(ValueError):
                    self._generate({"images": [{"image_url": uri}]})
                self.assertFalse(self.path.exists())
                self.assertNotIn("File saved to", self.log.getvalue())
                self.assertNotIn("Image generated", self.log.getvalue())

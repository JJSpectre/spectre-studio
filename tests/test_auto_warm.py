"""Automatic models M5 (user, 2026-12-14): load early, before the question is sent.

Opening the Code page, or attaching an image, warms the model an Automatic role would use. Warming is
background work: it loads only what fits next to what's loaded, never unloads, and a role set to a specific
model is left alone (it still asks first when a question needs it). A fake backend.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
import test_engine  # noqa: E402
from test_auto_load import AutoCase  # noqa: E402


class Warm(AutoCase):
    post = test_engine.EngineRoute.post

    def warm(self, kind):
        return self.post("/api/model-warm", json.dumps({"for": kind}).encode("utf-8"))

    def test_the_code_page_warms_an_automatic_code_model(self):
        fake = self.fake(loaded=["maker/gemma"], roles={"code": "auto"}, preferred={"code": ["maker/inkling"]})
        sent = self.warm("code")
        self.assertEqual(sent, {"status": 200, "value": {"ready": "maker/inkling", "note": None}})
        self.assertEqual(fake.changes(), [("load", "maker/inkling")])

    def test_an_attached_image_warms_a_model_that_reads_images(self):
        fake = self.fake(loaded=["maker/flint"], roles={"chat": "auto"},
                         preferred={"chat": ["maker/flint", "maker/gemma"]})
        self.assertEqual(self.warm("image")["value"]["ready"], "maker/gemma")
        self.assertEqual(fake.changes(), [("load", "maker/gemma")])

    def test_an_automatic_image_role_is_warmed_without_unloading(self):
        fake = self.fake(loaded=["maker/flint", "maker/inkling"], roles={"chat": "maker/flint", "image": "auto"},
                         preferred={"image": ["maker/gemma"]})
        sent = self.warm("image")   # 24 + 18 loaded leaves no room for Gemma: it waits, nothing changes
        self.assertEqual(sent["status"], 200)
        self.assertIsNone(sent["value"]["ready"])
        self.assertIn("no room", sent["value"]["note"])
        self.assertEqual(fake.changes(), [])

    def test_warming_never_unloads(self):
        fake = self.fake(loaded=["maker/flint", "maker/gemma"], roles={"code": "auto"},
                         preferred={"code": ["maker/inkling"]})
        self.assertIsNone(self.warm("code")["value"]["ready"])
        self.assertEqual(fake.changes(), [])

    def test_a_specific_model_is_left_alone(self):
        fake = self.fake(roles={"chat": "maker/inkling"})
        sent = self.warm("code")
        self.assertIsNone(sent["value"]["ready"])
        self.assertIn("isn't loaded", sent["value"]["note"])
        self.assertEqual(fake.changes(), [])

    def test_a_bad_request_is_refused(self):
        self.fake()
        self.assertEqual(self.warm("everything")["status"], 400)


if __name__ == "__main__":
    unittest.main()

"""Unit tests for SubQ Blender Studio core pieces (no network, no Blender required)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio.blender_runner import extract_code, validate_script  # noqa: E402
from studio.cli import build_parser  # noqa: E402
from studio.config import get_api_key, mask_key  # noqa: E402
from studio.pipeline import Run, create_run, new_run_id, slugify  # noqa: E402
from studio.server import make_server, safe_output_file  # noqa: E402
from studio.subq import consume_sse, usage_totals  # noqa: E402

CLEAN_SCRIPT = '''import bpy
import math
import random

bpy.ops.wm.read_factory_settings(use_empty=True)
random.seed(7)
scene = bpy.context.scene
bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0)
cam_data = bpy.data.cameras.new("HeroCam")
cam = bpy.data.objects.new("HeroCam", cam_data)
scene.collection.objects.link(cam)
cam.location = (4.0, -4.0, 3.0)
scene.camera = cam
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
'''


class ExtractCodeTests(unittest.TestCase):
    def test_fenced_python_block(self):
        reply = "Here is the scene:\n```python\nimport bpy\nprint('hi')\n```\nEnjoy!"
        self.assertEqual(extract_code(reply), "import bpy\nprint('hi')\n")

    def test_picks_longest_bpy_block(self):
        reply = "```python\nimport os\n```\nand then\n```python\nimport bpy\nprint(1)\nprint(2)\n```"
        code = extract_code(reply)
        self.assertIn("import bpy", code)
        self.assertNotIn("import os", code)

    def test_plain_code_with_preamble(self):
        reply = "Sure, here is the script.\nimport bpy\nscene = bpy.context.scene\n"
        code = extract_code(reply)
        self.assertTrue(code.startswith("import bpy"))
        self.assertIn("scene = bpy.context.scene", code)

    def test_no_code_returns_empty(self):
        self.assertEqual(extract_code("I cannot do that."), "")
        self.assertEqual(extract_code(""), "")


class ValidateScriptTests(unittest.TestCase):
    def test_clean_script_passes(self):
        self.assertEqual(validate_script(CLEAN_SCRIPT), [])

    def test_syntax_error(self):
        violations = validate_script("import bpy\ndef broken(:\n  pass\n")
        self.assertTrue(violations)
        self.assertTrue(violations[0].startswith("SyntaxError"))

    def test_forbidden_import(self):
        violations = validate_script("import bpy\nimport subprocess\n")
        self.assertTrue(any("subprocess" in v for v in violations))

    def test_forbidden_os_call(self):
        violations = validate_script("import bpy\nimport os\nos.system('del /q *')\n")
        self.assertTrue(any("os.system" in v for v in violations))

    def test_forbidden_builtin(self):
        violations = validate_script("import bpy\nopen('x.txt', 'w')\n")
        self.assertTrue(any("open()" in v for v in violations))

    def test_render_call_is_rejected(self):
        violations = validate_script(CLEAN_SCRIPT + "bpy.ops.render.render(write_still=True)\n")
        self.assertTrue(any("render.render" in v for v in violations))

    def test_missing_bpy(self):
        violations = validate_script("print('hello')\n")
        self.assertTrue(any("bpy" in v for v in violations))


class RunModelTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("A Brass Clockwork Orrery!!"), "a-brass-clockwork-orrery")
        self.assertEqual(slugify("   "), "scene")
        self.assertLessEqual(len(slugify("x" * 200)), 28)

    def test_run_id_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = new_run_id("test scene", root)
            (root / first).mkdir()
            second = new_run_id("test scene", root)
            self.assertNotEqual(first, second)

    def test_create_run_and_persist_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = create_run("A glowing lantern", root=Path(tmp), run_id="r1", rounds=2, quality="hero", blender="C:/x/blender.exe")
            self.assertEqual(run.data["status"], "queued")
            self.assertEqual(run.data["config"]["width"], 1920)
            self.assertEqual(run.data["config"]["height"], 1080)
            self.assertEqual(run.data["config"]["rounds"], 2)
            run.set(status="running", stage="concept")
            run.event("hello", "info")
            run.add_usage({"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30, "completion_tokens_details": {"reasoning_tokens": 5}})
            on_disk = json.loads((Path(tmp) / "r1" / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["status"], "running")
            self.assertEqual(len(on_disk["events"]), 1)
            self.assertEqual(on_disk["events"][0]["message"], "hello")
            self.assertEqual(on_disk["usage"]["calls"], 1)
            self.assertEqual(on_disk["usage"]["reasoning_tokens"], 5)
            self.assertEqual(on_disk["usage"]["total_tokens"], 30)

    def test_usage_totals(self):
        u = usage_totals({"prompt_tokens": 107, "completion_tokens": 226, "total_tokens": 333, "completion_tokens_details": {"reasoning_tokens": 223}})
        self.assertEqual(u, {"prompt_tokens": 107, "completion_tokens": 226, "reasoning_tokens": 223, "total_tokens": 333})
        self.assertEqual(usage_totals(None)["total_tokens"], 0)

    def test_unknown_quality_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                create_run("x", root=Path(tmp), quality="ultra")


class StreamTests(unittest.TestCase):
    def test_consume_sse(self):
        lines = [
            "",
            'data: {"id":"chatcmpl-1","model":"subq-savant-latest","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            'data: {"id":"chatcmpl-1","model":"subq-savant-latest","choices":[{"index":0,"delta":{"reasoning":"thinking..."},"finish_reason":null}]}',
            'data: {"id":"chatcmpl-1","model":"subq-savant-latest","choices":[{"index":0,"delta":{"content":"import bpy\\n"},"finish_reason":null}]}',
            'data: {"id":"chatcmpl-1","model":"subq-savant-latest","choices":[{"index":0,"delta":{"content":"print(1)\\n"},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":7,"total_tokens":12,"completion_tokens_details":{"reasoning_tokens":2}}}',
            "data: [DONE]",
        ]
        content, reasoning, usage, model, rid, finish = consume_sse(lines)
        self.assertEqual(content, "import bpy\nprint(1)\n")
        self.assertEqual(reasoning, "thinking...")
        self.assertEqual(usage["completion_tokens"], 7)
        self.assertEqual(model, "subq-savant-latest")
        self.assertEqual(rid, "chatcmpl-1")
        self.assertEqual(finish, "stop")

    def test_consume_sse_ignores_garbage(self):
        content, reasoning, usage, model, rid, finish = consume_sse(["event: ping", "data: not json", ": comment"])
        self.assertEqual((content, reasoning, usage, model, rid, finish), ("", "", {}, "", "", ""))

    def test_default_budget_is_model_max(self):
        from studio.config import DEFAULT_MAX_TOKENS
        self.assertEqual(DEFAULT_MAX_TOKENS, 128000)


class KeyTests(unittest.TestCase):
    def test_env_key_wins(self):
        old = os.environ.get("SUBQ_API_KEY")
        os.environ["SUBQ_API_KEY"] = "test-key-123"
        try:
            self.assertEqual(get_api_key(), "test-key-123")
        finally:
            if old is None:
                os.environ.pop("SUBQ_API_KEY", None)
            else:
                os.environ["SUBQ_API_KEY"] = old

    def test_mask_hides_secret(self):
        masked = mask_key("sk-proj-abcdefghijklmnop")
        self.assertNotIn("abcdefghijklmnop", masked)
        self.assertIn("len 24", masked)
        self.assertEqual(mask_key(None), "(not set)")


class CliTests(unittest.TestCase):
    def test_parser_generate(self):
        parser = build_parser()
        args = parser.parse_args(["generate", "a", "red", "lantern", "--rounds", "2", "--quality", "draft"])
        self.assertEqual(args.command, "generate")
        self.assertEqual(args.prompt, ["a", "red", "lantern"])
        self.assertEqual(args.rounds, 2)
        self.assertEqual(args.quality, "draft")
        self.assertEqual(args.effort, "max")

    def test_parser_serve(self):
        parser = build_parser()
        args = parser.parse_args(["serve", "--port", "9911"])
        self.assertEqual(args.command, "serve")
        self.assertEqual(args.port, 9911)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.httpd = make_server(port=0, outputs_dir=self.root)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def test_index_and_health(self):
        r = requests.get(self.base + "/", timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertIn("SubQ", r.text)
        self.assertEqual(requests.get(self.base + "/health", timeout=5).json()["ok"], True)
        self.assertEqual(requests.get(self.base + "/static/app.js", timeout=5).status_code, 200)

    def test_config_shape(self):
        cfg = requests.get(self.base + "/api/config", timeout=5).json()
        self.assertEqual(cfg["model"], "subq-savant-latest")
        self.assertEqual(cfg["effort"], "max")
        self.assertIn("hero", cfg["quality_presets"])
        self.assertIn("has_api_key", cfg)

    def test_empty_prompt_rejected(self):
        r = requests.post(self.base + "/api/generate", json={"prompt": "   ", "rounds": 1, "quality": "draft"}, timeout=5)
        self.assertEqual(r.status_code, 400)

    def test_bad_quality_rejected(self):
        r = requests.post(self.base + "/api/generate", json={"prompt": "x", "rounds": 1, "quality": "nope"}, timeout=5)
        self.assertEqual(r.status_code, 400)

    def test_jobs_list_empty(self):
        self.assertEqual(requests.get(self.base + "/api/jobs", timeout=5).json(), {"jobs": []})

    def test_unknown_job_404(self):
        self.assertEqual(requests.get(self.base + "/api/jobs/doesnotexist", timeout=5).status_code, 404)

    def test_outputs_and_traversal(self):
        run_dir = self.root / "abc123" / "final"
        run_dir.mkdir(parents=True)
        (run_dir / "hero.png").write_bytes(b"PNGDATA")
        r = requests.get(self.base + "/outputs/abc123/final/hero.png", timeout=5)
        self.assertEqual(r.content, b"PNGDATA")
        r = requests.get(self.base + "/outputs/abc123/final/hero.png?download=1", timeout=5)
        self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
        self.assertEqual(requests.get(self.base + "/outputs/../../secret.txt", timeout=5).status_code, 404)
        self.assertEqual(requests.get(self.base + "/outputs/abc123/..%2F..%2Fsecret.txt", timeout=5).status_code, 404)

    def test_safe_output_file_unit(self):
        (self.root / "r").mkdir()
        f = self.root / "r" / "a.txt"
        f.write_text("x")
        self.assertEqual(safe_output_file(self.root, "/outputs/r/a.txt"), f.resolve())
        self.assertIsNone(safe_output_file(self.root, "/outputs/r/../../a.txt"))
        self.assertIsNone(safe_output_file(self.root, "/outputs/r/missing.txt"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

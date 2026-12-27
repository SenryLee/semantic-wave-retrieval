"""用原始字节走 CLI 与 HTTP，确保错误与合法的四态响应分离。"""

import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from unittest.mock import patch

from semwave.execution import verify_json
from semwave.execution.contracts import MAX_INPUT_BYTES
from tests.test_execution import EXAMPLES, ROOT


def cli(*args, payload=b""):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "cli.py"), *args],
        input=payload, capture_output=True, timeout=15,
    )


class CommandLine(unittest.TestCase):
    def test_file_and_stdin(self):
        for name in ("conflict", "partial", "amount"):
            path = EXAMPLES / f"{name}.json"
            raw = path.read_bytes()
            result = cli("verify", str(path)) if name == "conflict" else cli("verify", "-", payload=raw)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), verify_json(raw))

    def test_rejected_payload(self):
        for raw, status, label in [
            (b'{"query":1,"query":2}', 2, "INVALID"),
            (b'\xff', 2, "INVALID"),
            (b' ' * (MAX_INPUT_BYTES + 1), 3, "LIMIT"),
        ]:
            result = cli("verify", payload=raw)
            self.assertEqual(result.returncode, status)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(json.loads(result.stderr)["error"], label)

    def test_commands_still_available(self):
        result = cli("--help")
        self.assertEqual(result.returncode, 0)
        for cmd in ("build", "query", "compare", "verify"):
            self.assertIn(cmd, result.stdout.decode("utf-8"))


@unittest.skipUnless(
    all(find_spec(pkg) for pkg in ("httpx", "fastapi", "multipart")),
    "HTTP tests require FastAPI, python-multipart and httpx",
)
class VerificationAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from web import server

        self.server = server
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://local")
        self.addAsyncCleanup(self.client.aclose)

    async def test_lab_page_and_samples(self):
        with patch.object(self.server, "get_engine", side_effect=AssertionError("unexpected retrieval")):
            index = await self.client.get("/")
            self.assertIn('href="/lab"', index.text)
            lab = await self.client.get("/lab")
            self.assertEqual(lab.status_code, 200)
            self.assertIn('type="file"', lab.text)
            for resource in ("lab.js", "lab-search.js", "lab-read.js", "lab.css"):
                self.assertIn(resource, lab.text)
                self.assertEqual((await self.client.get("/static/" + resource)).status_code, 200)
            for name in ("room", "conflict", "partial", "amount", "bundles"):
                sample = await self.client.get("/api/lab/examples/" + name)
                self.assertEqual(sample.content, (EXAMPLES / f"{name}.json").read_bytes())
            for other in ("sources", "room.json", "other"):
                response = await self.client.get("/api/lab/examples/" + other)
                self.assertEqual(response.status_code, 404)

    async def test_verify_without_index_or_model(self):
        with patch.object(self.server, "get_engine", side_effect=AssertionError("unexpected retrieval")):
            for name in ("conflict", "partial", "room", "bundles", "amount"):
                raw = (EXAMPLES / f"{name}.json").read_bytes()
                res = await self.client.post("/api/verify", content=raw,
                                             headers={"Content-Type": "application/json; charset=utf-8"})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json(), verify_json(raw))

    async def test_errors(self):
        for raw, code, label in [
            (b'{"a":0,"a":1}', 422, "INVALID"),
            (b'{"a":1.0}', 422, "INVALID"),
            (b'\xff', 422, "INVALID"),
            (b'x' * (MAX_INPUT_BYTES + 1), 413, "LIMIT"),
        ]:
            res = await self.client.post("/api/verify", content=raw, headers={"Content-Type": "application/json"})
            self.assertEqual(res.status_code, code)
            self.assertEqual(res.json()["detail"]["error"], label)
        res = await self.client.post("/api/verify", content=b"{}")
        self.assertEqual(res.status_code, 415)

    async def test_unindexed_service(self):
        with TemporaryDirectory() as tmp, patch.object(self.server, "INDEX_DIR", tmp), \
                patch.object(self.server, "_engine", None):
            health = (await self.client.get("/api/health")).json()
            self.assertEqual(health["status"], "verification_only")
            self.assertFalse(health["models_loaded"])
            search = await self.client.get("/api/search", params={"q": "合同"})
            self.assertEqual(search.status_code, 503)
            self.assertEqual((await self.client.get("/api/benchmark")).status_code, 200)

import stat
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.auth import PasswordStore
from server.main import create_app

LAN = {"base_url": "http://192.168.1.5:8710", "client": ("192.168.1.9", 5000)}


class LocalModeTests(unittest.TestCase):
    def test_only_this_computer(self):
        app = create_app()
        local = TestClient(app, base_url="http://localhost:8710", client=("127.0.0.1", 5000))
        self.assertEqual(local.get("/").status_code, 200)
        self.assertEqual(local.get("/", headers={"Host": "evil.test"}).status_code, 403)
        self.assertEqual(TestClient(app, **LAN).get("/").status_code, 403)


class LanModeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = PasswordStore(Path(folder.name) / "private" / "password.json")
        self.store.save("test-only-password")
        self.app = create_app(self.store)

    def test_password_file_is_private_and_hashed(self):
        self.assertEqual(stat.S_IMODE(self.store.path.stat().st_mode), 0o600)
        self.assertNotIn("test-only-password", self.store.path.read_text())

    def test_everything_needs_the_password(self):
        client = TestClient(self.app, follow_redirects=False, **LAN)
        self.assertEqual(client.get("/").headers["location"], "/login")
        for path in ("/api/search?q=a", "/stream/aqz-KE-bpKQ/master.m3u8", "/stream/aqz-KE-bpKQ/140/1.m4s", "/static/app.js"):
            self.assertEqual(client.get(path).status_code, 401, path)
        self.assertEqual(client.post("/api/login", json={"password": "wrong"}).status_code, 401)
        response = client.post("/api/login", json={"password": "test-only-password"})
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(client.get("/").status_code, 200)

    def test_this_computer_also_needs_it(self):
        client = TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 1), follow_redirects=False)
        self.assertEqual(client.get("/").status_code, 303)

    def test_guessing_is_limited(self):
        client = TestClient(self.app, **LAN)
        codes = [client.post("/api/login", json={"password": "x"}).status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        self.assertEqual(client.post("/api/login", json={"password": "test-only-password"}).status_code, 429)

    def test_internet_addresses_are_rejected(self):
        client = TestClient(self.app, base_url="http://192.168.1.5", client=("8.8.8.8", 1))
        self.assertEqual(client.get("/login").status_code, 403)
        client = TestClient(self.app, base_url="http://my-tunnel.example", client=("127.0.0.1", 1))
        self.assertEqual(client.get("/login").status_code, 403)

import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from unittest.mock import patch

from qsticky.config import Settings

def check_settings():
    with TemporaryDirectory() as tmp, patch.dict(os.environ, clear=True):
        Path(tmp, "qbittorrent_pass").write_text("file-password")
        assert Settings(_secrets_dir=tmp).qbittorrent_pass == "file-password"
        os.environ["QBITTORRENT_PASS"] = "env-password"
        assert Settings(_secrets_dir=tmp).qbittorrent_pass == "env-password"


def check_port_sync(mode):
    api_key = "qbt_" + "a" * 28
    state = {"port": 42000, "writes": 0, "logins": 0}

    class Service(BaseHTTPRequestHandler):
        def reply(self, code, body=b"", cookie=None):
            self.send_response(code)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if mode == "key":
                return self.headers.get("Authorization") == f"Bearer {api_key}"
            return self.headers.get("Cookie") == "SID=local-test"

        def do_GET(self):
            if self.path == "/v1/portforward":
                if mode == "key":
                    valid = self.headers.get("X-API-Key") == "gluetun-test"
                else:
                    token = base64.b64encode(b"gluetun-user:gluetun-test").decode()
                    valid = self.headers.get("Authorization") == f"Basic {token}"
                self.reply(200 if valid else 401, b'{"port": 45000}')
            elif self.path == "/api/v2/app/preferences":
                self.reply(200 if self.authorized() else 403,
                           json.dumps({"listen_port": state["port"]}).encode())
            else:
                self.reply(404)

        def do_POST(self):
            body = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            if self.path == "/api/v2/auth/login":
                if body == {"username": ["qbit-user"], "password": ["env-password"]}:
                    state["logins"] += 1
                    self.reply(204, cookie="SID=local-test; Path=/")
                else:
                    self.reply(401)
            elif self.path == "/api/v2/app/setPreferences" and self.authorized():
                state["port"] = json.loads(body["json"][0])["listen_port"]
                state["writes"] += 1
                self.reply(204)
            else:
                self.reply(403)

    with ThreadingHTTPServer(("localhost", 0), Service) as server, TemporaryDirectory() as tmp:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        health = Path(tmp, "health.json")
        proc = subprocess.Popen(
            [sys.executable, "-m", "qsticky"],
            env=os.environ | {
                "GLUETUN_HOST": "localhost", "GLUETUN_PORT": str(server.server_port),
                "GLUETUN_AUTH_TYPE": "apikey" if mode == "key" else "basic",
                "GLUETUN_APIKEY": "gluetun-test", "GLUETUN_USERNAME": "gluetun-user",
                "GLUETUN_PASSWORD": "gluetun-test", "QBITTORRENT_HOST": "localhost",
                "QBITTORRENT_PORT": str(server.server_port), "QBITTORRENT_USER": "qbit-user",
                "QBITTORRENT_PASS": "env-password",
                "QBITTORRENT_API_KEY": api_key if mode == "key" else "",
                "HEALTH_FILE": str(health), "CHECK_INTERVAL": "1",
            },
        )
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    report = json.loads(health.read_text())
                except (FileNotFoundError, json.JSONDecodeError):
                    time.sleep(0.05)
                    continue
                assert report["healthy"] and report["services"]["gluetun"]["port"] == 45000
                assert report["services"]["qbittorrent"]["port_synced"]
                assert report["last_port_change"]
                break
            else:
                raise AssertionError(f"qSticky failed to become healthy in {mode} mode")
            assert state == {"port": 45000, "writes": 1, "logins": int(mode == "session")}
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            try:
                assert proc.wait(timeout=5) == 0
                assert not health.exists()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                server.shutdown()


if __name__ == "__main__":
    check_settings()
    for auth_mode in ("key", "session"):
        check_port_sync(auth_mode)
        print(f"Port sync smoke passed ({auth_mode})")

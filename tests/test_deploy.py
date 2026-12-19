import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def fetch(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=3) as r:
        return r.status, r.read().decode()


def start_app(tmp_path, port, python=sys.executable, extra_env=None):
    env = {**os.environ, "API_ID": "1", "API_HASH": "x", "BOT_TOKEN": "1:x", "OWNER_ID": "9",
           "DB_PATH": str(tmp_path / "d.db"), "PORT": str(port), "PYTHONUNBUFFERED": "1", **(extra_env or {})}
    return subprocess.Popen([python, os.path.join(ROOT, "tests", "lifecycle_app.py")], cwd=str(tmp_path), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def wait_health(port, proc, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise AssertionError("process exited early:\n" + proc.stdout.read())
        try:
            return fetch(f"http://127.0.0.1:{port}/health")
        except Exception:
            time.sleep(0.2)
    raise AssertionError("health endpoint never came up")


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_health_200_for_get_and_head_and_graceful_shutdown(tmp_path, sig):
    port = free_port()
    p = start_app(tmp_path, port)
    try:
        status, body = wait_health(port, p)
        assert status == 200 and body == "OK"
        assert fetch(f"http://127.0.0.1:{port}/health", "HEAD")[0] == 200          # UptimeRobot may use HEAD
        s, root_body = fetch(f"http://127.0.0.1:{port}/")
        assert s == 200
        # health does not depend on any Like API and exposes no configuration
        for text in (body, root_body):
            for leak in ("http", "key=", "token", "api_hash", "1:x", "d.db"):
                assert leak not in text.lower(), leak
        p.send_signal(sig)
        out, _ = p.communicate(timeout=15)
        assert p.returncode == 0, out
        assert "Bot started: @fakebot" in out and "Shutting down" in out and "Stopped." in out and "FAKE bot.stop" in out
        assert "No default autolike API yet" in out                                   # clear hint, no crash
        assert "Autolike scheduler started" in out and "Autolike scheduler stopped" in out   # scheduler runs and shuts down cleanly
    finally:
        if p.poll() is None:
            p.kill()


def test_health_stays_200_even_with_no_api_configured_and_survives_restart(tmp_path):
    for _ in range(2):                                            # start, stop, start again on the same DB
        port = free_port(); p = start_app(tmp_path, port)
        try:
            assert wait_health(port, p)[0] == 200
            p.send_signal(signal.SIGTERM); out, _ = p.communicate(timeout=15)
            assert p.returncode == 0 and "Stopped." in out
        finally:
            if p.poll() is None: p.kill()


def test_missing_required_env_fails_fast_with_clear_message(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("API_ID", "BOT_TOKEN")}
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import config" % ROOT],
                       env={**env, "API_HASH": "x", "OWNER_ID": "1"}, cwd=str(tmp_path), capture_output=True, text=True)
    assert r.returncode != 0 and "Missing required environment variable" in (r.stderr + r.stdout)


def test_deployment_files_are_consistent():
    rj = json.load(open(os.path.join(ROOT, "railway.json")))
    assert rj["deploy"]["startCommand"] == "python main.py" and rj["deploy"]["healthcheckPath"] == "/health"
    assert open(os.path.join(ROOT, "Procfile")).read().strip() == "worker: python main.py"          # unchanged
    render = open(os.path.join(ROOT, "render.yaml")).read()
    assert "type: web" in render and "healthCheckPath: /health" in render
    env_sample = open(os.path.join(ROOT, ".env.sample")).read()
    for gone in ("LIKE_API_URL", "LIKE_API_KEY", "LIKE_API_TIMEOUT", "DAILY_LIMIT", "COOLDOWN_SECONDS"):
        assert gone not in env_sample and gone not in render, gone
    for gone in ("PREMIUM_EMOJI", "START_PHOTO="):
        assert gone not in env_sample, gone
    import config
    for gone in ("LIKE_API_URL", "LIKE_API_KEY", "LIKE_API_TIMEOUT", "LIKE_API_FIELDS"):
        assert not hasattr(config, gone)

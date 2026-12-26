"""Local fake Blender binary used by the connector tests.

The fake never pretends to be Blender in production: it only lets the tests
drive the real subprocess boundary (argv construction, sentinel parsing,
timeout/exit handling) without a Blender installation.  Real-Blender evidence
is tracked separately in ``docs/acceptance``.
"""

from __future__ import annotations

import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

FAKE_BLENDER = r'''
import json
import os
import sys
import time

marker = "__ACPS_BLENDER_RESULT__"
args = sys.argv[1:]
mode = os.environ.get("FAKE_BLENDER_MODE", "ok")
script = ""
if "--python" in args:
    index = args.index("--python")
    if index + 1 < len(args):
        with open(args[index + 1], encoding="utf-8") as handle:
            script = handle.read()
log_path = os.environ.get("FAKE_BLENDER_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": args, "script": script}) + "\n")
if mode == "crash":
    sys.stderr.write("fake blender crashed\n")
    sys.exit(1)
if mode == "silent":
    sys.stdout.write("fake blender produced no result\n")
    sys.exit(0)
if mode == "hang":
    time.sleep(30)
    sys.exit(0)
payload = {
    "ok": True,
    "stdout": "fake-blender: executed code\n",
    "error": "",
    "saved": True,
    "scene": {
        "name": "FakeScene",
        "frame_start": 1,
        "frame_end": 250,
        "frame_current": 1,
        "render_engine": "CYCLES",
        "resolution": [640, 480],
        "camera": "Camera",
    },
    "object_count": 1,
    "objects": [{"name": "Cube", "type": "MESH"}],
    "object": {"name": "Cube", "type": "MESH"},
    "image_base64": "iVBORw0KGgo=",
    "mime_type": "image/png",
    "bytes": 8,
}
sys.stdout.write(marker + json.dumps(payload) + "\n")
'''


@pytest.fixture
def blender_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Install a fake ``BLENDER_BIN`` and a private session directory."""
    binary = tmp_path / "fake-blender"
    binary.write_text(f"#!{sys.executable}\n{FAKE_BLENDER}", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    state = tmp_path / "state"
    log = tmp_path / "blender-log.jsonl"
    monkeypatch.setenv("BLENDER_BIN", str(binary))
    monkeypatch.setenv("BLENDER_SESSION_DIR", str(state))
    monkeypatch.setenv("FAKE_BLENDER_LOG", str(log))
    for name in ("BLENDER_OPEN_FILE", "FAKE_BLENDER_MODE", "BLENDER_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    return SimpleNamespace(binary=binary, state=state, log=log)


@pytest.fixture
def no_blender(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point BLENDER_BIN at a path that cannot exist."""
    monkeypatch.setenv("BLENDER_BIN", "/nonexistent/acps-connector-blender-bin")

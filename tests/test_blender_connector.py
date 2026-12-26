"""Behavioral tests for the ACPs-native ChatDev Blender connector.

All tests exercise the public connector surface (``CONNECTOR.capabilities`` /
``CONNECTOR.invoke``) with a fake local Blender subprocess.  No test claims a
real Blender run.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

import acps_connector_blender as connector_module
from acps_connector_blender import (
    CONNECTOR,
    ConnectorError,
    ConnectorInputError,
    ConnectorUnavailableError,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((REPO_ROOT / "acps-connector.json").read_text(encoding="utf-8"))
CAPABILITY_IDS = {item["id"] for item in MANIFEST["capabilities"]}
EXECUTE = "chatdev.blender.execute_blender_code"
SCENE = "chatdev.blender.get_scene_info"
OBJECT = "chatdev.blender.get_object_info"
SHOT = "chatdev.blender.get_viewport_screenshot"


def _log_entries(blender_env) -> list[dict]:
    if not blender_env.log.exists():
        return []
    return [
        json.loads(line)
        for line in blender_env.log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_manifest_and_connector_capabilities_are_identical():
    declared = CONNECTOR.capabilities()
    assert declared == MANIFEST["capabilities"]
    assert {item["id"] for item in declared} == {
        EXECUTE,
        SCENE,
        OBJECT,
        SHOT,
    }
    for item in declared:
        assert item["id"].startswith("chatdev.blender.")
        assert len(item["allowed_purposes"]) >= 2
        assert item["input_schema"]["type"] == "object"
    assert MANIFEST["connector_id"] == "chatdev.blender"
    assert MANIFEST["entrypoint"] == "acps_connector_blender:CONNECTOR"
    assert set(MANIFEST) == {
        "schema",
        "api_version",
        "connector_id",
        "version",
        "entrypoint",
        "provider_aic",
        "capabilities",
    }


def test_capabilities_returns_a_defensive_copy():
    first = CONNECTOR.capabilities()
    first[0]["id"] = "mutated"
    assert CONNECTOR.capabilities()[0]["id"] == EXECUTE


def test_execute_blender_code_runs_the_configured_blender(blender_env):
    result = CONNECTOR.invoke(EXECUTE, {"code": "import bpy\nprint('hello from cube')"})
    assert result["ok"] is True
    assert "fake-blender: executed code" in result["stdout"]
    assert result["saved"] is True

    entries = _log_entries(blender_env)
    assert len(entries) == 1
    argv = entries[0]["argv"]
    assert "--background" in argv
    assert "--factory-startup" in argv
    assert "--disable-autoexec" in argv
    assert "--python" in argv
    # The user's code is embedded in the script handed to Blender.
    assert "import bpy" in entries[0]["script"]
    assert "hello from cube" in entries[0]["script"]
    # The temporary script is removed after the run.
    assert not list(blender_env.state.glob("script-*.py"))


def test_get_scene_info_returns_the_parsed_scene_payload(blender_env):
    result = CONNECTOR.invoke(SCENE, {})
    assert result["ok"] is True
    assert result["scene"]["name"] == "FakeScene"
    assert result["object_count"] == 1
    assert result["objects"][0]["name"] == "Cube"


def test_get_object_info_embeds_the_requested_object_name(blender_env):
    result = CONNECTOR.invoke(OBJECT, {"object_name": "Cube"})
    assert result["ok"] is True
    assert result["object"]["name"] == "Cube"
    assert "Cube" in _log_entries(blender_env)[0]["script"]


def test_screenshot_builds_a_png_payload_and_passes_render_dimensions(blender_env):
    result = CONNECTOR.invoke(SHOT, {"width": 320, "height": 240, "samples": 4})
    assert result["ok"] is True
    assert result["mime_type"] == "image/png"
    assert base64.b64decode(result["image_base64"]).startswith(b"\x89PNG")
    script = _log_entries(blender_env)[0]["script"]
    assert "WIDTH = 320" in script
    assert "HEIGHT = 240" in script
    assert "SAMPLES = 4" in script
    assert not list(blender_env.state.glob("preview-*.png"))


def test_missing_blender_binary_is_capability_unavailable(no_blender):
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        CONNECTOR.invoke(SCENE, {})
    assert excinfo.value.code == "CAPABILITY_UNAVAILABLE"
    assert str(excinfo.value).startswith("CAPABILITY_UNAVAILABLE:")
    assert "BLENDER_BIN" in str(excinfo.value)


def test_blender_exit_without_result_is_a_connector_error(blender_env, monkeypatch):
    monkeypatch.setenv("FAKE_BLENDER_MODE", "crash")
    with pytest.raises(ConnectorError) as excinfo:
        CONNECTOR.invoke(EXECUTE, {"code": "print('x')"})
    assert not isinstance(excinfo.value, ConnectorUnavailableError)
    assert "exit 1" in str(excinfo.value)


def test_blender_timeout_is_capability_unavailable(blender_env, monkeypatch):
    monkeypatch.setenv("FAKE_BLENDER_MODE", "hang")
    monkeypatch.setenv("BLENDER_TIMEOUT_SECONDS", "0.4")
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        CONNECTOR.invoke(SCENE, {})
    assert "did not finish" in str(excinfo.value)


@pytest.mark.parametrize(
    ("capability_id", "payload"),
    [
        (EXECUTE, {}),
        (EXECUTE, {"code": ""}),
        (EXECUTE, {"code": 42}),
        (EXECUTE, {"code": "print(1)", "unexpected": True}),
        (SCENE, {"unexpected": True}),
        (OBJECT, {}),
        (OBJECT, {"object_name": ""}),
        (OBJECT, {"object_name": "x" * 257}),
        (OBJECT, {"object_name": 7}),
        (SHOT, {"width": 10}),
        (SHOT, {"width": 640, "height": True}),
        (SHOT, {"samples": 0}),
        (SHOT, {"height": 5000}),
        (SHOT, {"unexpected": 1}),
    ],
)
def test_input_validation_rejects_bad_payloads(capability_id, payload, no_blender):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke(capability_id, payload)


def test_non_object_payload_and_unknown_capability_are_rejected(no_blender):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke(SCENE, [])
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke("chatdev.blender.not_a_capability", {})


def test_timeout_env_must_be_a_positive_number(blender_env, monkeypatch):
    monkeypatch.setenv("BLENDER_TIMEOUT_SECONDS", "soon")
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        CONNECTOR.invoke(SCENE, {})
    assert "BLENDER_TIMEOUT_SECONDS" in str(excinfo.value)


def test_missing_initial_blend_file_is_reported(blender_env, monkeypatch):
    monkeypatch.setenv("BLENDER_OPEN_FILE", str(blender_env.state / "nope.blend"))
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        CONNECTOR.invoke(SCENE, {})
    assert "BLENDER_OPEN_FILE" in str(excinfo.value)


def test_module_exposes_the_connector_object_and_error_hierarchy():
    assert connector_module.CONNECTOR is CONNECTOR
    assert issubclass(ConnectorUnavailableError, ConnectorError)
    assert issubclass(ConnectorInputError, ConnectorError)
    assert issubclass(ConnectorInputError, ValueError)
    assert sys.modules[__name__] is not None

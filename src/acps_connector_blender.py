"""ACPs-native connector: ChatDev's Blender scene authoring capability.

A direct ACPs-native rewrite of the four Blender tools the five ChatDev
Blender templates used: ``execute_blender_code``, ``get_scene_info``,
``get_object_info`` and ``get_viewport_screenshot``.  The connector drives a
real local Blender binary (``BLENDER_BIN``, default ``blender``) in background
mode.  The shared runtime imports this module in-process and calls
``CONNECTOR.invoke``; there is no protocol server, SDK, port or subprocess
daemon of its own.

Security boundary: the connector is for a local, operator-controlled Blender.
``execute_blender_code`` runs arbitrary bpy Python with the privileges of the
runtime user.  Blender is started with ``--factory-startup`` and
``--disable-autoexec``; callers must still treat the capability as code
execution and never expose it to untrusted input.

Session model: every invocation runs ``blender --background`` against a
``session.blend`` inside ``BLENDER_SESSION_DIR``.  ``execute_blender_code``
saves the scene back to that file, so later calls see the same scene.  Read
only calls never write the session file.  ``get_viewport_screenshot`` is a
headless Cycles CPU preview render of the active camera, not a GUI viewport
grab.

Environment (read on each invocation, never accepted as payload fields):

* ``BLENDER_BIN`` - Blender executable (default ``blender`` on ``PATH``).
* ``BLENDER_SESSION_DIR`` - where ``session.blend`` lives (default
  ``<tempdir>/acps-connector-blender``).
* ``BLENDER_OPEN_FILE`` - optional ``.blend`` opened on the first call before
  a session file exists.
* ``BLENDER_TIMEOUT_SECONDS`` - per-invocation timeout, default 120.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

CONNECTOR_ID = "chatdev.blender"
VERSION = "0.1.0"

EXECUTE_CAPABILITY = "chatdev.blender.execute_blender_code"
SCENE_CAPABILITY = "chatdev.blender.get_scene_info"
OBJECT_CAPABILITY = "chatdev.blender.get_object_info"
SCREENSHOT_CAPABILITY = "chatdev.blender.get_viewport_screenshot"

RESULT_MARKER = "__ACPS_BLENDER_RESULT__"
DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_TIMEOUT_SECONDS = 3600.0
MAX_CODE_CHARS = 200_000

_PURPOSES = ["tool-invocation", "scene-authoring"]

CAPABILITIES: list[dict[str, Any]] = [
    {
        "id": EXECUTE_CAPABILITY,
        "title": "执行 Blender Python 代码",
        "description": (
            "在本地受控 Blender（background 模式）会话中执行 bpy Python 代码，返回 stdout 与执行错误；"
            "场景保存到会话文件供后续调用沿用。代码拥有本机权限，仅限本地受控环境。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "minLength": 1,
                    "description": "要执行的 bpy Python 代码；最多 200000 字符，拥有 Blender 进程的本机权限",
                }
            },
            "required": ["code"],
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "sensitive_personal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": SCENE_CAPABILITY,
        "title": "读取 Blender 场景摘要",
        "description": (
            "读取当前受控 Blender 会话的场景摘要：场景名、对象列表（名称/类型/位置/尺寸/材质）、"
            "材质与集合名称、帧范围和渲染引擎。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": OBJECT_CAPABILITY,
        "title": "读取 Blender 对象详情",
        "description": (
            "按对象名读取当前受控 Blender 会话中单个对象的位置、旋转、缩放、尺寸、父对象、子对象、"
            "材质、修改器与网格统计。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "object_name": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 256,
                    "description": "bpy.data.objects 中的对象名",
                }
            },
            "required": ["object_name"],
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": SCREENSHOT_CAPABILITY,
        "title": "Blender 预览截图",
        "description": (
            "无界面环境下以当前活动相机对场景做一次 Cycles CPU 预览渲染，返回 PNG 的 base64、"
            "宽高与字节数；没有活动相机时返回 ok=false。它不是 GUI 视口抓屏。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "width": {
                    "type": "integer",
                    "minimum": 160,
                    "maximum": 1920,
                    "default": 640,
                    "description": "输出宽度（像素）",
                },
                "height": {
                    "type": "integer",
                    "minimum": 120,
                    "maximum": 1080,
                    "default": 480,
                    "description": "输出高度（像素）",
                },
                "samples": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 64,
                    "default": 8,
                    "description": "Cycles 采样数",
                },
            },
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 7,
    },
]

_CAPABILITY_IDS = frozenset(item["id"] for item in CAPABILITIES)


class ConnectorError(RuntimeError):
    """A Blender call could not complete; the runtime records it and fails closed."""


class ConnectorInputError(ConnectorError, ValueError):
    """The payload or capability id violates the declared contract."""


class ConnectorUnavailableError(ConnectorError):
    """Required local environment (binary, writable session dir) is missing."""

    code = "CAPABILITY_UNAVAILABLE"

    def __init__(self, message: str) -> None:
        super().__init__(f"CAPABILITY_UNAVAILABLE: {message}")


# ---------------------------------------------------------------------------
# Environment and subprocess seam
# ---------------------------------------------------------------------------


def _tail(text: str, limit: int = 2000) -> str:
    return text.strip()[-limit:]


def _blender_bin() -> str:
    configured = os.environ.get("BLENDER_BIN", "").strip() or "blender"
    resolved = shutil.which(configured)
    if resolved is None:
        raise ConnectorUnavailableError(
            f"Blender executable {configured!r} was not found; install Blender or set BLENDER_BIN"
        )
    return resolved


def _timeout_seconds() -> float:
    raw = os.environ.get("BLENDER_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConnectorUnavailableError(
            "BLENDER_TIMEOUT_SECONDS must be a positive number"
        ) from exc
    if not 0 < value <= MAX_TIMEOUT_SECONDS:
        raise ConnectorUnavailableError(
            f"BLENDER_TIMEOUT_SECONDS must be between 0 and {MAX_TIMEOUT_SECONDS:g}"
        )
    return value


def _session_dir() -> Path:
    raw = os.environ.get("BLENDER_SESSION_DIR", "").strip()
    directory = (
        Path(raw).expanduser()
        if raw
        else Path(tempfile.gettempdir()) / "acps-connector-blender"
    )
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError as exc:
        raise ConnectorUnavailableError(
            f"Blender session directory is not writable: {directory}"
        ) from exc
    if not directory.is_dir():
        raise ConnectorUnavailableError(
            f"Blender session directory is not a directory: {directory}"
        )
    return directory


def _initial_path() -> Path | None:
    raw = os.environ.get("BLENDER_OPEN_FILE", "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ConnectorUnavailableError(f"BLENDER_OPEN_FILE does not exist: {path}")
    return path.resolve()


def _extract_result(stdout: str) -> dict[str, Any] | None:
    """Return the last sentinel payload printed by the wrapper, if any."""
    for line in reversed(stdout.splitlines()):
        if line.startswith(RESULT_MARKER):
            try:
                parsed = json.loads(line[len(RESULT_MARKER) :].strip())
            except json.JSONDecodeError:
                return None
            return parsed if isinstance(parsed, dict) else None
    return None


def _run_script(script: str) -> dict[str, Any]:
    """Run a wrapper script in a fresh background Blender process."""
    binary = _blender_bin()
    directory = _session_dir()
    timeout = _timeout_seconds()
    try:
        handle = tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            suffix=".py",
            prefix="script-",
            dir=directory,
            delete=False,
        )
    except OSError as exc:
        raise ConnectorUnavailableError(
            f"cannot write a Blender script into {directory}"
        ) from exc
    script_path = Path(handle.name)
    try:
        with handle:
            handle.write(script)
        argv = [
            binary,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "3",
            "--python",
            str(script_path),
        ]
        try:
            completed = subprocess.run(
                argv,
                cwd=str(directory),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConnectorUnavailableError(
                f"Blender did not finish within {timeout:g}s"
            ) from exc
        except OSError as exc:
            raise ConnectorUnavailableError(
                f"Blender could not be started ({type(exc).__name__})"
            ) from exc
    finally:
        script_path.unlink(missing_ok=True)

    payload = _extract_result(completed.stdout)
    if payload is None:
        detail = _tail(completed.stderr) or _tail(completed.stdout) or "no diagnostic output"
        raise ConnectorError(
            f"Blender did not return a result (exit {completed.returncode}): {detail}"
        )
    return payload


# ---------------------------------------------------------------------------
# bpy wrapper scripts
# ---------------------------------------------------------------------------


def _preamble(*, state: Path, initial: Path | None) -> str:
    return (
        "import bpy, io, json, os, sys, traceback\n"
        f"MARKER = {RESULT_MARKER!r}\n"
        f"STATE = {str(state)!r}\n"
        f"INITIAL = {str(initial) if initial is not None else ''!r}\n"
        "\n"
        "def emit(payload):\n"
        "    print(MARKER + json.dumps(payload, ensure_ascii=False, default=str))\n"
        "\n"
        "def open_scene():\n"
        "    if STATE and os.path.exists(STATE):\n"
        "        bpy.ops.wm.open_mainfile(filepath=STATE)\n"
        "    elif INITIAL and os.path.exists(INITIAL):\n"
        "        bpy.ops.wm.open_mainfile(filepath=INITIAL)\n"
        "\n"
    )


_EXECUTE_BODY = r'''
captured = io.StringIO()
ok = True
error = ""
saved = False
try:
    open_scene()
    real_stdout = sys.stdout
    sys.stdout = captured
    try:
        exec(compile(CODE, "<acps-connector-blender>", "exec"), {"__name__": "__main__", "bpy": bpy})
    finally:
        sys.stdout = real_stdout
    bpy.ops.wm.save_as_mainfile(filepath=STATE)
    saved = True
except BaseException as exc:
    ok = False
    error = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__, limit=12))
emit({"ok": ok, "stdout": captured.getvalue(), "error": error, "saved": saved})
'''

_SCENE_BODY = r'''
try:
    open_scene()
    scene = bpy.context.scene
    objects = []
    for obj in bpy.data.objects:
        loc = obj.matrix_world.translation
        objects.append({
            "name": obj.name,
            "type": obj.type,
            "location": [round(float(v), 6) for v in loc],
            "dimensions": [round(float(v), 6) for v in obj.dimensions],
            "materials": [slot.material.name for slot in obj.material_slots if slot.material],
        })
    emit({
        "ok": True,
        "scene": {
            "name": scene.name,
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
            "frame_current": scene.frame_current,
            "render_engine": scene.render.engine,
            "resolution": [scene.render.resolution_x, scene.render.resolution_y],
            "camera": scene.camera.name if scene.camera else None,
        },
        "object_count": len(objects),
        "objects": objects[:200],
        "objects_truncated": len(objects) > 200,
        "materials": [material.name for material in bpy.data.materials][:100],
        "collections": [collection.name for collection in bpy.data.collections][:100],
    })
except BaseException as exc:
    emit({"ok": False, "error": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__, limit=8))})
'''

_OBJECT_BODY = r'''
try:
    open_scene()
    obj = bpy.data.objects.get(OBJECT_NAME)
    if obj is None:
        emit({"ok": False, "error": "object not found: " + OBJECT_NAME})
    else:
        info = {
            "name": obj.name,
            "type": obj.type,
            "location": [round(float(v), 6) for v in obj.matrix_world.translation],
            "rotation_euler": [round(float(v), 6) for v in obj.rotation_euler],
            "scale": [round(float(v), 6) for v in obj.scale],
            "dimensions": [round(float(v), 6) for v in obj.dimensions],
            "parent": obj.parent.name if obj.parent else None,
            "children": [child.name for child in obj.children],
            "materials": [slot.material.name for slot in obj.material_slots if slot.material],
            "modifiers": [{"name": modifier.name, "type": modifier.type} for modifier in obj.modifiers],
        }
        if obj.type == "MESH" and obj.data is not None:
            info["vertices"] = len(obj.data.vertices)
            info["polygons"] = len(obj.data.polygons)
        emit({"ok": True, "object": info})
except BaseException as exc:
    emit({"ok": False, "error": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__, limit=8))})
'''

_SCREENSHOT_BODY = r'''
import base64

try:
    open_scene()
    scene = bpy.context.scene
    if scene.camera is None:
        emit({"ok": False, "error": "scene has no active camera"})
    else:
        render = scene.render
        old_engine = render.engine
        old_x = render.resolution_x
        old_y = render.resolution_y
        old_percentage = render.resolution_percentage
        old_format = render.image_settings.file_format
        old_path = render.filepath
        try:
            render.engine = "CYCLES"
            scene.cycles.samples = SAMPLES
            scene.cycles.device = "CPU"
            render.resolution_x = WIDTH
            render.resolution_y = HEIGHT
            render.resolution_percentage = 100
            render.image_settings.file_format = "PNG"
            render.filepath = PNG_PATH
            bpy.ops.render.render(write_still=True)
        finally:
            render.engine = old_engine
            render.resolution_x = old_x
            render.resolution_y = old_y
            render.resolution_percentage = old_percentage
            render.image_settings.file_format = old_format
            render.filepath = old_path
        with open(PNG_PATH, "rb") as handle:
            data = handle.read()
        emit({
            "ok": True,
            "mime_type": "image/png",
            "width": WIDTH,
            "height": HEIGHT,
            "bytes": len(data),
            "engine": "CYCLES",
            "image_base64": base64.b64encode(data).decode("ascii"),
        })
except BaseException as exc:
    emit({"ok": False, "error": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__, limit=8))})
'''


# ---------------------------------------------------------------------------
# Payload validation
# ---------------------------------------------------------------------------


def _reject_unknown(payload: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ConnectorInputError(f"unknown field(s): {', '.join(unknown)}")


def _bounded_int(
    payload: dict[str, Any], name: str, default: int, low: int, high: int
) -> int:
    value = payload.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectorInputError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ConnectorInputError(f"{name} must be between {low} and {high}")
    return value


def _validate_payload(capability_id: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConnectorInputError("payload must be a JSON object")
    if capability_id == EXECUTE_CAPABILITY:
        _reject_unknown(payload, {"code"})
        code = payload.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ConnectorInputError("code must be a non-empty string")
        if len(code) > MAX_CODE_CHARS:
            raise ConnectorInputError(f"code exceeds {MAX_CODE_CHARS} characters")
        return {"code": code}
    if capability_id == OBJECT_CAPABILITY:
        _reject_unknown(payload, {"object_name"})
        name = payload.get("object_name")
        if not isinstance(name, str) or not name.strip():
            raise ConnectorInputError("object_name must be a non-empty string")
        if len(name) > 256:
            raise ConnectorInputError("object_name exceeds 256 characters")
        return {"object_name": name}
    if capability_id == SCREENSHOT_CAPABILITY:
        _reject_unknown(payload, {"width", "height", "samples"})
        return {
            "width": _bounded_int(payload, "width", 640, 160, 1920),
            "height": _bounded_int(payload, "height", 480, 120, 1080),
            "samples": _bounded_int(payload, "samples", 8, 1, 64),
        }
    if capability_id == SCENE_CAPABILITY:
        _reject_unknown(payload, set())
        return {}
    raise ConnectorInputError(f"unknown capability: {capability_id!r}")


class Connector:
    """The ACPs connector object referenced by the manifest entrypoint."""

    connector_id = CONNECTOR_ID
    version = VERSION

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def capabilities(self) -> list[dict[str, Any]]:
        """Return a defensive copy of the declared capabilities."""
        return copy.deepcopy(CAPABILITIES)

    def invoke(self, capability_id: str, payload: dict) -> dict[str, Any]:
        """Run one Blender operation against the local controlled session."""
        if capability_id not in _CAPABILITY_IDS:
            raise ConnectorInputError(f"unknown capability: {capability_id!r}")
        with self._lock:
            args = _validate_payload(capability_id, payload)
            state_dir = _session_dir()
            state = state_dir / "session.blend"
            initial = _initial_path()
            if capability_id == EXECUTE_CAPABILITY:
                script = (
                    _preamble(state=state, initial=initial)
                    + f"CODE = {args['code']!r}\n"
                    + _EXECUTE_BODY
                )
                return _run_script(script)
            if capability_id == SCENE_CAPABILITY:
                return _run_script(_preamble(state=state, initial=initial) + _SCENE_BODY)
            if capability_id == OBJECT_CAPABILITY:
                script = (
                    _preamble(state=state, initial=initial)
                    + f"OBJECT_NAME = {args['object_name']!r}\n"
                    + _OBJECT_BODY
                )
                return _run_script(script)
            # SCREENSHOT_CAPABILITY
            png_path = state_dir / f"preview-{uuid.uuid4().hex}.png"
            script = (
                _preamble(state=state, initial=initial)
                + f"WIDTH = {args['width']}\n"
                + f"HEIGHT = {args['height']}\n"
                + f"SAMPLES = {args['samples']}\n"
                + f"PNG_PATH = {str(png_path)!r}\n"
                + _SCREENSHOT_BODY
            )
            try:
                return _run_script(script)
            finally:
                png_path.unlink(missing_ok=True)


CONNECTOR = Connector()

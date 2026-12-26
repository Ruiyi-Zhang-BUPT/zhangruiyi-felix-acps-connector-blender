# zhangruiyi-felix-acps-connector-blender

ACPs-native connector for the five ChatDev Blender templates (`connector_id: chatdev.blender`).
It replaces the former `uvx blender-mcp` tool path with a direct, in-process
ACPs connector (`acps-r-connector/v0.2`) that drives a **real local Blender**
binary in background mode. No MCP/A2A server, SDK, endpoint or message is used.

## Capabilities

| capability id | input | result |
|---|---|---|
| `chatdev.blender.execute_blender_code` | `{"code": "<bpy python>"}` | `{"ok", "stdout", "error", "saved"}`; the scene is saved to `session.blend` for the next call |
| `chatdev.blender.get_scene_info` | `{}` | `{"ok", "scene": {...}, "objects": [...], "object_count", "materials", "collections"}` |
| `chatdev.blender.get_object_info` | `{"object_name": "Cube"}` | `{"ok", "object": {...}}` or `{"ok": false, "error": "object not found: ..."}` |
| `chatdev.blender.get_viewport_screenshot` | `{"width"?: 640, "height"?: 480, "samples"?: 8}` | `{"ok", "mime_type": "image/png", "image_base64", "width", "height", "bytes"}`; a headless Cycles CPU preview render from the active camera |

Every capability declares `allowed_purposes: ["tool-invocation", "scene-authoring"]`
and `allow_raw_sensitive: false`; per-capability data classes and retention are
in `acps-connector.json`. `get_viewport_screenshot` is a render of the scene
camera, **not** a GUI viewport grab, because the connector runs Blender without
a UI.

## Install and register

Requires Python 3.12+ and a local Blender installation (tested against Blender's
CLI contract, not against an installed binary on the authoring machine; see
"Real-dependency status").

```sh
python -m pip install -e .
# Shared runtime loads the manifest by absolute path:
export ACPS_CONNECTOR_SPECS=/abs/path/to/zhangruiyi-felix-acps-connector-blender/acps-connector.json
```

The manifest entrypoint is `acps_connector_blender:CONNECTOR` (exported by
`src/acps_connector_blender.py`). The shared runtime validates the manifest,
imports the object, and compares `CONNECTOR.capabilities()` with the manifest
capabilities; any mismatch fails closed at runtime start.

## Environment

Read on every invocation; never accepted as payload fields:

| variable | default | meaning |
|---|---|---|
| `BLENDER_BIN` | `blender` | Blender executable (path or command on `PATH`) |
| `BLENDER_SESSION_DIR` | `<tempdir>/acps-connector-blender` | holds the persistent `session.blend` |
| `BLENDER_OPEN_FILE` | unset | optional `.blend` opened before the first saved session exists |
| `BLENDER_TIMEOUT_SECONDS` | `120` | per-invocation timeout (0, 3600] |

Blender is started as

```
blender --background --factory-startup --disable-autoexec --python-exit-code 3 --python <wrapper-script>
```

Each call opens `session.blend` (if present), runs the generated bpy wrapper,
and a successful `execute_blender_code` saves the scene back. Read-only calls
never write the session file. The wrapper prints one `__ACPS_BLENDER_RESULT__`
JSON line that the connector parses; the temporary wrapper is deleted.

## Error semantics

* `ConnectorUnavailableError` (message starts with `CAPABILITY_UNAVAILABLE:`) when
  Blender is missing, the session directory is unusable, the initial file is
  missing, configuration is invalid, or Blender times out. The runtime records
  an error audit and returns `CAPABILITY_UNAVAILABLE`, never a fake success.
* `ConnectorInputError` for unknown capability ids, non-object payloads, unknown
  fields and out-of-range values.
* `ConnectorError` when Blender exits without producing the result sentinel
  (crash / no diagnostic output).
* A Python exception inside the user's `code` is a **tool-level** result
  `{"ok": false, "error": "<traceback>", "stdout": "..."}` - the tool ran and
  honestly reported the failure.
* `{"ok": false, "error": "scene has no active camera"}` when a screenshot is
  requested without an active camera.

## Security boundary

`execute_blender_code` runs arbitrary Python with the privileges of the runtime
user. Blender is started with `--factory-startup` and `--disable-autoexec`, but
this is **not** a sandbox: only expose the capability to trusted local operators
and never to untrusted input. `max_data_class` for code execution is
`sensitive_personal`; scene reads are `internal`.

## Tests

```sh
PYTHONPATH=src python -m pytest                 # 27 connector tests
PYTHONPATH=src:<acps-refactored>/src python -m pytest   # + shared loader contract test
```

The suite drives the real subprocess boundary with a fake `BLENDER_BIN`
(`tests/conftest.py`); it never launches Blender. See `docs/evidence/` for the
red/green logs and `docs/acceptance/README.md` for the real-dependency gap.

## Documentation

* `docs/research.md` - primary sources and findings
* `docs/spec.md` - specification (to-spec template)
* `docs/tickets/` - vertical-slice tickets
* `docs/acceptance/README.md` - G4 evidence status and commands

## License

Apache-2.0. See `LICENSE`.

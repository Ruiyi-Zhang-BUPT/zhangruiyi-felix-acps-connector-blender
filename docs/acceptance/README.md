# Acceptance and G4 evidence status - chatdev.blender

Date: 2026-12-26. This file is deliberately explicit about the boundary between
contract/fixture tests and real provider calls.

## Pin

- connector_id: `chatdev.blender`, version `0.1.0`
- manifest: `acps-connector.json`
- capabilities: `chatdev.blender.execute_blender_code`, `chatdev.blender.get_scene_info`,
  `chatdev.blender.get_object_info`, `chatdev.blender.get_viewport_screenshot`
- manifest sha256: `45b10ff164f70622f9690a85b341f4f6f4b1be53dfd991c268a5d1e8ae21decc`
  (computed before any later manifest edit; re-check with `shasum -a 256 acps-connector.json`)
- git commit: recorded in the final hand-off message and `git log -1`.

## Verified locally

Command:

```sh
PYTHONPATH=src:<zhangruiyi-felix-acps-program>/acps-refactored/src \
  <acps-refactored>/.venv/bin/python -m pytest -o addopts= -q
```

Result: `28 passed` (27 connector tests + 1 shared-loader contract test).
See `docs/evidence/red.txt` and `docs/evidence/green.txt`.

What this proves:

- the manifest loads via `acps_refactored.native_runtime.connector_contract.load_manifests`;
- `capabilities()` equals the manifest, so the shared loader accepts the connector;
- the real `subprocess.run` boundary is wired correctly (argv, wrapper script, sentinel);
- missing binary -> `ConnectorUnavailableError`; timeout -> unavailable; crash -> error;
- input validation and unknown-capability handling.

## NOT verified: real Blender call

Local probe on 2026-12-26:

```sh
command -v blender              # (empty)
ls -d /Applications/Blender*.app # (no match)
```

Blender is **not installed** on this host. The tests use a fake `BLENDER_BIN`
that emits the sentinel; they never claim to be a Blender run. Therefore the
G4 status for real external calls is: **unverified gap (no Blender)**. Do not
mark G4 "real call passed" from this evidence.

To close the gap on a machine with Blender:

```sh
export BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender  # or `blender` on PATH
export BLENDER_SESSION_DIR=/tmp/acps-blender-session
# load the manifest via ACPS_CONNECTOR_SPECS and invoke through the shared runtime:
#   chatdev.blender.get_scene_info {}
#   chatdev.blender.execute_blender_code {"code": "bpy.ops.mesh.primitive_cube_add()"}
#   chatdev.blender.get_viewport_screenshot {"width": 320, "height": 240, "samples": 4}
```

Record the actual stdout/result and the manifest sha of the tested commit then.

## Notes

- `get_viewport_screenshot` is a headless Cycles preview render, not a GUI
  viewport screenshot (documented in README/spec).
- `execute_blender_code` is arbitrary local code execution; there is no sandbox.

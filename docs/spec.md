# Spec: chatdev.blender - ACPs-native ChatDev Blender connector

Status: implemented (v0.1.0). Source of truth for the contract is
`external-connector-contract.md` (G1) plus the user rulings R-04/R-05.

## Problem Statement

ChatDev's five Blender templates reach Blender only through the old
`uvx blender-mcp` tool path. The programme requires every MCP-only capability
to be rewritten as an ACPs-native connector in its own repository, loaded by
the shared ACPs-R v0.2 runtime. Without that, the templates cannot run under
the ACPs governance chain (identity, consent, purpose, data class, audit) and
no one can execute or inspect a Blender scene through a native capability.

## Solution

A standalone Python connector repository that declares the fixed
`chatdev.blender` capabilities in `acps-connector.json` and exports a
`CONNECTOR` object with `capabilities()` and `invoke(capability_id, payload)`.
It drives a real local Blender binary in background mode. When Blender or its
configuration is missing, it raises a fail-closed `CAPABILITY_UNAVAILABLE`
error instead of pretending to succeed.

## User Stories

1. As a ChatDev operator, I want to run bpy code through `chatdev.blender.execute_blender_code`, so that the Blender templates can build scenes after the old tool path is removed.
2. As a ChatDev operator, I want the scene built by one code call to still exist on the next call, so that a multi-step modelling workflow (build, adjust, review) works without a long-lived GUI Blender.
3. As a ChatDev reviewer, I want `chatdev.blender.get_scene_info` to return object names, types, positions, dimensions, materials and frame/render facts, so that the reviewer can judge a scene without opening Blender's UI.
4. As a ChatDev reviewer, I want `chatdev.blender.get_object_info` for one named object, so that I can inspect the parent/children, modifiers, materials and mesh counts of a specific object.
5. As a ChatDev reviewer, I want `chatdev.blender.get_viewport_screenshot` to return a PNG preview rendered from the active camera, so that the visual review step has image data to look at.
6. As a reviewer, I want the screenshot capability to say clearly that it is a headless render and not a GUI viewport capture, so that I do not misinterpret its semantics.
7. As the ACPs runtime, I want `capabilities()` to be exactly the manifest capabilities, so that the loader's strict comparison passes and the capability registry can merge them with `origin = chatdev.blender`.
8. As a policy author, I want every capability to declare at least two allowed purposes (`tool-invocation`, `scene-authoring`), a data class ceiling and no raw-sensitive allowance, so that purpose mismatch and data-class policy can be exercised.
9. As a security reviewer, I want `execute_blender_code` to be documented as arbitrary local code execution, started with `--factory-startup --disable-autoexec`, so that no one mistakes the connector for a sandbox.
10. As the ACPs runtime, I want missing Blender, invalid timeout settings, an unusable session directory or a missing initial file to raise a `CAPABILITY_UNAVAILABLE`-coded error, so that invocation fails closed and is audited as an error.
11. As an operator, I want a timeout around each Blender process so that a hung Blender cannot block the runtime forever.
12. As an operator, I want a failed Python snippet to come back as an `ok: false` result with the traceback and stdout, so that I can fix the code without confusing it with an unavailable provider.
13. As a tester, I want the real subprocess boundary exercised with a fake Blender binary (argv, sentinel parsing, non-zero exit, timeout), so that the connector logic is tested on CI without Blender installed.
14. As the shared runtime, I want the manifest to load through `acps_refactored.native_runtime.connector_contract.load_manifests` with provider AIC validation under the default salt, so that the deployment pin is verifiable.
15. As an auditor, I want the repository to state whether a real Blender call happened, so that fixture-only evidence is never reported as G4 completion.

## Implementation Decisions

- `acps-connector.json` uses `schema = acps-r-connector/v0.2`, `api_version = acps-r-connector-api/v0.2`, `connector_id = chatdev.blender`, `version = 0.1.0`, `entrypoint = acps_connector_blender:CONNECTOR`, and the shared demo-valid agent AIC as `provider_aic`.
- Four capabilities: `chatdev.blender.execute_blender_code`, `chatdev.blender.get_scene_info`, `chatdev.blender.get_object_info`, `chatdev.blender.get_viewport_screenshot`. Every id is prefixed with the connector id. Every capability has `allowed_purposes = [tool-invocation, scene-authoring]`.
- Data classes: code execution is `sensitive_personal` (arbitrary local execution may touch personal data); scene and object reads are `internal`; screenshot is `internal`. `allow_raw_sensitive` is `false` everywhere. Retention is 30 days, screenshot 7 days.
- The entrypoint is a single top-level module `src/acps_connector_blender.py`, matching the sibling connector layout; no package directory is needed.
- Errors: `ConnectorUnavailableError` (code `CAPABILITY_UNAVAILABLE`, message prefixed `CAPABILITY_UNAVAILABLE:`) for environment/dependency failures; `ConnectorInputError` (also a `ValueError`) for payload/capability-id violations; `ConnectorError` for a Blender process that produced no result.
- Configuration is read from the environment on each invoke, never from payload fields: `BLENDER_BIN`, `BLENDER_SESSION_DIR`, `BLENDER_OPEN_FILE`, `BLENDER_TIMEOUT_SECONDS`.
- Each call runs `blender --background --factory-startup --disable-autoexec --python-exit-code 3 --python <temporary wrapper>`. The wrapper opens `session.blend` (or `BLENDER_OPEN_FILE` the first time), executes the requested operation, and prints one sentinel JSON line; `execute_blender_code` saves the scene back to `session.blend` only on success.
- `get_viewport_screenshot` temporarily switches the render engine to Cycles CPU with the requested low sample count and restores the previous render settings in a `finally`; it never saves the session. A missing active camera is a tool-level `ok: false`.
- A lock serialises invocations inside the connector object because the session file is shared state.
- No MCP/A2A server, transport, SDK or configuration is present; the module only uses the Python standard library.

## Testing Decisions

- Public seam: `CONNECTOR.capabilities()` and `CONNECTOR.invoke(capability_id, payload)` plus the manifest file; one shared-runtime loader test.
- The subprocess seam is faked with a local executable `BLENDER_BIN` (a Python script) that records argv and the wrapper script and prints the sentinel. This exercises argv construction, the embedded user code, sentinel parsing, non-zero exit, and timeout.
- Tests assert: manifest/capabilities equality; defensive copy; all four operations through the fake binary; input validation (missing/unknown fields, wrong types, out-of-range dimensions, unknown capability); missing binary, bad timeout env, missing initial file -> `ConnectorUnavailableError`; crash without sentinel -> `ConnectorError`.
- TDD evidence: `docs/evidence/red.txt` (module missing, collection error) before the implementation, `docs/evidence/green.txt` after.
- The contract test imports `acps_refactored.native_runtime.connector_contract` and skips when the shared runtime is not on `PYTHONPATH` (e.g. plain CI). Local runs include it.

## Out of Scope

- A sandbox for untrusted Python, multi-user isolation, or remote Blender hosts.
- The full current upstream tool surface (asset search, generation, rigging, video, telemetry).
- A live GUI Blender viewport screenshot or interactive session.
- MCP/A2A compatibility of any kind.
- Real-Blender acceptance on this host: Blender is not installed (tracked in `docs/acceptance/README.md`).

## Further Notes

- A real-Blender acceptance run should set `BLENDER_BIN` to a Blender 4.x binary and invoke through the shared runtime; it has not been performed on the authoring host and is not claimed as done.
- The upstream README fetched on 2026-12-26 lists an evolving tool set; the ChatDev templates' wording was the source of truth for the required semantics.

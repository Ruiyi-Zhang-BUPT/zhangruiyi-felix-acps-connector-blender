# Research: ChatDev Blender templates to an ACPs-native connector

Date: 2026-12-26. Scope: what the five ChatDev Blender templates actually used
from `blender-mcp`, which contract the replacement must satisfy, and what the
host can run today.

## Primary sources consulted

1. **G1 connector contract** (local, authoritative):
   `zhangruiyi-felix-acps-program/docs/refactor-scope/submissions/G1/external-connector-contract.md`,
   `.../G1/acps-native-architecture.md` §10, and
   `zhangruiyi-felix-acps-program/docs/refactor-scope/connector-projects.md`.
   These fix `connector_id = chatdev.blender`, the capability id prefix
   `chatdev.blender.`, the manifest fields (exactly the seven top-level fields
   and eight capability fields; extra fields fail the loader), `allowed_purposes`
   and the fail-closed rule: an exception from the connector makes the runtime
   return `CAPABILITY_UNAVAILABLE`.
2. **G1 R-04 addendum** (`submissions/G1/R04-native-rewrite-addendum.md`):
   the five Blender templates are "重写（ACPs 原生）", not delete/disable; local
   fixtures are contract tests only and do not count as G4 real-call evidence.
3. **ChatDev templates** in `repos/ChatDev/yaml_instance/`:
   `blender_3d_builder_simple.yaml`, `blender_3d_builder_hub.yaml`,
   `blender_3d_builder_hub_auto_human.yaml`,
   `blender_scientific_illustration_image_gen.yaml`,
   `blender_scientific_illustration_with_human.yaml`.
   Each configures `tooling: [{type: mcp_local, config: {command: uvx, args: [blender-mcp]}}]`.
   Their prompts name `get_scene_info`, `get_viewport_screenshot`, require
   calling tools "to execute code", and talk about checking the viewport.
4. **Upstream blender-mcp README** (primary upstream documentation, fetched
   2026-12-26):
   <https://raw.githubusercontent.com/ahujasid/blender-mcp/main/README.md>.
   It documents `execute_blender_code` ("Run Python in your live Blender"),
   `get_scene_info`, its socket/addon architecture, and warns that
   `execute_blender_code` runs arbitrary Python without authentication. It also
   notes that the tool list has changed over time (the current README lists
   `look`, `search_assets`, ... while the ChatDev templates still refer to the
   older `get_viewport_screenshot` name).
5. **Blender command-line arguments**:
   <https://docs.blender.org/manual/en/latest/advanced/command_line/arguments.html>
   - `--background`, `--factory-startup`, `--disable-autoexec`, `--python`,
   `--python-exit-code`. These are the flags used by this connector.
6. **Local environment probe** (2026-12-26): `command -v blender` printed
   nothing and no `/Applications/Blender*.app` exists. No real Blender run is
   possible on this host.

## Findings

* The templates depend on live Blender code execution plus scene inspection and
  a visual check. The ACPs replacement therefore keeps the same three tool
  semantics: `execute_blender_code`, `get_scene_info`, `get_viewport_screenshot`,
  and adds the fine-grained `get_object_info` read.
* A same-process connector cannot use the upstream addon socket (that is the old
  protocol architecture). The native seam is Blender's own CLI:
  `subprocess` a local Blender in background mode with a generated bpy wrapper.
  No protocol server, socket protocol, or MCP/A2A client is involved.
* `--background` has no GUI viewport, so a faithful "viewport screenshot" cannot
  use `bpy.ops.screen.screenshot_area`. The connector's
  `get_viewport_screenshot` renders the active scene camera with Cycles on CPU
  (low sample count) and returns PNG bytes. This is a deliberate, documented
  semantic difference from the older GUI-viewport screenshot.
* Background Blender exits after the script; state must be persisted. Saving the
  session to a `session.blend` file gives natural cross-call state without a
  daemon. A failed code execution must not overwrite the last good session file.
* Environment probing shows Blender is not installed here, so the only executable
  evidence is the subprocess fixture plus the contract tests. This is recorded
  as a G4 gap, not as a pass.

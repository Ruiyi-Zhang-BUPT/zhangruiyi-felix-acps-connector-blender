# 02: Code execution with a saved Blender session

**What to build:** `execute_blender_code` executes caller-supplied bpy code in
the real background Blender and persists the scene to `session.blend`, so the
next invocation sees the same scene. A failing snippet is reported as an
`ok: false` tool result (traceback + stdout), not as a fake success.

**Blocked by:** 01 (scene inspection through the ACPs connector)

**Status:** done (implemented, tested)

- [x] The user's code is embedded in the generated wrapper and run with `exec(compile(...))`; stdout is captured.
- [x] Success saves `session.blend`; the wrapper opens it on the next call; read-only calls never save.
- [x] A crash without a sentinel raises `ConnectorError`; a timeout raises `CAPABILITY_UNAVAILABLE`.
- [x] Code input accepts only a non-empty string up to 200000 characters; unknown fields are rejected.
- [x] A lock serialises invocations sharing the session file.

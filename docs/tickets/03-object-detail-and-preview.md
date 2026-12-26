# 03: Object detail, preview screenshot and acceptance evidence

**What to build:** `get_object_info` returns one object's transform, hierarchy,
materials, modifiers and mesh counts; `get_viewport_screenshot` returns a PNG
rendered by Cycles CPU from the active camera. The repository ships CI,
CodeQL, docs and an honest acceptance record of what was and was not verified.

**Blocked by:** 02 (code execution with a saved Blender session)

**Status:** done (implemented, tested; real-Blender call not performed)

- [x] `get_object_info` validates `object_name` and embeds it in the read-only bpy wrapper.
- [x] `get_viewport_screenshot` validates width/height/samples, builds a PNG payload, and cleans its temporary file.
- [x] Dimensions must be 160..1920 x 120..1080 and samples 1..64; booleans are rejected as integers.
- [x] `docs/acceptance/README.md` records: no Blender installed on this host, fixture tests only, G4 gap open.
- [x] CI (pytest on Python 3.12/3.13), CodeQL, Dependabot, README, CHANGELOG, Apache-2.0 LICENSE present.

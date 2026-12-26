# 01: Scene inspection through the ACPs connector

**What to build:** a `chatdev.blender` connector that the shared runtime can load
from its manifest, and that reads a real local Blender scene summary
(`get_scene_info`) through the background Blender CLI. When Blender is missing
the invocation fails closed with `CAPABILITY_UNAVAILABLE`.

**Blocked by:** None (can start immediately)

**Status:** done (implemented, tested)

- [x] `acps-connector.json` is valid per `acps-r-connector/v0.2` and loads through the shared loader (capabilities match, AIC valid, prefix correct).
- [x] `CONNECTOR.capabilities()` returns a defensive copy identical to the manifest.
- [x] `get_scene_info` runs a fake `BLENDER_BIN` with `--background --factory-startup --disable-autoexec` and returns the sentinel-parsed scene payload.
- [x] Missing Blender binary raises `ConnectorUnavailableError` with code `CAPABILITY_UNAVAILABLE`.
- [x] Input validation rejects unknown fields, non-object payloads and unknown capability ids.

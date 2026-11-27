# ROTK Browser Lab

Local browser gameplay prototype on branch `codex/h1z1-browser-game`.
This is a browser recreation using Three.js, not H1Z1.exe running in WebAssembly.

## Run in the existing DevHub workspace

Run `browser-game/Start-Browser-Game.ps1`, then open http://127.0.0.1:8875/.
The server binds only to loopback and uses your installed native game assets.
The combined Christmas estate / police project is used when present; otherwise
it opens original Z2 near PV North. `server.py --help` lists overrides.

This first integration depends on the existing local `portable/studio` native
readers, installed Three.js vendor files and Python runtime. A standalone
bootstrap and distributable asset-conversion pipeline are future work. Cloning
this branch alone does not supply those local dependencies or any game assets.

## Implemented

- Dedicated fullscreen play view, native terrain and instanced building streaming.
- Two spawn locations for the combined map; WASD, mouse capture, sprint, crouch,
  jump, gravity, fall damage, pause and respawn.
- Nearby render-mesh collision, wall sliding and limited step climbing.
- Supported CDTA4/CVXM13 native convex collision replaces the render mesh for
  collision queries. A complete actor must decode successfully; mixed and older
  formats fall back explicitly rather than losing part of their collision.
- Ceiling impacts, crouch-to-stand clearance, step headroom and sprint stamina.
- Interpolated camera movement and grounded slope following. Nearby collision
  candidates use geometry bounds; streaming updates are throttled.
- Spawn district loads first, then the surrounding 3x3 tiles prefetch without
  resetting the scene, before the player crosses a tile boundary.
- Five stationary training targets, hitscan shooting, occlusion, hit indicator,
  ammunition, reload and synthesized test audio.
- Read-only map API; no installation, project edits or launcher state changes.

## Limits

Collision uses native convex shapes where supported and rendered meshes elsewhere.
CDTA3 and mixed shape containers are not supported yet. The movement solver is a
browser approximation, not ForgeLight/PhysX. Doors are static.
World visuals are approximations; native trees, skeletal animation, weapons,
effects, vehicles, multiplayer, inventory and network authority are not ported.
Targets and the small training weapon are prototype geometry. Streaming pauses
the initial spawn until its district request queue finishes, then expands in the
background. Cold native decoding may still take time. Desktop keyboard and
mouse are required. No game archives, saved projects, credentials or runtime
binaries belong in this branch.

Run movement tests: `node --test browser-game/player.test.mjs`.
Run collision decoder tests: `python browser-game/test_native_collision.py`.
The native convex layout is derived from the existing validated serializer in
`server/rotk_prop_collision.py`. Stamina capacity (600) matches the native resource
documented in `server/resources1315.cjs`; gravity, speeds, drain/regeneration and
fall-damage thresholds are provisional browser tuning. An installed native
pumpkin collision (12 vertices, 20 triangles) and the estate's
`ROTK_PV_Christmas_V1_Boards_House12_Boarded.adr` (24 shapes) were checked locally.
Next milestone: measured collision/streaming performance, native character and
weapon animation, then an authoritative multiplayer protocol.

### Native-art menu flow
The browser now starts at a title screen, with main menu, deployment, live world-loading screen, settings, pause/resume and return to menu. Mouse sensitivity, FOV, resolution scale and weapon sound controls affect the running session. Original title/loading PNGs are read from the existing `out/menu-art-extracted/png/loading-screens` extraction via two allowlisted routes; no game artwork is committed. Without that local extraction the CSS fallback remains usable, but native artwork is absent.

These are browser menu implementations using native artwork, not execution of the game's Scaleform/ActionScript menus. Character selection/customization, inventory, multiplayer and full native gameplay parity are not implemented. The loading indicator is indeterminate with actual streaming counts, not a simulated percentage.

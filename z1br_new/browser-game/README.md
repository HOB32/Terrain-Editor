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
- Interpolated camera movement and grounded slope following. Nearby collision
  candidates use geometry bounds; streaming updates are throttled.
- Spawn district loads first, then the surrounding 3x3 tiles prefetch without
  resetting the scene, before the player crosses a tile boundary.
- Five stationary training targets, hitscan shooting, occlusion, hit indicator,
  ammunition, reload and synthesized test audio.
- Read-only map API; no installation, project edits or launcher state changes.

## Limits

Collision uses rendered meshes, not the native physics shapes. Doors are static.
World visuals are approximations; native trees, skeletal animation, weapons,
effects, vehicles, multiplayer, inventory and network authority are not ported.
Targets and the small training weapon are prototype geometry. Streaming pauses
the initial spawn until its district request queue finishes, then expands in the
background. Cold native decoding may still take time. Desktop keyboard and
mouse are required. No game archives, saved projects, credentials or runtime
binaries belong in this branch.

Run movement tests: `node --test browser-game/player.test.mjs`.
Next milestone: measured collision/streaming performance, native character and
weapon animation, then an authoritative multiplayer protocol.

# Z1BR build status — 2026-10-19 (terrain editor ↔ skin tester)

## Fixed  (evidence: [ran])
- Dev Hub → skin tester live link — `GET /api/terrain/live-preview` via "Connect local test" (Edition tab, Z2) returned the tester's live status; receipt port 57602 = PID 39896 listener — `terrain_live_proxy.py`, `asset_bridge.py`
- Editor edition = installed tester map — Dev Hub Z2 "ROTK Halloween 2026" (39,071 decor) differs from tester v39 project only by ±π roll notation on 1,689 rows (same orientation); 0 real differences — `z1br_new/out/halloween-rotk/activated-fixture-map-v39/ROTK Halloween 2026.json`
- 3D HUD / labels mojibake (`Z2 Â· 25 chunks`) — 36 double-encoded runs repaired in `terrain.js`, 5 in `terrain-three.js`; reloaded, HUD shows `·` — also repaired in tester UI source `z1br_new/server/rotk-skin-ui/src/app.js`, `src/index.html` (shipped `dist/` not rebuilt)
- Tests: `test_terrain`, `test_terrain_maps` (16, 8 skipped), `test_terrain_live` (4), `test_rotk_terrain_editor` + `test_terrain_ops1315` (18), `test_halloween_fxd_lights` (5), Dev Hub QA suites (28, 11 skipped) — all OK; all terrain JS passes `node --check`

## Possibly broken — needs a human test
- Live time/mist/grading in game — tester reports `runtimeReady:false, readyClients:0`: no local test is running. Close the official ROTK Launcher game, click **Test in game** in rotk-skin-testing, enter PLAY > SOLO, then in Dev Hub click **Apply time & mist live** with hour 22 / mist 20 — the sky should darken and fog thicken within ~2 s.
- Tester close/restore — `data/launcher-error.log` last line (18 Oct): `Could not close launcher while restoring test client: A build input changed during verification: assets_x64_0.pack2`. Stop a test and confirm the launcher closes cleanly.

## Still missing
- One-click "Install edition into skin tester" — placing props in the editor cannot reach the tester's client without a rebuild. Tester capabilities report `propPlacement:false`; the editor's Install button targets the Steam/Z1BR(new) client only (`status: installed:false`); tester installs so far are hand-run scripts (`out/halloween-rotk/*/install-map.py`, v14→v39), each hard-asserting the previous version. Owner: asset pipeline + server infrastructure.

## Blocking next
1. Generic tester map installer driven from the Dev Hub edition (build Native → merge into tester packs with backup/rollback, game stopped) — it's the only thing between "place a prop" and "see it in the tester".

## Regressions since last note
- None found in scope besides the encoding damage above (introduced after commit c80534c).

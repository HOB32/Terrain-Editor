# Z1BR local launcher

Double-click `Start-Z1BR.bat` in the hub root. **Play** starts the local login
(UDP 1115) and zone (UDP 1117) servers, waits until both ports are bound, then
starts `H1Z1.exe sessionid=0 server=127.0.0.1:1115` from the client folder.
Nothing is downloaded and nothing logs in to Steam.

Based on H1Emu's templates:
- `h1emu-launcher` — `LaunchLocalServer` / `LaunchClient` flow and client arguments.
- `h1emu-server-template` — separate login and zone processes (`server/`).

## What it needs on this PC

| Piece   | Where it is looked for |
|---------|------------------------|
| Client  | Settings, then the KotK depot (`steamapps/content/app_433850/depot_433851`), then `common/H1Z1` |
| Node.js | `launcher/runtime/node/node.exe`, `server/node-v*-win-x64/`, PATH, `Program Files/nodejs` |
| Server  | `launcher/server/node_modules/h1z1-server`, or any server folder you point it at |

`py -3 launcher/z1br_launcher.py --check` prints what is found and what is missing.

## Admin, commands and spawning (testing)

- The local account is admin automatically: h1z1-server gives solo clients
  permission level 3 (everything). Open the in-game console and type commands,
  e.g. `/help`, `/tp x y z`, `/spawn <npc>`, `/additem <id> <count>`, `/kit`,
  `/gm`, `/heal`, `/weather`, `/time`, `/addallitems`. The full list is printed by
  `/help`; commands and their permission levels live in h1z1-server's
  `ZoneServer2016/handlers/commands/commands.js`.
- Instant spawn: add `"Z1BR_SPAWN": "x,y,z"` (or `"br"`) to `env` in the settings
  file, together with `"Z1BR_ZONE": "Z2"`. Once the client has loaded, the server
  respawns the character there (same path as the death screen's Respawn button).
  Known limit: the client then returns to the lobby menu over the world instead of
  entering match play.

## Settings

`%LOCALAPPDATA%\z1br-launcher\settings.json` (per PC, not in OneDrive). Server
logs go to `logs\` beside it.

- `endpoint` — `127.0.0.1:1115` runs local servers. Any other host skips them
  and connects the client there; that is the only change for a remote server.
- `servers` — the commands to run. To use your own fork (e.g. `local-test-h1z1`)
  set `server_dir` to it and `servers` to its scripts, for example
  `[{"name": "solo", "cmd": ["{npm}", "run", "start-2016"], "port": 1115}]`.
- `client_args` — `{session}` and `{endpoint}` are filled in.
- `env` — an empty `MONGO_URL` is h1z1-server's solo mode (no MongoDB).

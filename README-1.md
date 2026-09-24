# Z1BR agents

Seven agent definitions for the Z1:BR → 2016 Pre-Season 3 revert.

## Install

Copy the `z1br-*.md` files into `.claude/agents/` in whichever repo you work from — most likely
`local-test-h1z1`, or a parent folder that contains the Z1BR projects:

```
<repo>/.claude/agents/z1br-research.md
<repo>/.claude/agents/z1br-server-infra.md
<repo>/.claude/agents/z1br-revert-engineer.md
<repo>/.claude/agents/z1br-gameplay.md
<repo>/.claude/agents/z1br-ui.md
<repo>/.claude/agents/z1br-qa.md
<repo>/.claude/agents/z1br-asset-pipeline.md
```

They are also proposed as account skills, which persist across sessions and surfaces — the files
here are the repo-local copies for Claude Code.

`_SHARED-CONTEXT.md` is not an agent. It is the canonical project map and house rules; keep it
beside them and update it when a path changes.

## The seven

| Agent | Owns | Can edit? |
| --- | --- | --- |
| `z1br-research` | Instant file search, the asset catalogue, 2016 vs 2020 knowledge | No (scratch extraction only) |
| `z1br-server-infra` | Login, sessions, launcher behaviour, world bring-up, mass-usage hardening | Yes |
| `z1br-revert-engineer` | Protocol, authority, desync, recovering PS3 feel server-side | Yes |
| `z1br-gameplay` | Weapons, loot, inventory, vehicles, gas, match flow | Yes |
| `z1br-ui` | Menus, HUD, inventory UI, icons, localisation, UI overlay packs | Yes |
| `z1br-qa` | Fixed / needs a human test / still missing — the standing build note | No |
| `z1br-asset-pipeline` | 70k+ assets → 4–6 pack2 archives, merges, splits, installs | Yes |

The seventh was not in the original six: consolidating the assets is a different job from finding
them, and leaving it unowned would have routed it to the UI agent by default.

## Boundaries worth knowing

- **Launcher** — Server Infrastructure owns behaviour, UI owns the screens.
- **Vehicles** — Gameplay owns numbers, Reverse Engineering owns sync.
- **2016 questions** — Research says what it was, Reverse Engineering decides what to change.
- **Asset authoring** (new models, skins) is not here; that is the existing
  `senior-3d-design-engineer` skill plus Dev Hub's Skin Maker.

## Open item

`z1br-local` — **the game itself** — is referenced by every agent but its absolute path is not
recorded yet. Fill it into `_SHARED-CONTEXT.md` and each agent's project map once confirmed.

Two corrections already baked in: `rotk-launcher` is a different project and is **not** the Z1BR
launcher (that has to be built from scratch), and `local-test-h1z1` is the server emulator and test
environment, **not** where the game files live.

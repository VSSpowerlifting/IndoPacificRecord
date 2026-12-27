@AGENTS.md

# Indo-Pacific Record — Claude-specific operating notes

**[AGENTS.md](AGENTS.md), imported above, comes first.** It is the canonical entrypoint for
mission-based work admission, authority, evidence and source safeguards,
engineering scope, stop conditions and definitions of completion. This file
adds tool-specific implementation notes rather than duplicating those rules.
For domain authority, follow the documentation map in `AGENTS.md`.

IPR is an independent, source-grounded research publication. Automated
source records are not human-authored IPR Briefs. *The PLA Watch* and
*China Mil Watch* are historical names, not new publication identities.
Never describe IPR as an OSINT tool or intelligence agency.

## Start and stop a coherent work phase

1. Follow `AGENTS.md` (imported above; read it if it did not load), including
   its reading order for desk work, then the actual source-specific decisions.
2. Check the current repository, live evidence and PR state; the retired
   `PROJECT_STATE.md` diary is not an active task or status source. Read only
   the governing files needed for this task, using targeted searches rather
   than full-repository scans.
3. Stop at the bounded implementation/verification finish line.
   A verified PR is not automatically merged, deployed, activated or live
   unless the standing engineering authority in `AGENTS.md` covers it.
   Do not expand into unrelated cleanup, follow-on releases or paid models.

Coordinate edits to single-owner
`base.html`, `pla-watch-base.html` and `scripts/pw_env.py`.

## Production and preview

```bash
.venv/bin/python scripts/validate_output.py
.venv/bin/python site/render.py
.venv/bin/python scripts/rerender_pla_watch.py --no-covers
```

The IPR site is rendered through `site/render.py`.
`site/generator.py` is the legacy rollback path, not the production
build. Local preview server `pla-watch-site` serves `output/` on port
8765. For material UI changes, verify 1280px and 375px Playwright views.
Investigate any deployment-validator warning beyond the governed baseline
stated in `AGENTS.md`, and never fix one by invention.

## Visual, model and operating conventions

Follow `docs/DESIGN_SYSTEM.md` and
`docs/VISUAL_AND_MOTION_SYSTEM.md` for current editorial visuals,
typography, accessibility and performance. Keep the established
photography-led journal feel—not a dashboard, terminal or simulated
intelligence operation. Superseded mockups are not permanent authority.

Model/agent routing lives in `docs/AGENT_WORKFLOWS.md`. Use parallel
agents only for genuine parallel work and avoid unnecessary deep scans
or expensive model calls. Schema success, model agreement or fluent
machine prose is not independent factual review.

A worktree session started from the Claude desktop app loads this file from
the worktree, but project agents, skills and commands from the main checkout.
Before relying on a project agent there, compare its file in both places.

Retain durable continuity in code, decisions, tests and PRs. Update
a relevant current state/migration record concisely after meaningful
changes, rather than append a project diary. Report actual changed
files, commit, checks, precise limitations and next bounded action.

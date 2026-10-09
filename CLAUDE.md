# CLAUDE.md

## Skill routing

Optional: applies only if you use [gstack](https://github.com/garrytan/gstack) with Claude Code. Without it, ignore this section.

When the user's request matches an available skill, invoke it via the Skill tool. Route only to skills in the session's available-skills list; answer directly for quick questions or small scoped edits.

Key routing rules:
- Product ideas/brainstorming → invoke /office-hours
- Strategy/scope → invoke /plan-ceo-review
- Architecture → invoke /plan-eng-review
- Design system/plan review → invoke /design-consultation or /plan-design-review
- Full review pipeline → invoke /autoplan
- Bugs/errors → invoke /investigate
- QA/testing site behavior → invoke /qa or /qa-only
- Code review/diff check → invoke /review
- Visual polish → invoke /design-review
- Ship/deploy/PR → invoke /ship or /land-and-deploy
- Save progress → invoke /context-save
- Resume context → invoke /context-restore
- Author a backlog-ready spec/issue → invoke /spec

## Testing
- `make test`: pytest (`tests/`, excluding `-m e2e`) and Vitest (`web/src/*.test.ts`).
- `make test-e2e`: Playwright browser tests in `tests/e2e/` against a live server on a temp data folder with a synthetic ffmpeg clip. Needs ffmpeg and a built web app (`make install`).
- Everything runs in the egoreview conda env. Add a regression test with every bug fix, and cover both branches of new conditions.

## Design System
Read DESIGN.md before visual or UI work: it defines the fonts, colors, spacing, and
aesthetic direction. Ask the user before departing from it. When reviewing or QA-ing
UI, flag code that doesn't match DESIGN.md.

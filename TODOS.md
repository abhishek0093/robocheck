# TODOS

## Review App

### Claim release with 30-minute expiry

**What:** Add per-video claims in the custom review app with a Release button and automatic expiry after 30 minutes without saves.

**Why:** v1 has no claims, so two reviewers on the same video can silently overwrite each other once a team shares one instance.

**Context:** v1 ships with no claims and last save wins (eng review D11, 2026-10-08); each segment's `review.reviewer` already records who saved it. Start in the custom app's video list and save path. Trigger: a second reviewer starts working in the same instance. Only relevant if the Label Studio test fails and the custom app (Step 3b) is built.

**Effort:** S
**Priority:** P2
**Depends on:** Step 3b custom app

### Boundary-accuracy scores in the report

**What:** Add boundary-accuracy scores to `egoreview report`: segment F1 at IoU 0.5 and mean start/end frame error, per level, per model.

**Why:** v1 counts how often a model was corrected but not how far off its boundaries were, which is what tells a robot team whether an auto-segmenter is usable.

**Context:** `review.original` and `derived_from` in the reviews file already keep what each model predicted (eng review D5, D7). Matching predicted to reviewed segments after splits and merges needs care. Start once a real model's predictions (not the hand-written seed) have been reviewed.

**Effort:** S
**Priority:** P3
**Depends on:** One real model's predictions reviewed

### Opt-in network sharing

**What:** Add `make review SHARE=1` so the review server listens on the network, served over HTTPS or with a printed warning that logins and videos travel unencrypted.

**Why:** v1 listens on 127.0.0.1 only, so a second reviewer on another machine cannot open it.

**Pros:** One switch on the existing server; no hosting.

**Cons:** Passwords and session cookies cross the network, so it needs TLS or an explicit warning; anyone on that network can reach the login page.

**Context:** Local only is an accepted shortcut (review-screen eng review D4, 2026-10-09). Start at the server's startup, where the host address is set. Trigger: a second reviewer needs access.

**Effort:** S
**Priority:** P3
**Depends on:** Review app server

## Infrastructure

### CI for pytest, Vitest and Playwright

**What:** Add a GitHub Actions workflow that runs `make test` (pytest and Vitest) and `make test-e2e` (Playwright with Chromium) on every pull request.

**Why:** Open-source contributions should be checked automatically before merge; the tests protect nothing if nobody runs them.

**Pros:** Catches regressions in the rules, save path and browser flows before they merge.

**Cons:** The runner needs ffmpeg, Node and Chromium installed, and E2E adds a few minutes per run.

**Context:** The test approach is in the review-screen eng review D9 (2026-10-09). CI must use a small synthetic ffmpeg clip generated at test time, never Egocentric-10K videos (videos never go in git). Trigger: the repo is pushed to GitHub.

**Effort:** S
**Priority:** P2
**Depends on:** Git repo on GitHub; review app test suites

## Completed

# TODOS

## Review App

### Check each LeRobot episode's timing before review

**What:** The app opens an episode only when its timing was checked against the file it plays from. A frame count typed by hand, or a video file replaced after the check, shows as not checked yet.

**Why:** The import checks each episode against its file before it writes the record, and `make frames` checks again, but the app trusts the record on open: a record edited by hand, or a video file replaced after the import, opens unchecked (pre-landing review, 2026-12-18).

**Context:** One way: store the checked file's size and modified time in the record, and compare them on open (`robocheck/server.py` `episode()`).

**Effort:** S
**Priority:** P2
**Depends on:** None (the LeRobot import is built)

### Claim release with 30-minute expiry

**What:** Add per-video claims in the custom review app with a Release button and automatic expiry after 30 minutes without saves.

**Why:** v1 has no claims, so two reviewers can work on the same video at once. The save-time revision check (review-screen eng review D3) stops a silent overwrite, but the second reviewer only learns of the collision at Save. They must then choose Overwrite or Reload, and one of them loses that session's work.

**Context:** v1 ships with no claims (eng review D11, 2026-10-08). Each save records `saved_by` and the revision, and each segment records `review.reviewer`. The server listens on 127.0.0.1 only (D4), so this matters once sharing exists (see "Opt-in network sharing") or several reviewers share one machine. Start in the review app's video list and save path (`robocheck/server.py`, `web/src/Review.tsx`). Trigger: a second reviewer starts working in the same instance.

**Effort:** S
**Priority:** P2
**Depends on:** None (the review app is built)

### Opt-in network sharing

**What:** Add `make review SHARE=1` so the review server listens on the network, served over HTTPS or with a printed warning that logins and videos travel unencrypted.

**Why:** v1 listens on 127.0.0.1 only, so a second reviewer on another machine cannot open it.

**Pros:** One switch on the existing server; no hosting.

**Cons:** Passwords and session cookies cross the network, so it needs TLS or an explicit warning; anyone on that network can reach the login page.

**Context:** Local only is an accepted shortcut (review-screen eng review D4, 2026-10-09). Start at the server's startup, where the host address is set. Trigger: a second reviewer needs access.

**Effort:** S
**Priority:** P3
**Depends on:** Review app server

### Background export for segmentation training

**What:** Export approved idle spans (idle subtasks and idle other segments) as background rows, flagged `idle: true`, for temporal action segmentation training.

**Why:** Segmentation datasets keep non-action frames as a "background" class (Breakfast's SIL, GTEA's background); the review app now labels them but export skips them.

**Context:** Idle is a structured flag on subtask and other segments (2026-10-10 plan, CEO decision C-8). `export_rows` counts idle subtasks under `skipped["idle"]`. Trigger: a model is trained on the exports.

**Effort:** S
**Priority:** P3
**Depends on:** None

### Coverage meter per video

**What:** Show what share of a video's frames are labelled as a task or as idle after review.

**Why:** "Every frame accounted for" is the 10x version of a reviewed video; today a gap and a reviewed-but-empty span look the same.

**Context:** Deferred by the 2026-10-10 CEO review (X5). Compute from approved segments in `reviews.view()`. Time inside a cycle but between its episodes counts as no task, not as a gap: the review app refuses to mark it idle for that reason (DX-16).

**Effort:** M
**Priority:** P3
**Depends on:** Idle label (done)

### Per-segment status history

**What:** Keep each segment's status changes (who, when, from, to), not just the current decision.

**Why:** Decisions are now reversible; the per-model report and audits want to see a rejection that was later restored.

**Context:** Deferred by the 2026-10-10 CEO review (X7). Today `review.reviewer`/`reviewed_at` keep only the latest change.

**Effort:** M
**Priority:** P3
**Depends on:** None

### Restore a deleted episode with its subtasks

**What:** A on a deleted episode also restores the subtasks that were deleted with it, but not ones deleted one by one before.

**Why:** Deleting an episode now deletes its subtasks in the same edit (plan 2026-10-12 #3). ⌘Z undoes it within the session, but after a save and reload, restoring the episode leaves its subtasks deleted, and the reviewer restores each one with U.

**Context:** The reviews file does not record which subtasks went with the episode. It needs a field such as `review.deleted_with: <episode id>`, set by the cascade in `reviews.apply_edit` and read by the restore. Decide alongside "Per-segment status history", which would record the same thing. Trigger: reviewers restore deleted episodes after reloading.

**Effort:** S
**Priority:** P3
**Depends on:** None

### Prediction ghost layer with copy-to-labels

**What:** Show the model's original segments as a read-only ghost layer under the reviewed ones, with a "copy to labels" action, instead of restoring a rejected prediction in place.

**Why:** Restoring in place mixes "what the model said" and "what the reviewer decided" in one record; a ghost layer keeps predictions immutable and makes reclaiming a span one copy.

**Context:** CEO F4 (2026-10-10 editable-decisions plan). Decide before the reviews file format is published, since it changes what a rejected segment means.

**Effort:** M
**Priority:** P2
**Depends on:** None

### Edge snapping while dragging

**What:** While dragging a zoom-strip edge, snap to a same-level live segment's edge within 4 px.

**Why:** Cropping a rejected segment clear of its neighbour is the main restore fix; snapping makes the touching edge exact without frame stepping.

**Context:** Design review DS-4c (2026-10-10). The crop guide already shows the overlap to clear.

**Effort:** S
**Priority:** P3
**Depends on:** None

### Cut the rule passes per edit from three to two

**What:** A geometry edit runs the hierarchy rules three times: the server's `refresh` on the incoming document, `apply_edit`'s before pass on that same document, and the after pass. Reuse the first as the before pass.

**Why:** Benchmark (2026-10-10): 151 segments take about 9 ms per edit, 1,510 about 0.5 s, which a long video will feel.

**Context:** ENG-12. Profile again with a model run's segment count first (a 5-minute clip predicts about 80 segments).

**Effort:** S
**Priority:** P3
**Depends on:** None

## Prelabeling

### Step names from the taxonomy in the editor

**What:** Offer the taxonomy's step names as suggestions in the description box, so a fix picks a listed name.

**Why:** `make train` uses only approved texts on the list (or aliases); free text such as "Cut out tape and seal the bag" is skipped and printed, so a reviewer's fix teaches the model nothing.

**Context:** Mostly covered since 2026-12-22: the name list offers every step name in the task's predictions and saved reviews, and model predictions use the taxonomy's names, so they appear there. What is left: listing taxonomy names that no episode uses yet, which needs the server to know which taxonomy covers a task (the task-keyed taxonomy, E7). Start in `robocheck/server.py` (`task_names`).

**Effort:** S
**Priority:** P2
**Depends on:** None

### Prelabel the unreviewed rest of a reviewed video

**What:** Replace the still-pending, unedited model or seed segments of an existing reviews file with a new model's predictions, keeping every decided segment.

**Why:** `make prelabel` skips any video with a reviews file, so a video reviewed only in part keeps its older labels in the rest.

**Context:** Pending segments with `review.original` equal to their span and text are untouched predictions. The merge must keep the hierarchy rules (`reviews.refresh`) and record the new `prediction_set`.

**Effort:** M
**Priority:** P2
**Depends on:** None

### Insights per step: errors, coverage and where to focus

**What:** Turn `report` into a view across videos: each step's recall and edge error next to how much reviewed data it has, per dataset and task, and a ranked list of the steps that need more footage or review.

**Why:** A robot policy fails at the steps its data covers worst; today you read that from one video's report at a time.

**Context:** `report` already has per-step recall and reviewer changes; model metadata has labelled steps per class (`meta["priors"]["steps"]`). Start with a `report --summary` table across every review.

**Effort:** M
**Priority:** P2
**Depends on:** None

### Zero-shot first pass for a new task

**What:** For a task with no reviewed episodes, a first prediction from a video model that takes text queries (VideoJev or OneJev, 2026), to be reviewed and then replaced by `make train`.

**Why:** The trained head needs approved examples of each step; a new task has none.

**Context:** Researched 2026-10-15: VideoJev grounds one interval per query at 2 fps and needs CUDA; OneJev's video mode is PyTorch-only and has no video benchmarks. Trigger: a task with no reviewed episodes and no VLM labels.

**Effort:** M
**Priority:** P3
**Depends on:** A second task's taxonomy

## Known issues (pre-publish review, 2026-10-14)

- `robocheck/models.py:110`: duplicate segment ids are accepted; reject them in a `ReviewFile` validator.
- `robocheck/reviews.py:312`: an id like `h²` makes every add 500; validate ids as `^[a-z][0-9]+$`.
- `robocheck/server.py:94`: a prediction's `video_id` is not checked against the video opened; refuse a mismatch.
- `robocheck/cli.py:125`: export trusts stored `validation_error`/`parent_id`; call `reviews.refresh(doc)` first.
- `robocheck/reviews.py:537`: an approved step's text can be emptied (blank training row); block it.
- `robocheck/server.py:46`: no Host-header check (DNS rebinding); add `TrustedHostMiddleware` for 127.0.0.1 and localhost.
- `web/src/editQueue.ts:51`: an edit in flight while switching video lands in the new video; drop answers from an older generation.
- `web/src/Review.tsx:331`: the New subtask panel sticks on "Adding…" when the queue is stopped; set busy only once queued.
- `web/src/blocks.ts:160`: the drag preview doesn't push cycle and episode neighbours like the server; preview every level.
- `web/src/nav.ts:197`: the panel for an other segment can span a cycle; clamp it to `room()`.
- `robocheck/reviews.py:328`: "sits between the cycles" shows for any other-segment overlap; reword it.
- `web/src/Review.tsx:237`: undoing an add leaves the selection on a removed id; delete outside the walk (`:141`) jumps to the first item.
- `web/src/main.tsx:30`: Sign out drops unsaved work without asking; show the leave prompt.
- `web/src/Editor.tsx:102`: a merged segment says "split from"; the `+` toast (`Review.tsx:525`) reads "Added a episode at frame N".
- Stale docs and comments: `docs/reviewer-guide.md` ("Fixing a span", "An episode in the wrong cycle"), `web/src/Outline.tsx:102`, `web/src/nav.ts:129`, `tests/e2e/test_stage_controls.py` ("padded end").
- Exact-frame e2e asserts can flake: `tests/e2e/test_timeline_edits.py:116,139`, `tests/e2e/test_scrub.py:96`; allow ±1 frame or poll.

## Audits

### Disagreement map across a whole dataset

**What:** After an audit's sample is reviewed, train the model on those episodes, predict a few hundred more episodes of the dataset, and rank them by how far the model's subtasks disagree with the dataset's own labels. The audit then estimates errors beyond its sample and lists the episodes most likely wrong.

**Why:** A 30-episode audit says how often labels are wrong, not which of the other thousands are. Only a tool that learns from review can point owners at the episodes to fix.

**Context:** Deferred by the 2026-12-21 CEO review (X4) until the first audit is posted. Needs the label list read from the dataset (X2, same review) so the model and the dataset share one set of steps. Check the method before reporting it: review the top-ranked episodes and report how many were really wrong. Features for a few hundred one-minute episodes take hours to a night on an M1; time a known clip first. Start from `make train`, `make prelabel` and `report`.

**Effort:** L
**Priority:** P2
**Depends on:** the first audit posted; label list from the dataset (X2)

## Benchmarks

### Armnet: train on VLM labels only

**What:** Train the head on the VLM's labels for the ~1,059 Armnet episodes outside the 160 gold ones and score it on the same 140 rollouts with Macrodata's grader.

**Why:** Tests whether review is needed at all: VLM labels in, better labels out.

**Pros:** Reuses the top-camera Armnet run's pipeline; answers whether review is needed at all. **Cons:** about 10 h of top-camera video to download and encode; one more arm to explain.

**Context:** Deferred (eng review D4, D7, 2026-12-17) until the gold-trained head beats the VLM labels (the D6 gate). The Armnet run isn't in this repo yet; start from the benchmark's grader (`macrodata/armnet-subtask-benchmark` on Hugging Face) and the VLM's JSONL.

**Effort:** M
**Priority:** P2
**Depends on:** the D6 gate passing

### Armnet: wrist cameras

**What:** Add the `observation.images.left_wrist` and `right_wrist` features, joined per step, to the Armnet run.

**Why:** The wrist views show fine steps (insertion, grasps) the top view may miss.

**Pros:** Closer to what Macrodata's model sees. **Cons:** about 3 h more features, joining code (human ~1 day / CC ~1 h), 25.6 GB more video.

**Context:** Eng review D13 (2026-12-17): top camera first, more cameras later. If added after the top-camera result is known, publish both runs.

**Effort:** M
**Priority:** P3
**Depends on:** the top-camera Armnet result

### FineART learning curve

**What:** The FineART learning curve as first planned, with its open questions answered first: same-class neighbours, step grouping and VLM windowing.

**Why:** FineART's scale (533,913 human-written subtask labels), if the Armnet result or an outside request calls for it.

**Pros:** A larger test on human labels. **Cons:** needs its own VLM baseline and the open questions answered first.

**Context:** Eng review D6 (2026-12-17) made FineART optional after Armnet. Same-class neighbours matter because `segmenter.runs` merges adjacent steps that share a label before scoring.

**Effort:** L
**Priority:** P3
**Depends on:** the Armnet result, or an outside request

## Completed

### CI for pytest, Vitest and Playwright

**What:** Add a GitHub Actions workflow that runs `make test` (pytest and Vitest) and `make test-e2e` (Playwright with Chromium) on every pull request.

**Why:** Open-source contributions should be checked automatically before merge; the tests protect nothing if nobody runs them.

**Pros:** Catches regressions in the rules, save path and browser flows before they merge.

**Cons:** The runner needs ffmpeg, Node and Chromium installed, and E2E adds a few minutes per run.

**Context:** The test approach is in the review-screen eng review D9 (2026-10-09). CI must use a small synthetic ffmpeg clip generated at test time, never Egocentric-10K videos (videos never go in git). Trigger: the repo is pushed to GitHub (it has been, 2026-10-14). The Makefile runs in a conda env; CI can use `make test ENV=` in a setup-python job.

**Effort:** S
**Priority:** P2
**Depends on:** Git repo on GitHub; review app test suites

**Completed:** 2026-12-18: `.github/workflows/ci.yml` runs `make test` and `make test-e2e` (ffmpeg and Playwright's Chromium on the runner) on every push and pull request, plus the train and prelabel tests with CPU-only torch in a second job.

### `roboreview report` and one real model run

**What:** A report command with per-model correction counts (rejected, edited, split, approved as is), plus one real model run to fill it.

**Why:** The review app exists to measure and improve models.

**Context:** CEO F12, CEO F9.

**Effort:** M
**Priority:** P1
**Depends on:** None

**Completed:** 2026-10-18: `make report` scores each review's prediction (frame accuracy, Edit, F1, recall per step) and counts the reviewer's changes with deleted, replaced (split or merged) and rejected kept apart; shirt-packing-v1 scored 92.5% frame accuracy on held-out clip 3.

### Merge two segments

**What:** An explicit merge of two adjacent same-level segments into one human segment with `derived_from` both.

**Why:** Models over-segment; today the reviewer rejects one and extends the other, which loses the link between them.

**Context:** The data contract already allows merges (design doc :118). Deferred by the 2026-10-10 CEO review (X6).

**Effort:** M
**Priority:** P3
**Depends on:** None

**Completed:** 2026-10-11 (plan insert-delete-merge): M merges the selection with the next sibling.

### `roboreview review --root DIR`

**What:** Serve a data folder other than the repo root, for fixture sandboxes such as `tests/fixtures/noisy-predictions.json`.

**Why:** Manual QA on a fixture today needs a Python one-liner around `create_app(root=...)`.

**Context:** DX-14 (2026-10-10). Videos are symlinked into the sandbox, never copied.

**Effort:** S
**Priority:** P3
**Depends on:** None

**Completed:** 2026-10-14: `review` and `export` take `--root DIR`; `make demo` serves `examples/`.

### Getting started without `.env`

**What:** A conda env create command in the README. (`-include .env` in the Makefile is done: `make test` runs before `.env` exists.)

**Why:** A new contributor should get the `roboreview` env in one step.

**Context:** DX-17 (2026-10-10).

**Effort:** S
**Priority:** P3
**Depends on:** None

**Completed:** 2026-10-14: README "Try it in 5 minutes" starts with `conda create -n roboreview -c conda-forge python=3.13 nodejs`.

# Egocentric review

Review machine predictions on egocentric robot video: episodes, subtasks and their descriptions. A reviewer edits and approves them before they feed robot training. This first version runs on Label Studio.

The demo labels in `predictions/factory002_worker007_00000.seed-v0.json` are **hand-written demo data**. Their timings are assumed from the video. ML model predictions will replace them.

## Try it in Label Studio (local)

You need the `egoreview` conda environment and ffmpeg (`brew install ffmpeg`). The sample videos go in `egocentric_sample/`; `get_ego_data.ipynb` downloads them from Hugging Face.

```bash
cp .env.example .env              # then set a username, password, token and secret key (letters and digits)
make install                      # Label Studio and dependencies into the egoreview env
make proxies                      # browser-playable 720p copies of every sample video
make ls-start                     # leave running; open http://localhost:8080 and log in with .env
make ls-setup                     # in a second terminal: create the project and import videos
make test
```

Re-running `make ls-setup` only adds new videos. To reload a video after editing its prediction file, run `conda run -n egoreview python -m egoreview.cli ls-setup --replace`. This deletes review work on that video.

## Label format

A prediction file holds `video_id`, `model`, `version` and a flat list of segments. Each segment has:
- `level`: `cycle`, `episode`, `subtask` or `other`
- `start_frame` and `end_frame`: 0-based frames in the original video; the end is exclusive
- `text`
- `confidence`: optional

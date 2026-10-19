"""Repository hygiene: what the tracked files must never hold."""
import json
import re
from pathlib import Path

from roboreview import reviews

ROOT = Path(__file__).resolve().parent.parent
USERNAMES = {"LABEL_STUDIO_USERNAME": "you@example.com", "REVIEW_USERNAME": "reviewer"}


def test_env_example_holds_only_placeholders():
    """.env.example is tracked; the real values live in the gitignored .env (CEO F1). Failures name keys, never
    values, so a pasted secret is not printed."""
    lines = (ROOT / ".env.example").read_text().splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    secret = re.compile(r"_PASSWORD$|_TOKEN$|^SECRET_KEY$")
    wrong = sorted(k for k, v in values.items() if secret.search(k) and not v.startswith("change-me"))
    wrong += sorted(k for k, v in values.items()
                    if k in USERNAMES and v != USERNAMES[k])
    assert not wrong, f".env.example must hold placeholders; put them back for {', '.join(wrong)}"


def test_prediction_format_has_no_idle_field():
    """Idle is a reviewer's label in the reviews file, not something a model predicts (CEO F5)."""
    formats = (ROOT / "docs" / "data-formats.md").read_text()
    section = formats.split("## Label format", 1)[1].split("\n## ", 1)[0]
    assert "`idle`" not in section


def test_example_opens_as_a_consistent_video():
    """examples/ is what make demo serves: the reviews file must match its clip, or the app refuses to open it."""
    examples = ROOT / "examples"
    clips = sorted((examples / "egocentric_sample").glob("*.mp4"))
    assert clips, "the example clip is missing"
    for clip in clips:
        assert clip.stat().st_size < 50_000_000, f"{clip.name} is over GitHub's 50 MB warning size"
        meta = json.loads(clip.with_suffix(".json").read_text())
        doc = reviews.load(examples / "reviews" / f"{clip.stem}.json")
        prediction = json.loads((examples / "predictions" / f"{clip.stem}.{doc.prediction_set.model}.json").read_text())
        assert doc.video.video_id == prediction["video_id"] == clip.stem
        assert doc.video.num_frames == meta["num_frames"] and doc.video.fps == meta["fps"]
        assert all(s.end_frame <= meta["num_frames"] for s in doc.segments)
        assert all(s["end_frame"] <= meta["num_frames"] for s in prediction["segments"])

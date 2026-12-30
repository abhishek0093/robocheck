"""Repository hygiene: what the tracked files must never hold."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USERNAMES = {"REVIEW_USERNAME": "reviewer"}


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


def test_data_folders_stay_out_of_git():
    """The data folder defaults to the repo root, so reviewers' labels must never be one git add away from publishing."""
    paths = ["predictions/v.m.json", "predictions/.v.m.json.tmp", "reviews/v.json", "reviews/aside/v.json",
             "episodes/v.json", "downloads/owner/dataset/meta/info.json", "videos/v.mp4", "features/v.npy",
             "models/m.pt", "exports/v.jsonl", "guides/k.md", "labelling/k/1/v.json"]
    done = subprocess.run(["git", "check-ignore", "--no-index", *paths], cwd=ROOT, capture_output=True, text=True)
    assert sorted(done.stdout.split()) == sorted(paths)


def test_no_local_paths_or_keys_in_files_git_would_take():
    """Tracked files, and new ones not ignored, are one push away from public. A failure names the file and line, never
    the text, so a pasted key is not printed."""
    private = re.compile(rb"/Users/\w|/home/\w|C:\\Users\\\w|\bsk-[A-Za-z0-9_-]{20}|\bhf_[A-Za-z0-9]{20}|\bgh[pousr]_[A-Za-z0-9]{20}")
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout.split("\0")
    files = [ROOT / name for name in listed if name and (ROOT / name).is_file()]
    found = [f"{f.relative_to(ROOT)}:{i}" for f in files for i, line in enumerate(f.read_bytes().split(b"\n"), 1)
             if private.search(line)]
    assert files and not found, f"a local path or a key in {', '.join(found)}"

"""Repository hygiene: what the tracked files must never hold."""
import re
from pathlib import Path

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


def test_readme_prediction_format_has_no_idle_field():
    """Idle is a reviewer's label in the reviews file, not something a model predicts (CEO F5)."""
    readme = (ROOT / "README.md").read_text()
    section = readme.split("## Label format", 1)[1].split("\n## ", 1)[0]
    assert "`idle`" not in section

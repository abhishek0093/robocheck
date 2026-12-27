"""The step names a task's models learn, names/<key>.json: {"step name": ["text it stands for", ...]}.

A run adds the names of newly reviewed steps and never changes an entry already there, so a person can correct the
file by hand and the correction lasts. Where people wrote the dataset's labels, names that differ only in colour, size
or position are grouped ("Put the red cap into the left bin" -> "put cap into bin"): each text there is used too
rarely to learn. Grouping is for the models only; reviewed text and error counts keep the exact wording.
"""
import json
import re
from pathlib import Path

from .models import CycleType, EpisodeType, Taxonomy
from .segmenter import normalize
from .tasks import write_atomic

NAMES = "names"
DROPPED = set("the a an "
              "red green blue black white gray grey brown yellow orange pink purple beige transparent clear dark light "
              "small large big tiny left right top bottom middle upper lower".split())
Names = dict[str, list[str]]


def group(text: str) -> str:
    """The text without articles, colours, sizes and positions; the text itself if fewer than two words are left."""
    words = [w for w in re.sub(r"\bon top of\b", "on", normalize(text)).split() if w not in DROPPED]
    return " ".join(words) if len(words) > 1 else normalize(text)


def path_of(root: Path, key: str) -> Path:
    return root / NAMES / f"{key}.json"


def load(root: Path, key: str) -> Names:
    """The task's names, {} before the first run. A ValueError names the file, the line and the fix."""
    path = path_of(root, key)
    if not path.exists():
        return {}
    text = path.read_text()

    def bad(line: int, problem: str) -> ValueError:
        return ValueError(f"{NAMES}/{path.name}, line {line}: {problem}")

    def line_of(name: str) -> int:
        """The last line holding the name: a repeat is reported where it repeats."""
        quoted = json.dumps(name, ensure_ascii=False)
        return max((i for i, line in enumerate(text.splitlines(), 1) if quoted in line), default=1)

    def pairs(items):
        keys = [k for k, _ in items]
        for k in keys:
            if keys.count(k) > 1:
                raise bad(line_of(k), f"the step name {k!r} is there twice; put its texts in one list")
        return dict(items)

    try:
        names = json.loads(text, object_pairs_hook=pairs)
    except json.JSONDecodeError as err:
        raise bad(err.lineno, f"{err.msg}; fix the file, or delete it to build the names again") from err
    if not isinstance(names, dict):
        raise bad(1, 'must look like {"step name": ["text it stands for"]}')
    owner = {}
    for name, texts in names.items():
        if not normalize(name) or not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise bad(line_of(name), f"{name!r} needs a name and a list of texts, like \"{name or 'open fridge'}\": [\"...\"]")
        for t in {normalize(name), *map(normalize, texts)}:
            if owner.setdefault(t, name) != name:
                raise bad(line_of(name), f"{t!r} belongs to both {owner[t]!r} and {name!r}; keep it in one")
    return names


def add(names: Names, texts: list[str], grouped: bool) -> Names:
    """names with every text in it: a new text joins the entry of its group's name, or starts one."""
    out = {name: list(have) for name, have in names.items()}
    known = lookup(out)
    for text in sorted({" ".join(t.split()) for t in texts}):
        if normalize(text) in known:
            continue
        name = known.get(group(text)) if grouped else None
        if name is None:
            name = group(text) if grouped else text
            out[name] = []
            known[normalize(name)] = name
        if normalize(text) != normalize(name):
            out[name].append(text)
            known[normalize(text)] = name
    return out


def lookup(names: Names) -> dict[str, str]:
    """Normalized text -> step name."""
    return {normalize(t): name for name, texts in names.items() for t in (name, *texts)}


def resolver(names: Names, grouped: bool):
    """text -> the step name it counts as when a model or the dataset's labels are scored. A text not on the list
    stays itself, so it matches no reviewed step; where names are grouped its group is tried first."""
    known = lookup(names)

    def resolve(text: str) -> str:
        return known.get(normalize(text)) or (known.get(group(text)) if grouped else None) or normalize(text)
    return resolve


def save(root: Path, key: str, names: Names) -> None:
    write_atomic(path_of(root, key), json.dumps(names, indent=1, ensure_ascii=False) + "\n")


def taxonomy(names: Names) -> Taxonomy:
    """The names as the label list segmenter.labels_from_review reads: one episode type, no order."""
    aliases = {t: name for name, texts in names.items() for t in texts}
    return Taxonomy(name="names", cycles=[CycleType(text="task", episodes=[EpisodeType(text="task", subtasks=list(names))])],
                    aliases=aliases)

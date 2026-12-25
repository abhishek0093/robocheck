"""The step names a task's models learn (robocheck/names.py)."""
import pytest

from robocheck import names


@pytest.mark.parametrize("text, expected", [
    ("Put the right black cap into the right transparent bin", "put cap into bin"),
    ("Stack the top blue cap on top of the blue cap on the shelf", "stack cap on cap on shelf"),
    ("Return to Home Position.", "return to home position"),
    ("Turn left", "turn left"),  # one word left would say nothing
    ("Put back the cup", "put back cup"),
])
def test_grouping_drops_colours_sizes_and_positions(text, expected):
    assert names.group(text) == expected


def test_a_run_adds_new_names_and_never_changes_an_entry(tmp_path):
    made = names.add({}, ["Put the red cap into the left bin", "Put the blue cap into the right bin"], grouped=True)
    assert made == {"put cap into bin": ["Put the blue cap into the right bin", "Put the red cap into the left bin"]}
    kept = {"red cap away": ["Put the red cap into the left bin"], "put cap into bin": []}  # a person split them
    names.save(tmp_path, "k", kept)
    again = names.add(names.load(tmp_path, "k"), ["Put the red cap into the left bin", "Put the green cap into the bin"], True)
    assert again == {"red cap away": ["Put the red cap into the left bin"],
                     "put cap into bin": ["Put the green cap into the bin"]}


def test_names_a_machine_dataset_keeps_apart():
    made = names.add({}, ["open left door", "open right door", "Open  left door."], grouped=False)
    assert list(made) == ["Open left door.", "open right door"] and not any(made.values())


def test_a_text_not_on_the_list_matches_nothing_on_it():
    listed = {"put cap into bin": ["Put the red cap into the bin"]}
    assert names.resolver(listed, True)("PUT the pink cap into the bin") == "put cap into bin"
    assert names.resolver(listed, False)("PUT the pink cap into the bin") == "put the pink cap into the bin"
    assert names.resolver(listed, False)("put the RED cap into the bin.") == "put cap into bin"


@pytest.mark.parametrize("text, line, problem", [
    ('{\n "a b": [],\n "c d": [\n}', 4, "Expecting"),
    ('{\n "a b": [],\n "c d": "a"\n}', 3, "needs a name and a list"),
    ('{\n "a b": ["x y"],\n "c d": ["X y."]\n}', 3, "belongs to both"),
    ('{\n "a b": [],\n "a b": ["z"]\n}', 3, "there twice"),
    ('["a b"]', 1, "must look like"),
])
def test_a_broken_file_is_named_with_its_line(tmp_path, text, line, problem):
    names.path_of(tmp_path, "k").parent.mkdir()
    names.path_of(tmp_path, "k").write_text(text)
    with pytest.raises(ValueError, match=rf"names/k\.json, line {line}: .*{problem}"):
        names.load(tmp_path, "k")

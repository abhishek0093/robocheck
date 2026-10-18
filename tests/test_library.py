import pytest

from roboreview.library import prediction_for


def test_no_prediction_file(tmp_path):
    assert prediction_for("v1", tmp_path) is None


def test_one_prediction_file(tmp_path):
    (tmp_path / "v1.seed-v0.json").write_text("{}")
    (tmp_path / "v10.seed-v0.json").write_text("{}")  # another video's file is not a match
    assert prediction_for("v1", tmp_path) == tmp_path / "v1.seed-v0.json"


def test_several_prediction_files_raise_with_their_names(tmp_path):
    (tmp_path / "v1.seed-v0.json").write_text("{}")
    (tmp_path / "v1.model-b.json").write_text("{}")
    with pytest.raises(ValueError, match="several prediction files.*v1.model-b.json"):
        prediction_for("v1", tmp_path)

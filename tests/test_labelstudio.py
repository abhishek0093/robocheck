import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from pydantic import ValidationError

from roboreview.labelstudio import LABEL_CONFIG, LEVEL_LABELS, load_prediction, to_ls_prediction, to_ls_range
from roboreview.models import PredictionFile

SEED = Path(__file__).resolve().parent.parent / "predictions" / "factory002_worker007_00000.seed-v0.json"


def one_segment(**overrides):
    seg = {"level": "subtask", "start_frame": 10, "end_frame": 40, "text": "Pick up a polybag"}
    seg.update(overrides)
    return PredictionFile(video_id="v", model="m", version="1", segments=[seg])


def test_frames_map_to_one_based_inclusive_range():
    assert to_ls_range(0, 30) == {"start": 1, "end": 30}


def test_segment_becomes_one_region_with_description_and_pending_status():
    ls, problems = to_ls_prediction(one_segment(), num_frames=100)
    assert problems == []
    assert len({r["id"] for r in ls["result"]}) == 1
    by_name = {r["from_name"]: r for r in ls["result"]}
    assert set(by_name) == {"level", "description", "status"}
    assert by_name["level"]["value"] == {"ranges": [{"start": 11, "end": 40}], "timelinelabels": ["Subtask"]}
    assert by_name["description"]["value"] == {"text": ["Pick up a polybag"]}
    assert by_name["status"]["value"] == {"choices": ["pending"]}


def test_segment_past_video_end_is_kept_and_flagged():
    ls, problems = to_ls_prediction(one_segment(end_frame=150), num_frames=100)
    assert len(problems) == 1
    names = [r["from_name"] for r in ls["result"]]
    assert "level" in names and "comment" in names


@pytest.mark.parametrize("bad", [{"end_frame": 10}, {"start_frame": -1}, {"level": "chunk"}])
def test_invalid_segments_are_rejected(bad):
    with pytest.raises(ValidationError):
        one_segment(**bad)


def test_label_config_names_match_the_converter():
    root = ET.fromstring(LABEL_CONFIG)
    names = {el.get("name") for el in root.iter() if el.get("name")}
    assert {"video", "level", "description", "status", "comment"} <= names
    labels = {el.get("value") for el in root.find("TimelineLabels")}
    assert labels == set(LEVEL_LABELS.values())


def test_seed_file_is_valid_and_inside_the_demo_video():
    _, problems = to_ls_prediction(load_prediction(SEED), num_frames=35999)
    assert problems == []

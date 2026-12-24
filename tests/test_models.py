import re
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from robocheck.models import ErrorType, Review, ReviewFile

TYPES_TS = Path(__file__).resolve().parents[1] / "web" / "src" / "types.ts"


def test_error_type_lists_match_in_python_and_typescript():
    union = re.search(r"export type ErrorType = ([^;]+);", TYPES_TS.read_text()).group(1)
    assert tuple(re.findall(r'"([a-z_]+)"', union)) == get_args(ErrorType)


def test_reviews_saved_before_error_type_load_with_none():
    doc = ReviewFile.model_validate({
        "video": {"video_id": "v", "fps": 30, "num_frames": 90},
        "segments": [{"id": "s1", "level": "episode", "start_frame": 0, "end_frame": 90, "text": "t",
                      "provenance": {"model": "m", "version": "1"},
                      "review": {"status": "approved", "original": {"start_frame": 0, "end_frame": 90, "text": "t"}}}],
    })
    assert doc.segments[0].review.error_type is None


def test_error_type_accepts_each_value_and_refuses_others():
    for value in get_args(ErrorType):
        assert Review(error_type=value).error_type == value
    with pytest.raises(ValidationError):
        Review(error_type="rewording")  # no Rewording value (eng D20 revised)

"""The limits the model card states are worked out from the training report, not typed in."""

import json
from pathlib import Path

from app.model_card import card_limits

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs" / "ml" / "report.json"
MODEL = ROOT / "backend" / "models" / "delay_model.json"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def test_the_committed_report_is_the_card_of_the_committed_model() -> None:
    # The docs and the API describe the same run only while these two stay identical.
    assert json.loads(MODEL.read_text(encoding="utf-8"))["card"] == _report()


def test_the_data_limit_names_the_days_the_gap_and_the_folds() -> None:
    data, *_ = card_limits(_report(), max_stops_ahead=12)

    assert "11 service days from 26 October to 6 November 2026" in data
    assert "4 November is missing" in data
    assert (
        "The model was trained on 26 October to 2 November (6 weekdays, 1 Saturday, 1 Sunday)"
        in data
    )
    assert "used 3 November for early stopping" in data
    assert "tested on the 23 hours from 5 November 13:00 to 6 November 11:58" in data
    assert "afternoon" not in data and "three and a half" not in data


def test_a_run_that_never_stopped_early_says_so() -> None:
    limits = card_limits(_report(), max_stops_ahead=12)

    assert any("never triggered" in limit and "400 rounds" in limit for limit in limits)
    report = _report()
    report["rounds"] = {"lower": 120, "median": 210, "upper": 95}
    assert not any("never triggered" in limit for limit in card_limits(report, 12))


def test_the_interval_limit_lists_the_hours_where_it_was_too_narrow() -> None:
    limits = card_limits(_report(), max_stops_ahead=12)

    (interval,) = [limit for limit in limits if "80% interval" in limit]
    assert "held 79.6% of the test predictions" in interval
    assert "07:00, 15:00, 16:00" in interval
    assert "03:00" not in interval  # too few predictions in that hour to judge


def test_the_range_limit_uses_the_served_number_of_stops() -> None:
    assert "more than 9 stops" in card_limits(_report(), max_stops_ahead=9)[-1]


def test_a_sparse_card_still_gets_the_limits_that_do_not_depend_on_it() -> None:
    limits = card_limits({}, max_stops_ahead=None)
    assert len(limits) == 2 and "interpolated" in limits[0]


def test_a_card_whose_folds_cannot_be_read_still_names_the_recorded_days() -> None:
    old = _report()
    old["folds"]["test"]["from"] = "a"  # cards from before the folds carried timestamps
    outside = _report()
    outside["folds"]["train"] = {
        "samples": 1,
        "from": "2026-12-01T00:00:00Z",
        "to": "2026-12-02T00:00:00Z",
    }

    for card in (old, outside):
        data, *_ = card_limits(card, max_stops_ahead=12)
        assert "11 service days from 26 October to 6 November 2026" in data
        assert "trained on" not in data

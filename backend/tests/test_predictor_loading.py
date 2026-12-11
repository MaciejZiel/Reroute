"""Which predictor the API serves when it starts, and what it says about the choice."""

import logging

import pytest

from app import predict


def test_a_missing_model_file_is_logged_as_a_warning(
    tmp_path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    missing = tmp_path / "delay_model.json"
    monkeypatch.setenv("DELAY_MODEL_FILE", str(missing))

    with caplog.at_level(logging.WARNING, logger="app.predict"):
        predictor = predict.get_predictor()

    assert predictor.kind == "baseline"
    (record,) = [r for r in caplog.records if r.name == "app.predict"]
    assert record.levelno == logging.WARNING
    assert str(missing) in record.getMessage()

"""Rows for the prediction seam: one per (trip, upcoming stop)."""

from datetime import UTC, datetime

from app.features import Target, live_feature_rows


def test_live_rows_carry_the_vehicle_delay_and_the_stops_left() -> None:
    now = datetime(2026, 10, 13, 10, 3, tzinfo=UTC)
    target = Target(
        trip_id="T1",
        line="9",
        stop_id="s4",
        stop_seq=4,
        scheduled_at=datetime(2026, 10, 13, 10, 10, tzinfo=UTC),
        current_delay_s=50,
        next_stop_seq=3,
    )

    # Without a model nothing is read from the database.
    (row,) = live_feature_rows(None, [target], now)  # type: ignore[arg-type]

    assert row.current_delay_s == 50
    assert row.stops_remaining == 1  # one stop (3) lies between the vehicle and stop 4
    assert row.model_inputs is None and row.model_pause is None

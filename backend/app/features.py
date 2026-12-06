"""Rows the predictor answers: one per (trip, upcoming stop), with the vehicle's current delay
and, when a model is served, the model's inputs from recorded arrivals (``app.ml.featurize``,
the same code that builds the training samples)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class FeatureRow:
    trip_id: str
    line: str
    stop_id: str
    stop_seq: int
    scheduled_at: datetime
    stops_remaining: int  # stops between the vehicle and this one; 0 when it is the next stop
    current_delay_s: int | None
    # Inputs of the trained model by name; None when the trip has no recorded stop yet.
    model_inputs: dict[str, float] | None = None
    # Why model_inputs is None despite a model being in use (see app.ml.live.PAUSE_*), or None.
    model_pause: str | None = None


@dataclass(frozen=True)
class Target:
    """A stop a trip will call at, with what is known about the vehicle running it."""

    trip_id: str
    line: str
    stop_id: str
    stop_seq: int
    scheduled_at: datetime
    current_delay_s: int | None
    next_stop_seq: int | None
    # Seconds since the vehicle's last report; the model is not used with an old one.
    vehicle_age_s: float | None = None


def live_feature_rows(
    db: Session,
    targets: Sequence[Target],
    now: datetime,
    with_model_inputs: bool = False,
) -> list[FeatureRow]:
    rows = []
    for target in targets:
        remaining = (
            max(target.stop_seq - target.next_stop_seq, 0)
            if target.next_stop_seq is not None
            else 0
        )
        rows.append(
            FeatureRow(
                trip_id=target.trip_id,
                line=target.line,
                stop_id=target.stop_id,
                stop_seq=target.stop_seq,
                scheduled_at=target.scheduled_at,
                stops_remaining=remaining,
                current_delay_s=target.current_delay_s,
            )
        )
    if with_model_inputs and targets:
        rows = _with_model_inputs(db, rows, targets, now)
    return rows


def _with_model_inputs(
    db: Session, rows: list[FeatureRow], targets: Sequence[Target], now: datetime
) -> list[FeatureRow]:
    from .ml.featurize import TargetStop
    from .ml.live import PAUSE_NO_VEHICLE, load_index, model_inputs_with_reasons

    if not any(t.current_delay_s is not None for t in targets):
        # no live vehicle among them: the baseline answers all, nothing to load
        return [replace(row, model_pause=PAUSE_NO_VEHICLE) for row in rows]
    specs = [
        TargetStop(t.trip_id, t.stop_seq, t.stop_id, t.line, t.scheduled_at.timestamp())
        for t in targets
    ]
    index = load_index(
        db,
        sorted({spec.trip_id for spec in specs}),
        sorted({spec.line for spec in specs}),
        sorted({spec.stop_id for spec in specs}),
        now,
    )
    found = model_inputs_with_reasons(
        index,
        specs,
        now,
        [t.current_delay_s for t in targets],
        [t.vehicle_age_s for t in targets],
    )
    return [
        replace(row, model_inputs=inputs, model_pause=pause)
        for row, (inputs, pause) in zip(rows, found, strict=True)
    ]

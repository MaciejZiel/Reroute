"""``GET /api/model``: the served model's card, static, straight from the model file.

Nothing is computed per request and the database is not touched. When the baseline is serving
(no model file, an unpromoted model, an unreadable file) the answer says so.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter

from .predict import get_predictor
from .schemas import CardCoverage, CardInterval, CardScore, ModelCardResponse
from .timeutil import TIMEZONE

router = APIRouter(prefix="/api")

INTERPOLATED = (
    "Delays are interpolated between vehicle reports, and the model is scored against these "
    "derived times, not against a ground-truth feed."
)
TOO_NARROW = 0.02  # an hour whose interval held this much less than promised is named
MONTHS = (
    "January February March April May June July August September October November December"
).split()


def _range_limit(max_stops_ahead: int | None) -> str:
    ahead = f"more than {max_stops_ahead} stops" if max_stops_ahead else "too far"
    return (
        f"Where its inputs are stale or the stop is {ahead} ahead the baseline answers: the "
        "current delay persists."
    )


def _day(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]}"


def _local(iso: str) -> datetime:
    # Window edges fall a few seconds before the minute ("11:59:59" is noon): round to it.
    instant = datetime.fromisoformat(iso.replace("Z", "+00:00")) + timedelta(seconds=30)
    return instant.astimezone(TIMEZONE).replace(second=0, microsecond=0)


def _days_in(dates: list[date], window: dict) -> list[date]:
    """Service days with any part inside the window (a window ending at midnight stops there)."""
    start, end = _local(window["from"]), _local(window["to"])
    last = end.date() if end.time() > time(0) else end.date() - timedelta(days=1)
    return [d for d in dates if start.date() <= d <= last]


def _kinds(dates: list[date]) -> str:
    weekdays = sum(d.weekday() < 5 for d in dates)
    saturdays = sum(d.weekday() == 5 for d in dates)
    sundays = sum(d.weekday() == 6 for d in dates)
    parts = [(weekdays, "weekday"), (saturdays, "Saturday"), (sundays, "Sunday")]
    return ", ".join(f"{n} {name}{'s' if n != 1 else ''}" for n, name in parts if n)


def _data_limit(card: dict) -> str | None:
    data, folds = card.get("data", {}), card.get("folds", {})
    if not data.get("service_dates") or not all(k in folds for k in ("train", "test")):
        return None
    dates = [date.fromisoformat(d) for d in data["service_dates"]]
    first, last = dates[0], dates[-1]
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    missing = [d for d in every if d not in dates]
    text = f"Recorded on {len(dates)} service days from {_day(first)} to {_day(last)} {last.year}"
    if missing:
        names = ", ".join(_day(d) for d in missing)
        text += f"; {names} {'is' if len(missing) == 1 else 'are'} missing"
    unseen = "Winter, school holidays and snow were never recorded."
    try:
        train = _days_in(dates, folds["train"])
        test_from, test_to = _local(folds["test"]["from"]), _local(folds["test"]["to"])
    except (KeyError, ValueError):  # a card from before the folds carried timestamps
        train = []
    if not train:
        return f"{text}. {unseen}"
    text += f". The model was trained on {_day(train[0])} to {_day(train[-1])} ({_kinds(train)})"
    if "early_stop" in folds:
        try:
            early = _days_in(dates, folds["early_stop"])
        except (KeyError, ValueError):
            early = []
        if early:
            text += f", used {', '.join(_day(d) for d in early)} for early stopping"
    hours = round((test_to - test_from).total_seconds() / 3600)
    return (
        f"{text} and was tested on the {hours} hours from {_day(test_from.date())} "
        f"{test_from:%H:%M} to {_day(test_to.date())} {test_to:%H:%M}, which it never saw. "
        f"{unseen}"
    )


def _rounds_limit(card: dict) -> str | None:
    rounds, cap = card.get("rounds"), card.get("max_rounds")
    if not rounds or not cap or any(n < cap for n in rounds.values()):
        return None
    return (
        f"Early stopping never triggered: every quantile head ran the full {cap} rounds, so "
        "more trees might still have helped; the cap, not the data, set the model's size."
    )


def _interval_limit(card: dict) -> str | None:
    calibration = card.get("calibration")
    if not calibration or "coverage" not in calibration:
        return None
    nominal = calibration["nominal"]
    narrow = [
        label
        for label, row in calibration.get("by_hour", {}).items()
        if row.get("enough_data", True)
        and row["coverage"]["value"] <= nominal - TOO_NARROW
        and row["coverage"]["high"] < nominal
    ]
    text = (
        f"The {nominal:.0%} interval held {calibration['coverage']['value']:.1%} of the test "
        "predictions"
    )
    if narrow:
        text += f"; it was too narrow at {', '.join(narrow)} (Warsaw time)"
    return text + "."


def card_limits(card: dict, max_stops_ahead: int | None) -> list[str]:
    """What the model does not know, worked out from its training report (the card)."""
    found = [_data_limit(card), _rounds_limit(card), INTERPOLATED, _interval_limit(card)]
    return [limit for limit in found if limit] + [_range_limit(max_stops_ahead)]


SKIP_CHECKS = ("scheduled (zero delay)", "historical median (line, stop, hour)")


def _interval(value: dict) -> CardInterval:
    return CardInterval(value=value["value"], low=value["low"], high=value["high"])


def _score(name: str, score: dict) -> CardScore:
    return CardScore(
        name=name,
        mae_s=_interval(score["mae"]),
        rmse_s=_interval(score["rmse"]),
        bias_s=score["bias"]["value"],
        mae_by_horizon_s={
            label: row["mae"]["value"] for label, row in score.get("by_horizon", {}).items()
        },
    )


def _coverage(block: dict | None, part: str, window: str, held_out: bool) -> list[CardCoverage]:
    rows = (block or {}).get(part, {})
    return [
        CardCoverage(
            label=label,
            predictions=row["n"],
            coverage=_interval(row["coverage"]),
            held_out=held_out,
            window=window,
        )
        for label, row in rows.items()
        if row.get("enough_data", True)
    ]


def card_response(model) -> ModelCardResponse:
    card = model.card
    data = card.get("data", {})
    folds = card.get("folds", {})
    interval = card.get("interval", {})
    calibration = card.get("calibration")
    hours = _coverage(calibration, "by_hour", "held out", True)
    for key, name in (
        ("calibration_window", "calibration window"),
        ("early_stop_window", "early-stopping window"),
    ):
        hours += _coverage(card.get(key), "by_hour", name, False)
    hours.sort(key=lambda row: (row.label, not row.held_out))
    gain = card.get("gain_vs_best_baseline")
    ridge_gain = card.get("gain_vs_ridge")
    return ModelCardResponse(
        status="model",
        version=model.version,
        kind="LightGBM quantile regression (median and 10%/90% quantiles of the delay change), "
        "evaluated by a pure-Python tree walker",
        promoted=model.promoted,
        trained_at=card.get("trained_at"),
        training_window=(
            {"from": folds["train"]["from"], "to": folds["calibration"]["to"]}
            if "train" in folds and "calibration" in folds
            else None
        ),
        test_window=(
            {"from": folds["test"]["from"], "to": folds["test"]["to"]} if "test" in folds else None
        ),
        data={
            key: data[key]
            for key in (
                "arrivals",
                "trips",
                "lines",
                "stops",
                "first_arrival",
                "last_arrival",
                "span_hours",
                "service_dates",
            )
            if key in data
        },
        sample_counts={name: fold["samples"] for name, fold in folds.items()},
        best_baseline=card.get("best_baseline"),
        gain_vs_best_baseline=_interval(gain) if gain else None,
        gain_vs_ridge=_interval(ridge_gain) if ridge_gain else None,
        scores=[
            _score(name, score)
            for name, score in card.get("scores", {}).items()
            if name not in SKIP_CHECKS
        ],
        interval_nominal=interval.get("nominal"),
        interval_mean_width_s=interval.get("model_mean_width_s"),
        calibration_by_horizon=_coverage(calibration, "by_horizon", "held out", True),
        calibration_by_hour=hours,
        serving_range=model.serving_range or None,
        features=list(model.feature_names),
        limits=card_limits(card, (model.serving_range or {}).get("max_stops_ahead")),
    )


@router.get("/model", response_model=ModelCardResponse, tags=["model"])
def model_card() -> ModelCardResponse:
    """Model version, training window, test metrics and interval calibration (static)."""
    predictor = get_predictor()
    model = getattr(predictor, "model", None)
    if model is None:
        return ModelCardResponse(status="baseline", limits=[_range_limit(None)])
    return card_response(model)

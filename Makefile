# Delay model: pull data, retrain, test. Training needs the `ml` extra (numpy and LightGBM):
# `cd backend && uv sync --extra dev --extra ml`. The server never needs them.
# REROUTE_SSH="ssh -p 8022 user@host" makes `pull` read the collector's database through SSH.

DATA ?= ml-data

.PHONY: ml-pull ml-train ml-test ml-frozen ml-fixtures ml-credibility

ml-pull:
	mkdir -p $(DATA)
	cd backend && ml/pull.sh ../$(DATA)/arrival_events.csv ../$(DATA)/observations.csv

# Writes backend/models/delay_model.json (read by the API on start) and docs/ml/*.
ml-train:
	cd backend && uv run --frozen python -m ml train --events ../$(DATA)/arrival_events.csv \
		--observations ../$(DATA)/observations.csv

ml-test:
	cd backend && uv run --frozen pytest -q -rs tests/test_ml_*.py

# Score the committed model, unchanged, on arrivals after its training window (run make ml-pull first):
# one prediction per 4 minutes of each trip, at most 25,000 per Warsaw day, with a table per day.
ml-frozen:
	cd backend && uv run --frozen python -m ml evaluate-frozen --events ../$(DATA)/arrival_events.csv \
		--observations ../$(DATA)/observations.csv --moment-every 240 --per-day 25000 \
		--out ../docs/ml/frozen_check.md

# Regenerate the committed golden fixtures of the evaluator tests (needs the training libraries).
ml-fixtures:
	cd backend && uv run --frozen python scripts/make_ml_fixtures.py

# Add the ridge comparison and the interval calibration to the stored model's card, without
# retraining (run make ml-pull first). The folds must be the training run's exactly: models
# trained from now on record the pull time in their card and need nothing more; for an older card
# pass KNOWN_UNTIL, the UTC time (ISO 8601) the training data was pulled.
ml-credibility:
	cd backend && uv run --frozen python -m ml credibility --events ../$(DATA)/arrival_events.csv \
		--observations ../$(DATA)/observations.csv $(if $(KNOWN_UNTIL),--known-until $(KNOWN_UNTIL))

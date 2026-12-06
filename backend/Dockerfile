FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .
# The trained delay model; without it the API serves the baseline and logs a warning.
COPY models ./models
ENV DELAY_MODEL_FILE=/app/models/delay_model.json

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

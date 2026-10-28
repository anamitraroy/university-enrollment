FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first so code changes don't invalidate this layer.
# The package itself is not installed: code runs from /app (the working directory).
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && pip install ".[dev]" \
    && pip uninstall -y university-enrollment \
    && rm -rf app build *.egg-info

COPY . .

RUN useradd --create-home --uid 10001 appuser
USER appuser

CMD ["python", "-m", "app.etl.run", "--help"]

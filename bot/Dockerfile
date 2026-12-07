FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Run as an unprivileged user.
RUN groupadd --system bot && useradd --system --gid bot --home-dir /app --no-create-home bot

COPY --chown=bot:bot app ./app

USER bot

# Long polling: no ports exposed.
CMD ["python", "-m", "app.main"]

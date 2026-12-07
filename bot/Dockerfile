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

# Polling: no ports. Webhook mode listens on 8081 (internal network only, behind Nginx).
EXPOSE 8081
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["python", "-m", "app.health"]
CMD ["python", "-m", "app.main"]

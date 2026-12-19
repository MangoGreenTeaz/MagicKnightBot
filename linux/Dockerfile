FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-noto-cjk ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY cdp_browser.py storage.py strategy.py bot.py server_cli.py /app/

VOLUME ["/app/chrome_profile", "/app/logs"]

ENTRYPOINT ["python3", "/app/server_cli.py"]
CMD ["--daemon", "--limit-dmg", "--run-now"]

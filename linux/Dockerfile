FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-noto-cjk ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY cdp_browser.py injected_js.py qr_login.py notifier.py douyu_sign.py qmx_redbag.py storage.py strategy.py bot.py desktop_app.py web_server.py server_cli.py /app/
COPY web /app/web
COPY game_data /app/game_data

VOLUME ["/app/chrome_profile", "/app/logs"]
EXPOSE 8765

ENTRYPOINT ["python3", "/app/server_cli.py"]
CMD ["--web", "--host", "0.0.0.0", "--port", "8765"]

FROM python:3.12-slim
WORKDIR /app
RUN useradd --create-home --uid 10001 workspace && mkdir /data && chown workspace:workspace /data
COPY --chown=workspace:workspace app.py /app/app.py
COPY --chown=workspace:workspace execution.py telegram_channel.py telegram_accounts.py /app/
COPY --chown=workspace:workspace reply_flow.py reply_analysis.py workflow_link.py browseros.py backup.py /app/
RUN pip install --no-cache-dir Telethon==1.46.0
COPY --chown=workspace:workspace initial-config.json /app/initial-config.json
COPY --chown=workspace:workspace static /app/static
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLATFORM_DATA=/data HOST=0.0.0.0 PORT=10000 PLATFORM_CONTAINER=1
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:10000/health', timeout=3)"
CMD ["python", "app.py"]

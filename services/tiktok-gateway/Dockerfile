FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /srv/tiktok
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends tigervnc-standalone-server tigervnc-tools novnc websockify xauth && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir -r requirements.txt \
 && playwright install --with-deps chromium \
 && useradd --create-home --uid 10001 tiktok \
 && install -d -m 0700 -o tiktok -g tiktok /data \
 && chmod -R a+rX /opt/browsers
COPY *.py ./
COPY start.sh ./
CMD ["sh","/srv/tiktok/start.sh"]

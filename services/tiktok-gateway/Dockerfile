FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /srv/tiktok
COPY services/tiktok-gateway/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && playwright install --with-deps chromium \
 && useradd --create-home --uid 10001 tiktok \
 && install -d -m 0700 -o tiktok -g tiktok /data \
 && chmod -R a+rX /opt/browsers
COPY services/tiktok-gateway/*.py ./
COPY services/tiktok-gateway/start.sh ./
CMD ["sh","/srv/tiktok/start.sh"]

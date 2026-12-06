FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY graph.py account.py direct_media.py direct_events.py direct_templates.py direct_store.py direct.py gateway.py phone_evidence.py ./
COPY direct_comments.py comment_routes.py retained_voice.py history_floor.py ./
CMD ["python", "-B", "gateway.py"]

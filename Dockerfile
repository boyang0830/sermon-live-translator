FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py bible_scripture.py ./
COPY static ./static

# Writable logs directory for non-root cloud runtimes (e.g. Hugging Face Spaces UID 1000)
RUN mkdir -p /app/logs && chmod -R 777 /app/logs

ENV HOST=0.0.0.0
ENV PORT=8765
ENV PYTHONUNBUFFERED=1

EXPOSE 8765
EXPOSE 7860

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8765} --proxy-headers --forwarded-allow-ips='*'"]

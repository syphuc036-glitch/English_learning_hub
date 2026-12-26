FROM python:3.10-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY run.py .
COPY backend/ ./backend/
COPY static/ ./static/

ENV HOST=0.0.0.0 \
    PORT=8000 \
    STORAGE_DIR=/data \
    PYTHONUNBUFFERED=1

RUN mkdir -p /data

EXPOSE 8000

CMD ["python", "run.py"]

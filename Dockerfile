FROM python:3.12-slim

WORKDIR /app

# The prototype is standard-library only; no pip install is needed.
COPY prototype/ ./

ENV HOST=0.0.0.0 \
    PORT=8080 \
    RESORT_DB=/data/resort.db \
    PYTHONUNBUFFERED=1

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8080

# Initialise the schema, load the demo rows (idempotent), then serve.
CMD ["sh", "-c", "python -c 'import app; app.init_db()' && (python seed_demo.py || true) && python app.py"]

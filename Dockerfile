FROM python:3.11-slim

WORKDIR /app

ENV HOST=0.0.0.0 \
    PORT=8090 \
    VB_AUTO_SEED=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN pip install --no-cache-dir Pillow

COPY server.py start.sh .env.example README.md DEMO.md PROJECT_STATUS.md EVALUATION_FINDINGS.md TECHNICAL_EXPLANATION.md SUBMISSION_FORM.md ./
COPY vb ./vb
COPY static ./static
COPY tests ./tests
COPY scripts ./scripts
COPY fixtures ./fixtures
COPY sample_outputs ./sample_outputs
COPY validation_evidence ./validation_evidence

RUN mkdir -p /app/data /app/fixtures/private && chmod -R 777 /app/data /app/fixtures/private && chmod +x /app/start.sh

EXPOSE 8090

CMD ["python3", "server.py"]

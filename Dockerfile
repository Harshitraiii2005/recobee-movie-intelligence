# Container for the Streamlit dashboard: the deployment path to AWS App Runner or GCP Cloud Run (both run one
# container on a port). It serves the committed processed data, reports and model; no secrets are baked in
# (MONGO_URI / LLM_PROVIDER come from the runtime environment). Build and run: make docker-run -> http://localhost:8501
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ src/
COPY configs/ configs/
COPY dashboard/ dashboard/
COPY data/processed/ data/processed/
COPY reports/ reports/
COPY models/ models/

# Run as an unprivileged user; it owns /app because load_config() creates the configured data folders.
RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4)"
CMD ["streamlit", "run", "dashboard/app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]

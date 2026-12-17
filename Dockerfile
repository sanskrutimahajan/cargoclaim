# One image, three entry points: the Streamlit UI (default), the REST API and the MCP server (command overrides). See docker-compose.yml.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    CARGOCLAIM_DATA_DIR=/data CARGOCLAIM_ENV=prod
ARG BUILD_SHA=dev
ENV BUILD_SHA=${BUILD_SHA}

RUN useradd --create-home --uid 1000 app && mkdir /data && chown app /data
WORKDIR /app
COPY requirements-runtime.txt .
RUN pip install -r requirements-runtime.txt
COPY --chown=app . .

USER app
VOLUME ["/data"]
EXPOSE 8501 8000 8100
# PORT is injected by most platforms (Cloud Run, Render, Heroku); Hugging Face Spaces uses 7860 (set PORT=7860 there).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request as u;p=os.environ.get('PORT','8501');u.urlopen(f'http://127.0.0.1:{p}/_stcore/health',timeout=4)"
CMD ["sh", "-c", "streamlit run app.py --server.port=${PORT:-8501} --server.address=0.0.0.0 --server.headless=true"]

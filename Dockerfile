# Second Line in one image: FastAPI app + Jinja UI, embedded Qdrant on the /data volume (or QDRANT_URL for a server).
# Build: docker build -t secondline .     Run: docker run -p 8790:8790 -v secondline-data:/data --env-file .env secondline
# The port comes from PORT (default 8790); free hosts such as Render set it. An empty /data is seeded from demo/seed/
# on the first boot (see secondline/seed.py), so a host without a persistent disk still shows the demo run.
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SECONDLINE_DATA_DIR=/data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY secondline/ secondline/
COPY policy/ policy/
COPY demo/ demo/
COPY templates/ templates/
COPY static/ static/
# pre-download the embedding models so the first request does not wait on the Hugging Face hub
RUN python -c "from secondline.retrieval import FastEmbedder; FastEmbedder()" || echo "embedding models not cached; the app will fall back to the hash embedder"
RUN mkdir -p /data
VOLUME ["/data"]
ENV PORT=8790
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT','8790')}/api/health\")" || exit 1
CMD ["sh", "-c", "exec uvicorn secondline.api:app --host 0.0.0.0 --port ${PORT:-8790}"]

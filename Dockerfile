# Full-stack production container (FastAPI + InsightFace + built React frontend)
# Tuned for 512 MB free-tier containers (Render Free, Koyeb Free, etc.)
FROM node:22-slim AS frontend-build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html postcss.config.js tailwind.config.js vite.config.js ./
COPY src ./src
RUN npm run build

FROM python:3.13-slim
WORKDIR /app

ENV HOME=/app \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    MALLOC_ARENA_MAX=2 \
    INSIGHTFACE_MODEL=buffalo_s \
    INSIGHTFACE_DET_SIZE=480 \
    PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
        libsm6 \
        libx11-6 \
        libxcb1 \
        libxext6 \
        libxrender1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Pre-download lightweight buffalo_s models at build time and strip unused 3D/genderage ONNX weights (~21 MB total kept)
RUN python -c "from insightface.utils.storage import ensure_available; ensure_available('models', 'buffalo_s', root='/app/.insightface')" \
    && rm -f /app/.insightface/models/buffalo_s/1k3d68.onnx \
             /app/.insightface/models/buffalo_s/genderage.onnx \
             /app/.insightface/models/buffalo_s.zip

COPY backend ./backend
COPY --from=frontend-build /app/dist ./dist

EXPOSE 8000

CMD ["sh", "-c", "python -m uvicorn backend.main:app --host 0.0.0.0 --port ${PORT} --workers 1"]

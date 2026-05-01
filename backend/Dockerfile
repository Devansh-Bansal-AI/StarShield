# =============================================================================
# StarShield AI — Backend Dockerfile (Multi-Stage Production Build)
# =============================================================================
# Stage 1 (builder):  Install Python dependencies into an isolated prefix.
# Stage 2 (runtime):  Copy only the installed packages + app code.
#                      Pre-downloads the Sentence-BERT model at build time
#                      so production containers never hit HuggingFace on boot.
#
# Build context: Project root (.)
#   docker build -f backend/Dockerfile .
# =============================================================================

# ---------------------------------------------------------------------------
# Stage 1: Dependency Builder
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

WORKDIR /build

# Install build-time system dependencies required by some Python packages
# (e.g., faiss-cpu needs libgomp, numpy needs gcc for certain wheels).
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .

# Install all Python packages into a clean prefix for later COPY.
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# ---------------------------------------------------------------------------
# Stage 2: Production Runtime
# ---------------------------------------------------------------------------
FROM python:3.11-slim

# Runtime system dependency: libgomp is required by FAISS at runtime.
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Create a non-root user for security hardening.
# ML workloads should never run as root in production.
RUN groupadd --system starshield && \
    useradd --system --gid starshield --create-home starshield

# Copy installed Python packages from builder stage.
COPY --from=builder /install /usr/local

# Copy application source code.
# Both `backend/` and `detection_engine/` are needed — the detection service
# imports engines via `from detection_engine.semantic_engine import ...`.
COPY backend/ ./backend/
COPY detection_engine/ ./detection_engine/

# Pre-download the Sentence-BERT model into the image layer.
# This avoids a 90MB download on every container start and eliminates
# a hard dependency on HuggingFace availability at runtime.
#
# The model is cached to /home/starshield/.cache/... (the non-root user's home).
RUN python -c "\
from sentence_transformers import SentenceTransformer; \
model = SentenceTransformer('all-MiniLM-L6-v2'); \
print(f'Model loaded: {model.get_sentence_embedding_dimension()}d embeddings')"

# Ensure the non-root user owns the app directory and the model cache.
RUN chown -R starshield:starshield /app /home/starshield

# Add the project root to PYTHONPATH so `from detection_engine.x import Y`
# and `from backend.x import Y` both resolve correctly.
ENV PYTHONPATH=/app

# Switch to non-root user.
USER starshield

EXPOSE 8000

# Health check — uses Python's stdlib to avoid installing curl.
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

# Production entry point.
# --workers=1 because the ProcessPoolExecutor inside the app handles
# parallelism for CPU-bound ML tasks. Multiple Uvicorn workers would
# multiply memory usage from the SBERT model with no throughput gain.
CMD ["uvicorn", "backend.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--loop", "uvloop", \
     "--http", "httptools", \
     "--log-level", "info"]

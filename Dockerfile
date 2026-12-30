# digital-twins reference image (1.1.0)
# Base: python:3.11-slim (image-reference form — passes the portability guard;
#       matches the package's requires-python >= 3.11).
# Install: PEP 517 hatchling build via pip install .
# Expose: digital-twins console script.
# Host-neutral: no host paths, no python3.N host-pin shorthand.
# Provenance: build with --build-arg GIT_SHA=$(git rev-parse HEAD) and the
# image carries org.opencontainers.image.revision for traceability.

FROM python:3.11-slim

ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.title="digital-twins" \
      org.opencontainers.image.description="digital-twins knowledge ingestion package"

# OCR fallback for uploaded PDFs (ingest/onshot.py): tesseract with
# Chinese + English data for fonts lacking a ToUnicode CMap.
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# Install build dependencies for any compiled wheels, then remove them.
RUN pip install --no-cache-dir --upgrade pip

# Copy the package source and install via the hatchling build backend.
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .[local-embedding]

# Agent-session dependencies (dsh zstd decompression, hermes CLI).
RUN pip install --no-cache-dir zstandard hermes-agent

# The package's state directory (KB_STATE_DIR default resolves here at runtime;
# the config layer sets the actual path — this is just a writable volume mount
# point, not a host path).
VOLUME ["/data"]

# Expose the digital-twins console script (installed by pip install .).
ENTRYPOINT ["digital-twins"]
CMD ["--help"]

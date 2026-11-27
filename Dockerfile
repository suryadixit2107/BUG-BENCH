# BugBench API / dashboard image.
#   docker build -t bugbench .
#
# Note: inside this container there is no Docker daemon, so the Docker sandbox is
# unavailable and untrusted submissions are refused (trusted baseline/reference
# runs execute locally and are labelled as such). For sandboxed evaluation of
# untrusted code, run the API on a host with Docker (see README).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY dashboard ./dashboard
COPY scripts ./scripts
COPY benchmark_tasks ./benchmark_tasks
COPY pyproject.toml README.md ./

RUN useradd --create-home --uid 1000 bugbench && mkdir -p data reports submissions && chown -R bugbench /app/data /app/reports /app/submissions
USER bugbench

EXPOSE 8000 8501
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

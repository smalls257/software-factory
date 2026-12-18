FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

RUN apt-get update && apt-get install -y --no-install-recommends \
    git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Root here meant any code the API could make the service run (F-06) owned the container.
RUN useradd --system --create-home --uid 10001 contextsvc \
    && mkdir -p /var/cache/factory-registry && chown contextsvc /var/cache/factory-registry
USER contextsvc

# Its own init (src/container_init.py), not docker-init: docker-init is dumpable and holds the whole container
# environment, which a same-uid stdio MCP child could read from /proc/1/environ (F-06).
ENTRYPOINT ["python", "-m", "src.container_init"]
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8090"]

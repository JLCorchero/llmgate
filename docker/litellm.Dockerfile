FROM ghcr.io/berriai/litellm:v1.114.0@sha256:083269b7619034e75be8fbbd04aa05abadcdd509cc48b786338bd81bf5754ab4

USER root

WORKDIR /tmp/llmgate-build

RUN /app/.venv/bin/python3 -m ensurepip --upgrade \
    && /app/.venv/bin/python3 -m pip install --no-cache-dir \
        presidio-analyzer==2.2.366 \
        spacy==3.8.21

COPY pyproject.toml README.md ./
COPY src ./src
COPY policies ./policies

RUN /app/.venv/bin/python3 -m pip install --no-cache-dir --no-deps . \
    && mkdir -p /app/policies \
    && cp policies/pii.yaml /app/policies/pii.yaml \
    && rm -rf /tmp/llmgate-build

ENV LLMGATE_PII_POLICY=/app/policies/pii.yaml

USER nonroot
WORKDIR /app

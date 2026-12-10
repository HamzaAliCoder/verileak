# Container image for VeriLeak, built from the released PyPI package.
#   docker run --rm -v "$PWD:/work:ro" ghcr.io/hamzaalicoder/verileak verify . --expected-file expected.txt
FROM python:3.13-slim

ARG VERILEAK_VERSION
LABEL org.opencontainers.image.title="VeriLeak" \
      org.opencontainers.image.description="Find what redaction missed: fail-closed check that sensitive values are really gone from PDF, DOCX, JSON, CSV and text files." \
      org.opencontainers.image.source="https://github.com/HamzaAliCoder/verileak" \
      org.opencontainers.image.documentation="https://hamzaalicoder.github.io/verileak/" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="${VERILEAK_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN test -n "${VERILEAK_VERSION}" \
 && pip install "verileak==${VERILEAK_VERSION}" \
 && useradd --create-home --uid 10001 verileak

USER verileak
WORKDIR /work
ENTRYPOINT ["verileak"]
CMD ["--help"]

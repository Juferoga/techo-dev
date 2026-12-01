FROM python:3.12.16-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

FROM scratch AS contracts

FROM base AS test
COPY requirements-test.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check --requirement requirements-test.txt
COPY . .
COPY --from=contracts / /contracts/
ENV TECHO_CONTRACTS_DIR=/contracts
RUN python -m unittest discover --verbose --start-directory tests --top-level-directory .

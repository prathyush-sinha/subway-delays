# One image for the prediction service and the web app.
FROM python:3.12-slim

# LightGBM needs this library.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.14.0
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-default-groups --group service --group web --no-install-project --no-cache
COPY .streamlit ./.streamlit
COPY src ./src
RUN uv sync --frozen --no-default-groups --group service --group web --no-cache

ENV PATH=/app/.venv/bin:$PATH HOME=/tmp
USER nobody

FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.14.0
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY src ./src
RUN uv sync --frozen --no-default-groups --no-editable

USER nobody
CMD ["/app/.venv/bin/python", "-m", "subway_delays.recorder"]

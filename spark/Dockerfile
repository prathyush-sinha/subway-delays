# Spark needs Java. Copy it from the official Java image.
FROM eclipse-temurin:21-jre AS java

FROM python:3.12-slim
COPY --from=java /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk PATH=/opt/java/openjdk/bin:/app/.venv/bin:$PATH

RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-default-groups --group spark --group dev --no-install-project --no-cache

# compose.yaml connects the code folder, so a change in the code needs no new build.
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1

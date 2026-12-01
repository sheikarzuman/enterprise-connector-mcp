FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY data/vendor_sla_policy.md ./data/vendor_sla_policy.md
COPY docker-entrypoint.sh .

# Least privilege: run as non-root, only /app/data is writable
RUN useradd --system --uid 10001 mcp \
    && chmod +x docker-entrypoint.sh \
    && chown -R mcp /app/data
USER mcp

ENV ENTERPRISE_DB=/app/data/enterprise.db
ENTRYPOINT ["./docker-entrypoint.sh"]

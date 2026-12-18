FROM python:3.12-slim
WORKDIR /app
COPY intelligence/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
ADD --chmod=0444 https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /app/rds-ca.pem
ENV PGSSLROOTCERT=/app/rds-ca.pem
COPY intelligence/ ./intelligence/
COPY shared/schemas/proposal.schema.json ./shared/schemas/proposal.schema.json
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "intelligence.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--ws", "none", "--no-access-log"]

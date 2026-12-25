FROM python:3.13-slim
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY . .
RUN useradd --create-home appuser
USER appuser
CMD ["uvicorn", "ledger.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

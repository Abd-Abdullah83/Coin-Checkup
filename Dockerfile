# Coin Checkup API + lite page. Build:  docker build -t coin-checkup .   Run:  docker run -p 8000:8000 coin-checkup
# Python 3.14 is the version the models were built with.
FROM python:3.14-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api ./api
COPY src ./src
COPY models_v3 ./models_v3
COPY web ./web

EXPOSE 8000
# Hosts such as Render pass the port in $PORT
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

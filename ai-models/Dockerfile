FROM python:3.11-slim

WORKDIR /app

# Copy slim requirements and install (no matplotlib/seaborn to save memory)
COPY requirements-slim.txt .
RUN pip install --no-cache-dir -r requirements-slim.txt

# Copy all project files (models, data, api)
COPY . .

# Render injects $PORT at runtime (default 10000)
EXPOSE 10000

# Shell form so $PORT env var is expanded at runtime
CMD gunicorn predict_api:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --timeout 120 --preload

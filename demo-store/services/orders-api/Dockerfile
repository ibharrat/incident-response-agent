# Recipe for the orders-api image.

# Start from an official, small Python image (Debian Linux + Python).
FROM python:3.13-slim

# Print logs immediately (no buffering) and don't write .pyc files.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install libraries BEFORE copying the code. Docker caches each step: if only
# main.py changes, this slow install step is reused instead of re-run.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

# Don't run as root inside the container: if the app were compromised,
# the attacker would have far fewer permissions.
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
# 0.0.0.0 = accept connections from other containers, not just from inside this one.
# --no-access-log: jsonlog.py writes the request lines instead.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

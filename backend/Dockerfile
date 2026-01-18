# Use official Python image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install system dependencies (DB drivers, build tools)
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    default-libmysqlclient-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first (better Docker caching)
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY . .

# IMPORTANT: Elastic Beanstalk listens on port 80
EXPOSE 80

# Start FastAPI app using Gunicorn + Uvicorn workers
CMD ["gunicorn", "main:app","--bind", "0.0.0.0:80","--workers", "2","--worker-class", "uvicorn.workers.UvicornWorker","--timeout", "300","--access-logfile", "-","--error-logfile", "-"]
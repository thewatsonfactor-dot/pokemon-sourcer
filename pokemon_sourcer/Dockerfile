FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

# Copy app code
COPY web.py .
COPY db/ db/
COPY scorer/ scorer/
COPY alerts/ alerts/
COPY .env .env

# Port Cloud Run sends traffic to
ENV PORT=8080

EXPOSE 8080

# Use gunicorn for production
CMD exec gunicorn --bind :$PORT --workers 2 --timeout 120 web:app

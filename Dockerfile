FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py settings.py .
COPY templates ./templates
COPY static ./static
RUN mkdir -p /app/data /app/output
ENV OUTPUT_DIR=/app/output DASHBOARD_DATA_DIR=/app/data HOST=0.0.0.0 PORT=8989
EXPOSE 8989
CMD ["python", "app.py"]

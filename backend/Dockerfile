FROM python:3.12-slim
# Tesseract with English + Hindi for the seizure memo; ExifTool for the EXIF thumbnail check.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin libimage-exiftool-perl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ /app/backend/
# The synthetic cases ship in data/ (rendered once, byte-identical); not regenerated here because
# the seizure memo's Hindi text needs a Devanagari font the slim image does not carry.
COPY data/ /app/data/
ENV SR_DB=/app/var/samay.db SR_UPLOAD_ROOT=/app/var/uploads PORT=8000
EXPOSE 8000
# Render and similar hosts set $PORT; locally it is 8000.
CMD python -m uvicorn samay.api.main:app --app-dir /app/backend --host 0.0.0.0 --port ${PORT}

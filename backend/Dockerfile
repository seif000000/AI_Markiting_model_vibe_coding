FROM python:3.11-slim

# ffmpeg is needed by the media pipeline (Whisper / MoviePy)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-media.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Media/video deps (heavy — Whisper/torch). Comment out to skip Video Studio.
RUN pip install --no-cache-dir -r requirements-media.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

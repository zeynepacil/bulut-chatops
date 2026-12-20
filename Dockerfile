FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN useradd --create-home --uid 10001 bot

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY chatops ./chatops
COPY config ./config

# root olmayan kullanıcıyla çalış
USER bot
CMD ["python", "-m", "chatops"]

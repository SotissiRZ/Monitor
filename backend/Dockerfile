FROM python:3.13-alpine
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 TZ=Africa/Casablanca
RUN apk add --no-cache tzdata
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY plateformes.yml .
COPY app ./app
# Hôte vide : écoute en IPv4 et IPv6, nécessaire au réseau privé de Railway.
# Un seul processus : la boucle de surveillance ne doit pas tourner en double.
CMD ["sh", "-c", "exec uvicorn app.main:app --host '' --port ${PORT:-8000} --no-access-log"]

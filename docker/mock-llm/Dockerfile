FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app
COPY server.py /app/server.py

EXPOSE 8080
# Sin privilegios: el servidor no escribe en disco y escucha en un puerto alto.
USER 65534:65534
CMD ["python3", "/app/server.py"]

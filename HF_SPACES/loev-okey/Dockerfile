FROM python:3.12-slim

WORKDIR /app
COPY okey_engine.py server.py /app/
COPY ui/index.html /app/ui/index.html

RUN useradd -m -u 1000 user && mkdir -p /tmp/okey_data && chown -R user:user /app /tmp/okey_data
USER user

ENV HOST=0.0.0.0
ENV PORT=7860
ENV DATA_DIR=/tmp/okey_data
ENV PYTHONUNBUFFERED=1

EXPOSE 7860
CMD ["python", "-u", "/app/server.py"]

FROM alpine:3.20

WORKDIR /app
COPY loev_engine /app/loev_engine
COPY models/loev_v1.nnue /app/models/loev_v1.nnue
COPY ui/index.html /app/ui/index.html

RUN chmod +x /app/loev_engine && adduser -D -u 1000 user && chown -R user:user /app
USER user

EXPOSE 7860
CMD ["/app/loev_engine", "serve", "--host", "0.0.0.0", "--port", "7860", "--tt-mb", "128", "--max-threads", "2", "--ui", "/app/ui/index.html", "--nnue", "/app/models/loev_v1.nnue"]

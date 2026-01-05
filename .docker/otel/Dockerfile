FROM amazon/aws-otel-collector:v0.46.0

COPY otel-collector-config.yaml /etc/otel/otel-collector-config.yaml

ENV AWS_REGION=eu-central-1

EXPOSE 4317 4318

CMD ["--config=/etc/otel/otel-collector-config.yaml"]
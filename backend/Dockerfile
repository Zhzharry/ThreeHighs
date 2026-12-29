ARG BASE_REGISTRY=docker.io/library
FROM ${BASE_REGISTRY}/python:3.12-slim

WORKDIR /app

COPY requirements*.txt ./
ARG INSTALL_OCR=true
ARG INSTALL_INTELLIGENCE=true
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && \
    pip install --no-cache-dir -r requirements.txt
RUN if [ "$INSTALL_INTELLIGENCE" = "true" ]; then \
      pip install --no-cache-dir -r requirements-intelligence.txt; fi

RUN if [ "$INSTALL_OCR" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && \
      pip install --no-cache-dir -r requirements-ocr.txt; fi

COPY . .

RUN sed -i 's/\r$//' /app/docker-entrypoint.sh && chmod +x /app/docker-entrypoint.sh

EXPOSE 5000

CMD ["/app/docker-entrypoint.sh"]

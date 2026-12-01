FROM python:3.15-slim
RUN pip install --no-cache-dir openpyxl==3.1.5 \
 && useradd --uid 10001 --create-home agent \
 && mkdir /workspace && chown 10001:10001 /workspace
USER 10001:10001
WORKDIR /workspace

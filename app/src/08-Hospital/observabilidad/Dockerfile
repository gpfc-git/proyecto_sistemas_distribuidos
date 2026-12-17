FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY dev ./dev
RUN python app/src/08-Hospital/observabilidad/preparar_vendor.py \
    && useradd --create-home app \
    && mkdir /data /observacion \
    && chown app:app /data /observacion
USER app

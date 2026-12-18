FROM python:3.11-slim AS runtime
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM runtime AS export
RUN pip install --no-cache-dir torch==2.6.0+cpu --extra-index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir onnx==1.17.0
COPY export_onnx.py .
RUN python export_onnx.py --output /app/artifacts

FROM runtime AS serving
COPY export_onnx.py service.py bentofile.yaml ./
COPY --from=export /app/artifacts/ /app/artifacts/
EXPOSE 3001
CMD ["bentoml", "serve", "service:TacticalEncoder", "--host", "0.0.0.0", "--port", "3001"]

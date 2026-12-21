FROM python:3.11-slim
WORKDIR /app
COPY services/xpass_scorer/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY ml/__init__.py ml/xpass_features.py ./ml/
COPY services/xpass_scorer/service.py services/xpass_scorer/bentofile.yaml ./
ENV PYTHONPATH=/app
EXPOSE 3003
CMD ["bentoml", "serve", "service:XPassScorer", "--host", "0.0.0.0", "--port", "3003"]

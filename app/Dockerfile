# Streamlit dashboard for Cloud Run.  Build context = app/ :
#   gcloud run deploy trauma-dashboard --source app --region us-central1 --allow-unauthenticated \
#     --set-secrets SF_PRIVATE_KEY=trauma-app-key:latest \
#     --set-env-vars SF_ACCOUNT=<account>,SF_USER=TRAUMA_APP
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY .streamlit/config.toml .streamlit/config.toml
ENV PORT=8080
CMD streamlit run app.py --server.port=$PORT --server.address=0.0.0.0 --server.headless=true

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY flight_concierge ./flight_concierge
COPY RomeWatch ./RomeWatch

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MIN_DEPART_DATE=2027-03-01 \
    FLIGHT_DB_PATH=/app/data/flights.db \
    DASHBOARD_OUT_DIR=/app/docs

EXPOSE 8501

CMD ["streamlit", "run", "flight_concierge/dashboard_app.py", "--server.port=8501", "--server.address=0.0.0.0"]

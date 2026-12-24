FROM apache/airflow:3.1.0

RUN pip install --no-cache-dir "apache-airflow==3.1.0" "clickhouse-connect==0.8.8"
COPY start.sh /opt/airflow/start.sh
CMD ["bash", "/opt/airflow/start.sh"]

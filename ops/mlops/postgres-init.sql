-- Executado pelo PostgreSQL só na primeira subida, quando o volume de dados ainda está vazio.
-- O banco da aplicação (motionlab) é criado pela própria imagem, a partir de POSTGRES_DB; as
-- tabelas dele são criadas pelo consumidor MQTT (ml/database.py).
CREATE DATABASE airflow;
CREATE DATABASE mlflow;

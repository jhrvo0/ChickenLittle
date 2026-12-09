#!/bin/zsh
# MotionLab: sobe TUDO para a apresentação com dois cliques.
#   Docker: MQTT, PostgreSQL, Airflow (:8081), MLflow (:5000), API (:8768), dashboard DEMO (:8767)
#   Mac:    dashboard da placa (:8777), ligado à API do Docker e conectado sozinho à ESP32
cd /Users/antoniopaesdeandrade/ChickenLittle || exit 1
export MOTIONLAB_AIRFLOW_PORT=8081          # a 8080 é usada por outro projeto
caffeinate -dimsu -w $$ &                    # o Mac não dorme enquanto esta janela estiver aberta

ok()   { print -P "%F{green}✔%f $1"; }
wait_url() { for i in {1..${3:-90}}; do curl -s -o /dev/null --max-time 2 "$1" && { ok "$2"; return 0; }; sleep 2; done; print -P "%F{red}✘%f $2 não respondeu"; return 1; }

echo "== Docker"
open -ga Docker
for i in {1..90}; do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 && ok "Docker no ar" || { print -P "%F{red}✘%f Docker não subiu"; exit 1; }

echo "== Stack (MQTT, banco, Airflow, MLflow, API)"
docker compose up -d --build 2>&1 | grep -v -E "^ *(#|=>)" | tail -15
wait_url http://127.0.0.1:8768/health "API de inferência (8768)"
wait_url http://127.0.0.1:5000 "MLflow (5000)"

echo "== Dashboard da placa (8777)"
if ! lsof -iTCP:8777 -sTCP:LISTEN >/dev/null 2>&1; then
  .venv/bin/python -m terminal.web --port 8777 --ml-api-url http://127.0.0.1:8768 --serial-port auto &
fi
wait_url http://127.0.0.1:8777/ "Dashboard da placa (8777)" 30
ls /dev/cu.usbserial* >/dev/null 2>&1 && ok "Placa no USB: $(ls /dev/cu.usbserial* | head -1)" || print -P "%F{yellow}!%f Placa não encontrada: confira o cabo de dados, direto no Mac (ela conecta sozinha quando aparecer, por 30 s; depois, pela interface)"

# Slides: o endereço fica em docs/apresentacao/.slides-url (local, fora do Git).
SLIDES_URL=$(cat docs/apresentacao/.slides-url 2>/dev/null)
open -a "Google Chrome" ${SLIDES_URL:+"$SLIDES_URL"} "http://127.0.0.1:8777/#intelligence" "http://127.0.0.1:5000/" "file:///Users/antoniopaesdeandrade/ChickenLittle/docs/apresentacao/Roteiro_Apresentacao_MotionLab.pdf"

echo "== Airflow (8081): abre quando o primeiro treino terminar (~2 a 5 min)"
if wait_url http://127.0.0.1:8081/api/v2/monitor/health "Airflow (8081)" 180; then open -a "Google Chrome" "http://127.0.0.1:8081/"; fi

echo; ok "Tudo pronto. Deixe esta janela aberta (Ctrl+C encerra o dashboard da placa; o Docker continua)."
wait

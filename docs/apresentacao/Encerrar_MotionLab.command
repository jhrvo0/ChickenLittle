#!/bin/zsh
# MotionLab: desliga tudo o que o Apresentacao_MotionLab.command ligou.
cd /Users/antoniopaesdeandrade/ChickenLittle || exit 1
echo "== Dashboard da placa (8777)"
pkill -f "terminal.web --port 8777" && echo "✔ encerrado" || echo "· já estava desligado"
echo "== Stack Docker"
docker compose down 2>&1 | tail -3
echo "== Docker Desktop"
docker desktop stop >/dev/null 2>&1 || osascript -e 'quit app "Docker"'
echo; echo "✔ Tudo desligado. Os dados ficam guardados para a próxima vez. Pode fechar esta janela."

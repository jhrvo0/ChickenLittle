# Dataset bootstrap do MotionLab

`motionlab_bootstrap.csv` é o dataset inicial do projeto. Ele alimenta a análise exploratória, o treinamento e a validação dos modelos de gestos.

| | |
|---|---|
| Leituras | 4.303 |
| Participantes | 12 simulados (`sim_p01` a `sim_p12`), com 2 sessões cada (24 sessões) |
| Classes | `NEUTRAL` (2.357), `APPROACH` (655), `RETREAT` (641) e `HOLD` (650) |
| Período de amostragem | 70 ms, o mesmo do firmware, com variação de ±4 ms |
| Origem | **simulada**: `ml/collection/synthetic.py`, semente 42 |
| Gerado em | 30/11/2026 |
| SHA-256 do conteúdo | `38ad556df19ea33e45302984c9d817dee8d713fd1f186167c29d15a34235e6bb` |

O hash é o de `ml.experiment.dataset_digest`, calculado sobre os registros e não sobre os bytes do arquivo. Um teste automático confere que o arquivo versionado continua com esse hash.

## Colunas

| Coluna | Significado |
|---|---|
| `participant_id` | participante simulado |
| `session_id` | sessão de coleta; cada participante tem duas |
| `sample_idx` | índice da leitura dentro da sessão |
| `ts_ms` | instante da leitura, em ms desde o início da sessão |
| `label` | gesto em execução (variável alvo) |
| `distance_cm` | distância medida pelo ultrassom (HC-SR04), em cm; vazio quando não houve eco |
| `valid_ultrasonic` | `False` quando o ultrassom não recebeu eco |
| `ir_detected` | `True` quando o infravermelho (TCRT5000) detectou a mão |
| `pot_norm` | potenciômetro de uma versão anterior do hardware; fixo em 0,5 |
| `data_origin` | origem do dado: `synthetic_simulator` ou `real_hardware` |
| `captured_at_iso` | data e hora de geração da sessão |

## Como usar

- Análise exploratória e preparação: [`notebooks/01_eda_bootstrap.ipynb`](../../notebooks/01_eda_bootstrap.ipynb).
- Experimento completo, a partir da raiz do repositório:

```
python -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
```

## Como foi gerado

```
python -m ml.collection --generate-synthetic-corpus --output-dir data/raw/synthetic
python -c "from ml.preprocessing.windowing import load_raw_records_from_path as load; from ml.collection.collector import save_session_csv as save; save(sorted(load('data/raw/synthetic'), key=lambda r: (r.session_id, r.sample_idx)), 'data/bootstrap/motionlab_bootstrap.csv')"
```

O gerador é determinístico, exceto pela coluna `captured_at_iso`. Gerar de novo produz as mesmas leituras com outro carimbo de data e, portanto, outro hash. Por isso a referência é o arquivo versionado.

## Limites

Os dados são simulados: descrevem o simulador, não pessoas nem o hardware. As limitações estão detalhadas na seção 8 do notebook de EDA. Sessões reais, quando coletadas, ficam em `data/raw/real/` e formam uma coorte separada (veja `docs/real_data_collection_guide.md`).

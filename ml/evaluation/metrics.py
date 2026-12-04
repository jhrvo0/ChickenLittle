"""Cálculo de métricas estatísticas, latência, footprint para ESP32 e eventos contínuos."""

from __future__ import annotations

import io
import time
from collections import defaultdict
from typing import Any, Sequence

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

from ml.evaluation.stabilizer import EventStabilizer
from ml.schemas import CORE_GESTURE_CLASSES, FEATURE_NAMES, StabilizerConfig, WindowSample


def estimate_esp32_memory(
    estimator: Any,
    class_names: Sequence[str] = CORE_GESTURE_CLASSES,
) -> dict[str, int]:
    """Estima o footprint de Flash e SRAM do modelo para execução no ESP32."""
    buf = io.BytesIO()
    joblib.dump(estimator, buf)
    serialized_bytes = len(buf.getvalue())

    model_type = type(estimator).__name__

    # 1. RuleBaselineModel
    if "RuleBaseline" in model_type:
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": 512,
            "estimated_esp32_sram_bytes": 64,
        }

    # 2. DecisionTreeClassifier
    if hasattr(estimator, "tree_"):
        node_count = int(estimator.tree_.node_count)
        # Cada nó em C++ requer ~24 bytes (arrays estáticos const em Flash)
        flash_bytes = node_count * 24
        sram_bytes = 128  # Pilha rasa e variáveis locais de percurso
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": flash_bytes,
            "estimated_esp32_sram_bytes": sram_bytes,
        }

    # 3. RandomForestClassifier
    if hasattr(estimator, "estimators_"):
        total_nodes = sum(int(t.tree_.node_count) for t in estimator.estimators_)
        flash_bytes = (total_nodes * 24) + 256
        sram_bytes = 256  # Votação acumulada dos estimadores
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": flash_bytes,
            "estimated_esp32_sram_bytes": sram_bytes,
        }

    # 4. Pipeline com MLPClassifier ou MLPClassifier direto
    mlp = None
    if hasattr(estimator, "named_steps") and "mlp" in estimator.named_steps:
        mlp = estimator.named_steps["mlp"]
    elif hasattr(estimator, "coefs_"):
        mlp = estimator

    if mlp is not None and hasattr(mlp, "coefs_"):
        n_features = len(FEATURE_NAMES)
        n_weights = sum(w.size for w in mlp.coefs_)
        n_biases = sum(b.size for b in mlp.intercepts_)
        # Pesos float32 (4 bytes cada) + parâmetros de normalização do scaler (mean e std: 2 * 11 * 4)
        flash_bytes = int((n_weights + n_biases + 2 * n_features) * 4)

        layer_widths = [n_features] + list(mlp.hidden_layer_sizes) + [len(class_names)]
        max_layer_width = max(layer_widths)
        # Buffers ping-pong float32 para ativações consecutivas + overhead
        sram_bytes = int((max_layer_width * 2) * 4 + 128)
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": flash_bytes,
            "estimated_esp32_sram_bytes": sram_bytes,
        }

    # 5. Modelo linear (regressão logística), direto ou em Pipeline com padronização
    linear = estimator.named_steps.get("logreg") if hasattr(estimator, "named_steps") else estimator
    if linear is not None and hasattr(linear, "coef_"):
        n_features = len(FEATURE_NAMES)
        # Coeficientes e interceptos float32 + média e desvio do scaler para as 11 features
        flash_bytes = int((linear.coef_.size + linear.intercept_.size + 2 * n_features) * 4)
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": flash_bytes,
            "estimated_esp32_sram_bytes": int(len(class_names) * 4 + 64),
        }

    # 6. KNN, direto ou em Pipeline: a inferência exige guardar todo o conjunto de treino
    knn = estimator.named_steps.get("knn") if hasattr(estimator, "named_steps") else estimator
    if knn is not None and hasattr(knn, "n_samples_fit_"):
        n_features = len(FEATURE_NAMES)
        n_samples = int(knn.n_samples_fit_)
        # Exemplos em float32, um rótulo de 1 byte por exemplo e os parâmetros do scaler
        flash_bytes = int(n_samples * n_features * 4 + n_samples + 2 * n_features * 4)
        return {
            "serialized_bytes": serialized_bytes,
            "estimated_esp32_flash_bytes": flash_bytes,
            "estimated_esp32_sram_bytes": int(knn.n_neighbors * 8 + 128),
        }

    # Estimativa genérica de contingência
    return {
        "serialized_bytes": serialized_bytes,
        "estimated_esp32_flash_bytes": min(serialized_bytes, 16384),
        "estimated_esp32_sram_bytes": 512,
    }


def measure_inference_latency(
    estimator: Any,
    X: np.ndarray,
    n_warmup: int = 5,
) -> tuple[float, float]:
    """Mede a latência média e p95 da inferência janela a janela (single-window)."""
    n_samples = len(X)
    if n_samples == 0:
        return 0.0, 0.0

    # Aquecimento
    warmup_count = min(n_warmup, n_samples)
    for _ in range(warmup_count):
        _ = estimator.predict(X[0:1])

    latencies_ms: list[float] = []
    for i in range(n_samples):
        sample = X[i : i + 1]
        t0 = time.perf_counter()
        _ = estimator.predict(sample)
        t1 = time.perf_counter()
        latencies_ms.append((t1 - t0) * 1000.0)

    mean_lat = float(np.mean(latencies_ms))
    p95_lat = float(np.percentile(latencies_ms, 95))
    return round(mean_lat, 4), round(p95_lat, 4)


def evaluate_classification_metrics(
    estimator: Any,
    X: np.ndarray,
    y: np.ndarray,
    class_names: Sequence[str] = CORE_GESTURE_CLASSES,
) -> dict[str, Any]:
    """Calcula métricas estáticas de classificação por janela: F1, matriz de confusão e FAR neutro."""
    if len(y) == 0:
        return {
            "accuracy": 0.0,
            "f1_macro": 0.0,
            "confusion_matrix": [],
            "per_class": {},
            "false_activation_rate_neutral": 0.0,
            "latency_mean_ms": 0.0,
            "latency_p95_ms": 0.0,
            "memory": estimate_esp32_memory(estimator, class_names),
        }

    y_pred = estimator.predict(X)
    acc = float(accuracy_score(y, y_pred))
    f1_mac = float(f1_score(y, y_pred, labels=list(range(len(class_names))), average="macro", zero_division=0))

    labels_idx = list(range(len(class_names)))
    cm = confusion_matrix(y, y_pred, labels=labels_idx).tolist()

    per_class: dict[str, dict[str, Any]] = {}
    for idx, name in enumerate(class_names):
        tp = int(np.sum((y == idx) & (y_pred == idx)))
        fp = int(np.sum((y != idx) & (y_pred == idx)))
        fn = int(np.sum((y == idx) & (y_pred != idx)))
        support = int(np.sum(y == idx))

        prec = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
        rec = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
        f1 = float(2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

        per_class[name] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": support,
        }

    # Taxa de falsa ativação em janelas de repouso (NEUTRAL classificado como gesto ativo)
    neutral_idx = list(class_names).index("NEUTRAL") if "NEUTRAL" in class_names else 0
    neutral_mask = y == neutral_idx
    n_neutral = int(np.sum(neutral_mask))
    if n_neutral > 0:
        false_activations = int(np.sum(y_pred[neutral_mask] != neutral_idx))
        far_neutral = float(false_activations / n_neutral)
    else:
        far_neutral = 0.0

    latency_mean, latency_p95 = measure_inference_latency(estimator, X)
    mem = estimate_esp32_memory(estimator, class_names)

    return {
        "accuracy": round(acc, 4),
        "f1_macro": round(f1_mac, 4),
        "confusion_matrix": cm,
        "per_class": per_class,
        "false_activation_rate_neutral": round(far_neutral, 4),
        "neutral_support": n_neutral,
        "false_activation_rate_neutral_status": "evaluated" if n_neutral else "pending_no_neutral_samples",
        "latency_mean_ms": latency_mean,
        "latency_p95_ms": latency_p95,
        "memory": mem,
    }


def evaluate_event_level(
    estimator: Any,
    test_windows: Sequence[WindowSample],
    class_names: Sequence[str] = CORE_GESTURE_CLASSES,
    stabilizer_config: StabilizerConfig | None = None,
) -> dict[str, Any]:
    """Avalia o classificador em fluxo contínuo com histerese e supressão de repetecos."""
    if not test_windows:
        return {
            "true_episodes": 0,
            "matched_episodes": 0,
            "duplicate_activations": 0,
            "false_activations": 0,
            "rejected_windows": 0,
            "false_by_true_label": {},
            "event_precision": 0.0,
            "event_recall": 0.0,
            "event_f1": 0.0,
        }

    # Agrupa por sessão mantendo ordenação temporal causal estrita
    sessions_map: dict[str, list[WindowSample]] = defaultdict(list)
    for w in test_windows:
        sessions_map[w.session_id].append(w)

    true_episodes_total = 0
    matched_episodes_total = 0
    duplicate_activations_total = 0
    false_activations_total = 0
    rejected_windows_total = 0
    false_by_true_label: dict[str, int] = defaultdict(int)

    stabilizer = EventStabilizer(stabilizer_config)

    for session_id in sorted(sessions_map.keys()):
        ordered = sorted(sessions_map[session_id], key=lambda x: (x.end_ts_ms, x.start_ts_ms))
        if not ordered:
            continue

        # 1. Extração dos episódios de referência contínuos da sessão
        episodes: list[dict[str, Any]] = []
        cur_label: str | None = None
        cur_windows: list[WindowSample] = []

        for w in ordered:
            if w.label == cur_label:
                cur_windows.append(w)
            else:
                if cur_label is not None and cur_label != "NEUTRAL":
                    dt_win = (
                        (cur_windows[-1].end_ts_ms - cur_windows[-2].end_ts_ms)
                        if len(cur_windows) > 1
                        else max(50, cur_windows[0].end_ts_ms - cur_windows[0].start_ts_ms)
                    )
                    episodes.append(
                        {
                            "label": cur_label,
                            "start_ts_ms": cur_windows[0].start_ts_ms,
                            "end_ts_ms": cur_windows[-1].end_ts_ms,
                            "extended_end_ts_ms": cur_windows[-1].end_ts_ms + dt_win,
                        }
                    )
                cur_label = w.label
                cur_windows = [w]

        if cur_label is not None and cur_label != "NEUTRAL":
            dt_win = (
                (cur_windows[-1].end_ts_ms - cur_windows[-2].end_ts_ms)
                if len(cur_windows) > 1
                else max(50, cur_windows[0].end_ts_ms - cur_windows[0].start_ts_ms)
            )
            episodes.append(
                {
                    "label": cur_label,
                    "start_ts_ms": cur_windows[0].start_ts_ms,
                    "end_ts_ms": cur_windows[-1].end_ts_ms,
                    "extended_end_ts_ms": cur_windows[-1].end_ts_ms + dt_win,
                }
            )

        # 2. Execução causal do classificador + estabilizador na sessão
        stabilizer.reset()
        emissions: list[dict[str, Any]] = []

        for w in ordered:
            x_arr = np.asarray(w.features, dtype=np.float64).reshape(1, -1)
            if hasattr(estimator, "predict_proba"):
                probas = estimator.predict_proba(x_arr)[0]
                c_idx = int(np.argmax(probas))
                conf = float(probas[c_idx])
            else:
                c_idx = int(estimator.predict(x_arr)[0])
                conf = 1.0

            raw_label = class_names[c_idx] if c_idx < len(class_names) else "NEUTRAL"
            dec = stabilizer.step(raw_label=raw_label, confidence=conf, ts_ms=w.end_ts_ms)

            if not dec.accepted:
                rejected_windows_total += 1
            else:
                emissions.append(
                    {
                        "label": dec.emitted_label,
                        "ts_ms": w.end_ts_ms,
                        "true_label": w.label,
                        "matched": False,
                    }
                )

        # 3. Casamento temporal dos eventos emitidos com os episódios reais
        for ep in episodes:
            true_episodes_total += 1
            matches = [
                e
                for e in emissions
                if (ep["start_ts_ms"] <= e["ts_ms"] <= ep["extended_end_ts_ms"])
                and (e["label"] == ep["label"])
                and not e["matched"]
            ]
            if matches:
                matched_episodes_total += 1
                matches[0]["matched"] = True
                if len(matches) > 1:
                    duplicate_activations_total += len(matches) - 1
                    for extra in matches[1:]:
                        extra["matched"] = True

        # Emissões não casadas (em NEUTRAL ou com classe invertida/errônea)
        unmatched = [e for e in emissions if not e["matched"]]
        false_activations_total += len(unmatched)
        for e in unmatched:
            # Rótulo verdadeiro da janela que disparou: NEUTRAL = comando com a mão em repouso;
            # outro gesto = classe trocada ou disparo fora do episódio casado.
            false_by_true_label[e["true_label"]] += 1

    # Cálculo final das métricas de evento
    total_emitted = (
        matched_episodes_total + duplicate_activations_total + false_activations_total
    )

    recall = (
        float(matched_episodes_total / true_episodes_total)
        if true_episodes_total > 0
        else 1.0
    )
    precision = (
        float(matched_episodes_total / total_emitted) if total_emitted > 0 else 0.0
    )
    f1 = (
        float(2 * precision * recall / (precision + recall))
        if (precision + recall) > 0
        else 0.0
    )

    return {
        "true_episodes": true_episodes_total,
        "matched_episodes": matched_episodes_total,
        "duplicate_activations": duplicate_activations_total,
        "false_activations": false_activations_total,
        "rejected_windows": rejected_windows_total,
        "false_by_true_label": dict(sorted(false_by_true_label.items())),
        "event_precision": round(precision, 4),
        "event_recall": round(recall, 4),
        "event_f1": round(f1, 4),
    }


# Intervalo de confiança do F1-macro no teste reservado: bootstrap por bloco.
#
# Por que bloco e não janela: janelas vizinhas compartilham 8 de 10 leituras e os atributos têm
# autocorrelação de 0,61 a 0,89 entre janelas seguidas (seção 5.5 do notebook de EDA). Os erros do
# classificador vêm em rajadas dentro do mesmo episódio. Reamostrar janela a janela trataria como
# independentes observações que não são e estreitaria o intervalo artificialmente; reamostrar o
# episódio inteiro preserva a dependência dentro dele.
#
# Ressalva: o teste reservado tem poucos participantes (2 no experimento de referência). O intervalo
# mede a variação entre episódios DESSES participantes, não a variação entre pessoas, e por isso é
# otimista quanto ao desempenho em gente nova. É descritivo: o teste não participa de nenhuma escolha.
BOOTSTRAP_CI_METHOD = "block_bootstrap_percentile"
BOOTSTRAP_CI_BLOCK = "contiguous_same_label_segment_within_session"


def contiguous_label_blocks(windows: Sequence[WindowSample]) -> np.ndarray:
    """Identificador de bloco de cada janela, alinhado à ordem de entrada, para o bootstrap por bloco.

    Bloco é o trecho contínuo de janelas com o mesmo rótulo dentro da mesma sessão, em ordem
    temporal (`end_ts_ms`, `start_ts_ms`): a mesma reconstrução de episódios de `evaluate_event_level`.
    A sessão é o par (`participant_id`, `session_id`), para sessões homônimas de participantes
    diferentes nunca se misturarem. Os blocos são numerados a partir de 0, sessão por sessão (em
    ordem alfabética) e, dentro dela, em ordem temporal. A posição `i` do vetor devolvido é o bloco de
    `windows[i]`, qualquer que seja a ordem de entrada.

    Por que bloco e não janela: janelas vizinhas compartilham 8 de 10 leituras e os atributos têm
    autocorrelação de 0,61 a 0,89; o episódio inteiro é a menor unidade que se pode tratar como
    aproximadamente independente das demais.
    """
    blocks = np.empty(len(windows), dtype=np.int64)
    sessions: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, w in enumerate(windows):
        sessions[(w.participant_id, w.session_id)].append(idx)

    current = -1
    for key in sorted(sessions):
        ordered = sorted(sessions[key], key=lambda i: (windows[i].end_ts_ms, windows[i].start_ts_ms))
        previous_label: str | None = None
        for idx in ordered:
            if windows[idx].label != previous_label:
                current += 1
                previous_label = windows[idx].label
            blocks[idx] = current
    return blocks


def _check_bootstrap_inputs(
    y_true: Any,
    predictions: Sequence[Any],
    blocks: Any,
    n_resamples: int,
    alpha: float,
    n_classes: int | None,
) -> tuple[np.ndarray, list[np.ndarray], np.ndarray, int, int]:
    """Valida as entradas e devolve rótulos inteiros, o índice 0..B-1 de cada bloco, B e o número de classes."""
    y = np.asarray(y_true, dtype=np.int64).ravel()
    preds = [np.asarray(p, dtype=np.int64).ravel() for p in predictions]
    block_ids = np.asarray(blocks).ravel()
    if len(y) == 0:
        raise ValueError("Bootstrap exige ao menos uma janela de teste.")
    if any(len(p) != len(y) for p in preds) or len(block_ids) != len(y):
        raise ValueError("y_true, previsões e blocos precisam ter o mesmo comprimento, na mesma ordem.")
    if n_resamples < 1:
        raise ValueError("n_resamples deve ser positivo.")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha deve estar entre 0 e 1.")
    k = len(CORE_GESTURE_CLASSES) if n_classes is None else int(n_classes)
    _, block_idx = np.unique(block_ids, return_inverse=True)
    block_idx = np.asarray(block_idx, dtype=np.int64).ravel()
    return y, preds, block_idx, int(block_idx.max()) + 1, k


def _block_confusions(y_true: np.ndarray, y_pred: np.ndarray, block_idx: np.ndarray, n_blocks: int, n_classes: int) -> np.ndarray:
    """Matriz de confusão de cada bloco, (B, K + 1, K + 1); linha = real, coluna = prevista.

    O índice K reúne rótulos fora de `range(K)`: contam como falso negativo ou falso positivo das
    classes do contrato, exatamente como `f1_score(..., labels=range(K))` faz.
    """
    k1 = n_classes + 1
    true_idx = np.where((y_true >= 0) & (y_true < n_classes), y_true, n_classes)
    pred_idx = np.where((y_pred >= 0) & (y_pred < n_classes), y_pred, n_classes)
    flat = (block_idx * k1 + true_idx) * k1 + pred_idx
    counts = np.bincount(flat, minlength=n_blocks * k1 * k1)
    return counts.reshape(n_blocks, k1, k1).astype(np.float64)


def _macro_f1_from_confusions(confusions: np.ndarray, n_classes: int) -> np.ndarray:
    """F1-macro de uma pilha de matrizes (..., K + 1, K + 1), com as K classes fixas e `zero_division=0`.

    Por classe, F1 = 2·VP / (2·VP + FP + FN) = 2·VP / (suporte real + total previsto), a mesma
    expressão do scikit-learn; classe sem suporte nem previsão vale 0.
    """
    tp = np.diagonal(confusions, axis1=-2, axis2=-1)[..., :n_classes]
    support = confusions.sum(axis=-1)[..., :n_classes]
    predicted = confusions.sum(axis=-2)[..., :n_classes]
    denominator = support + predicted
    f1 = np.divide(2.0 * tp, denominator, out=np.zeros(tp.shape, dtype=np.float64), where=denominator > 0)
    return f1.mean(axis=-1)


def _block_bootstrap_weights(n_blocks: int, n_resamples: int, seed: int) -> np.ndarray:
    """Quantas vezes cada bloco saiu em cada reamostragem, (R, B): B sorteios com reposição por linha."""
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n_blocks, size=(n_resamples, n_blocks))
    flat = draws + n_blocks * np.arange(n_resamples, dtype=np.int64)[:, None]
    counts = np.bincount(flat.ravel(), minlength=n_resamples * n_blocks)
    return counts.reshape(n_resamples, n_blocks).astype(np.float64)


def _resampled_macro_f1(block_confusions: np.ndarray, weights: np.ndarray, n_classes: int) -> np.ndarray:
    """F1-macro de cada reamostragem: soma ponderada das matrizes dos blocos sorteados, sem laço em Python."""
    n_blocks, k1, _ = block_confusions.shape
    totals = (weights @ block_confusions.reshape(n_blocks, k1 * k1)).reshape(len(weights), k1, k1)
    return _macro_f1_from_confusions(totals, n_classes)


def _percentile_interval(replicates: np.ndarray, alpha: float) -> list[float]:
    """Intervalo de percentis (alpha/2, 1 − alpha/2) das reamostragens."""
    low, high = np.percentile(replicates, [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return [float(low), float(high)]


def bootstrap_f1_ci(
    y_true: Any,
    y_pred: Any,
    blocks: Any,
    n_resamples: int = 2000,
    seed: int = 42,
    alpha: float = 0.05,
    n_classes: int | None = None,
) -> dict[str, Any]:
    """Intervalo de confiança do F1-macro por bootstrap de blocos com reposição (percentis).

    O F1-macro usa os rótulos FIXOS `range(n_classes)` e `zero_division=0`, a mesma convenção de
    `evaluate_classification_metrics` (`n_classes=None` assume as 4 classes de `CORE_GESTURE_CLASSES`):
    uma classe ausente de uma reamostragem entra com F1 0 em vez de sumir da média. Por isso uma
    classe com poucos blocos, se faltar em alguma reamostragem, puxa aquele valor para baixo; e o
    intervalo de percentis não é necessariamente simétrico em torno da estimativa pontual.

    Bloco (ver `contiguous_label_blocks`): trecho contínuo de janelas com o mesmo rótulo dentro da
    mesma sessão. Cada reamostragem sorteia, com reposição, tantos blocos quantos existem e mantém
    cada bloco inteiro. Por que bloco e não janela: janelas vizinhas compartilham 8 de 10 leituras
    (autocorrelação de 0,61 a 0,89 nos atributos) e os erros vêm em rajadas dentro do episódio;
    reamostrar janela a janela trataria como independentes observações que não são, e o intervalo
    sairia estreito demais.

    Cálculo exato e vetorizado: a matriz de confusão de cada bloco é calculada uma vez e cada
    reamostragem soma as matrizes dos blocos sorteados (produto matricial pelos pesos de sorteio).
    Determinístico com `np.random.default_rng(seed)`.

    Ressalva: com 2 participantes no teste, o intervalo mede a variação entre episódios desses
    participantes e NÃO a variação entre pessoas; é, portanto, otimista quanto a gente nova. Blocos
    vizinhos ainda compartilham as janelas de fronteira, outro motivo para não lê-lo como exato.
    É descritivo: o teste não participa de nenhuma escolha de modelo ou hiperparâmetro.

    Devolve `point` (F1-macro observado), `ci` ([low, high] no nível 1 − alpha), `mean` e
    `std_error` das reamostragens, `n_blocks`, `n_windows`, `n_resamples`, `seed`, `alpha` e `method`.
    """
    y, (pred,), block_idx, n_blocks, k = _check_bootstrap_inputs(y_true, [y_pred], blocks, n_resamples, alpha, n_classes)
    confusions = _block_confusions(y, pred, block_idx, n_blocks, k)
    point = float(_macro_f1_from_confusions(confusions.sum(axis=0), k))
    replicates = _resampled_macro_f1(confusions, _block_bootstrap_weights(n_blocks, n_resamples, seed), k)
    return {
        "point": point,
        "ci": _percentile_interval(replicates, alpha),
        "mean": float(replicates.mean()),
        "std_error": float(replicates.std(ddof=1)) if n_resamples > 1 else 0.0,
        "n_blocks": n_blocks,
        "n_windows": int(len(y)),
        "n_resamples": int(n_resamples),
        "seed": seed,
        "alpha": alpha,
        "method": BOOTSTRAP_CI_METHOD,
    }


def bootstrap_f1_difference_ci(
    y_true: Any,
    y_pred_a: Any,
    y_pred_b: Any,
    blocks: Any,
    n_resamples: int = 2000,
    seed: int = 42,
    alpha: float = 0.05,
    n_classes: int | None = None,
) -> dict[str, Any]:
    """Bootstrap PAREADO da diferença de F1-macro (a − b) entre dois modelos no mesmo teste.

    Usa as MESMAS reamostragens de blocos para os dois modelos (mesma seed, mesmos sorteios): a
    variação comum aos dois, que vem de quais episódios foram sorteados, se cancela na diferença, e
    o intervalo fica mais estreito que o de reamostragens independentes. Previsões idênticas dão
    diferença exatamente zero em todas as reamostragens. Bloco, convenção do F1-macro e cálculo
    vetorizado são os de `bootstrap_f1_ci`; com a mesma seed, as reamostragens são as mesmas de
    `bootstrap_f1_ci` aplicado a cada modelo.

    Ressalva: com 2 participantes no teste, o intervalo mede a variação entre episódios desses
    participantes e NÃO a variação entre pessoas; é otimista e apenas descritivo. A comparação que
    decide entre modelos é a validação cruzada agrupada no desenvolvimento, nunca o teste.

    Devolve `point` (F1(a) − F1(b) observados), `point_a`, `point_b`, `mean` das diferenças
    reamostradas, `ci` ([low, high] no nível 1 − alpha), `n_blocks`, `n_windows`, `n_resamples`,
    `seed`, `alpha` e `method`.
    """
    y, (pred_a, pred_b), block_idx, n_blocks, k = _check_bootstrap_inputs(
        y_true, [y_pred_a, y_pred_b], blocks, n_resamples, alpha, n_classes
    )
    confusions_a = _block_confusions(y, pred_a, block_idx, n_blocks, k)
    confusions_b = _block_confusions(y, pred_b, block_idx, n_blocks, k)
    point_a = float(_macro_f1_from_confusions(confusions_a.sum(axis=0), k))
    point_b = float(_macro_f1_from_confusions(confusions_b.sum(axis=0), k))
    weights = _block_bootstrap_weights(n_blocks, n_resamples, seed)
    differences = _resampled_macro_f1(confusions_a, weights, k) - _resampled_macro_f1(confusions_b, weights, k)
    return {
        "point": point_a - point_b,
        "point_a": point_a,
        "point_b": point_b,
        "mean": float(differences.mean()),
        "ci": _percentile_interval(differences, alpha),
        "n_blocks": n_blocks,
        "n_windows": int(len(y)),
        "n_resamples": int(n_resamples),
        "seed": seed,
        "alpha": alpha,
        "method": "paired_" + BOOTSTRAP_CI_METHOD,
    }

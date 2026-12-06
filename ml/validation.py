"""Validação cruzada só no desenvolvimento, preservando o holdout externo."""
from __future__ import annotations

import numpy as np
from sklearn.base import clone
from sklearn.metrics import f1_score
from sklearn.model_selection import GroupKFold, LeaveOneGroupOut, StratifiedGroupKFold

from ml.training.models import EMBEDDED_FLASH_BUDGET_BYTES, TrainingConfig, build_candidate_models, mlp_flash_bytes
from ml.training.splitter import windows_to_xy


def cross_validate_grouped(windows, config=None, *, group_attr="participant_id", leave_one_out=False, candidates=None):
    cfg = config or TrainingConfig()
    X, y = windows_to_xy(windows, cfg.class_names)
    if len(y) != len(windows):
        raise ValueError("CV aceita apenas as classes canônicas do experimento.")
    groups = np.asarray([getattr(w, group_attr) for w in windows])
    count = len(set(groups))
    if count < 2:
        return {"status": "pending", "reason": "Menos de dois grupos de desenvolvimento.", "models": {}}
    n_splits = min(5, count)
    if leave_one_out:
        splitter, method = LeaveOneGroupOut(), "LeaveOneGroupOut"
    elif _can_stratify(y, groups, n_splits):
        # k-fold estratificado que também respeita os grupos: cada participante fica inteiro em um
        # fold e a proporção das classes é equilibrada entre folds (NEUTRAL é majoritária).
        splitter, method = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=cfg.seed), "StratifiedGroupKFold"
    else:
        splitter, method = GroupKFold(n_splits=n_splits), "GroupKFold"
    folds = list(splitter.split(X, y, groups))
    results = {}
    for name, prototype in (candidates if candidates is not None else build_candidate_models(cfg)).items():
        scores = []
        for index, (train, val) in enumerate(folds):
            train_groups = sorted(set(groups[train]))
            val_groups = sorted(set(groups[val]))
            assert not set(train_groups) & set(val_groups)
            missing = sorted(set(range(len(cfg.class_names))) - set(y[train]))
            if missing:
                scores.append({"fold": index, "status": "pending", "train_groups": train_groups,
                               "validation_groups": val_groups, "missing_training_classes": missing})
                continue
            try:
                model = clone(prototype).fit(X[train], y[train])
            except ValueError as exc:
                # Ajuste impossível neste fold (ex.: AdaBoost "worse than random" com muito repouso):
                # o fold fica registrado como falha e o modelo sai da comparação como incompleto.
                scores.append({"fold": index, "status": "failed", "train_groups": train_groups,
                               "validation_groups": val_groups, "error": str(exc)[:200]})
                continue
            labels = list(range(len(cfg.class_names)))
            score = f1_score(y[val], model.predict(X[val]), labels=labels, average="macro", zero_division=0)
            # F1 no próprio treino do fold: a distância para a validação indica sobreajuste.
            train_score = f1_score(y[train], model.predict(X[train]), labels=labels, average="macro", zero_division=0)
            scores.append({"fold": index, "status": "evaluated", "train_groups": train_groups,
                           "validation_groups": val_groups, "f1_macro": float(score),
                           "train_f1_macro": float(train_score),
                           "missing_validation_classes": sorted(set(range(len(cfg.class_names))) - set(y[val]))})
        values = [s["f1_macro"] for s in scores if s["status"] == "evaluated"]
        train_values = [s["train_f1_macro"] for s in scores if s["status"] == "evaluated"]
        results[name] = {"folds": scores, "valid_folds": len(values),
                         "f1_macro_mean": float(np.mean(values)) if values else None,
                         "f1_macro_std": float(np.std(values)) if values else None,
                         "train_f1_macro_mean": float(np.mean(train_values)) if train_values else None,
                         "generalization_gap": float(np.mean(train_values) - np.mean(values)) if values else None,
                         "fit_diagnosis": _fit_diagnosis(train_values, values)}
    complete = all(r["valid_folds"] == len(folds) for r in results.values())
    return {"status": "evaluated" if complete else "incomplete", "group_attr": group_attr,
            "method": method, "n_splits": len(folds),
            "scope": "development_only", "models": results}


def _can_stratify(y, groups, n_splits):
    """Estratificar só faz sentido se cada classe aparece em pelo menos n_splits grupos."""
    if n_splits < 2:
        return False
    for label in np.unique(y):
        if len(set(groups[y == label])) < n_splits:
            return False
    return True


# Limiares do diagnóstico de ajuste: convenções do projeto, não testes estatísticos (ver `_fit_diagnosis`).
FIT_GAP_LIMIT = 0.10
FIT_TRAIN_FLOOR = 0.75


def _fit_diagnosis(train_values, val_values, *, gap_limit=FIT_GAP_LIMIT, train_floor=FIT_TRAIN_FLOOR, tolerance=1e-9):
    """Rótulo descritivo do ajuste a partir do F1-macro médio de treino e de validação nos folds.

    Critérios, nesta ordem:
    - `pending`: nenhum fold avaliado;
    - `overfitting`: média(treino) − média(validação) > `gap_limit` (0,10). O sobreajuste é verificado primeiro:
      treino 0,70 com validação 0,55 é sobreajuste, mesmo com o treino abaixo do piso;
    - `underfitting`: média(treino) < `train_floor` (0,75), ou seja, o modelo não consegue nem ajustar o treino;
    - `balanced`: caso contrário.

    Os limiares são convenções do projeto, não testes estatísticos. O piso de 0,75 foi escolhido porque nenhum modelo
    com capacidade suficiente fica abaixo dele no treino: no experimento de referência (k-fold agrupado e LOGO), as
    regras e o AdaBoost com tocos (árvores de profundidade 1) ficam entre 0,53 e 0,69, e todos os outros modelos ficam
    acima de 0,97. Os limiares não foram ajustados olhando o teste reservado: a função só recebe folds do conjunto de
    desenvolvimento.
    """
    if not val_values:
        return "pending"
    train, val = float(np.mean(train_values)), float(np.mean(val_values))
    # A tolerância impede que um valor exatamente no limiar mude de rótulo por arredondamento
    # de ponto flutuante (0,81 − 0,71 dá 0,10000000000000009).
    if train - val > gap_limit + tolerance:
        return "overfitting"
    if train < train_floor - tolerance:
        return "underfitting"
    return "balanced"


def tune_tree_depth(windows, config, group_attr):
    """Busca pequena e explícita; nenhum trial recebe o holdout externo."""
    from dataclasses import replace
    trials = []
    for depth in (3, 5, 7):
        cfg = replace(config, dt_max_depth=depth)
        candidate = build_candidate_models(cfg)["decision_tree"]
        cv = cross_validate_grouped(windows, cfg, group_attr=group_attr, candidates={"decision_tree": candidate})
        model = cv.get("models", {}).get("decision_tree", {})
        trials.append({"dt_max_depth": depth, "status": cv["status"],
                       "cv_f1_macro": model.get("f1_macro_mean"), "cv": cv})
    complete = [t for t in trials if t["status"] == "evaluated" and t["cv_f1_macro"] is not None]
    if not complete:
        return config, {"status": "pending", "trials": trials}
    best = max(complete, key=lambda t: (t["cv_f1_macro"], -t["dt_max_depth"]))
    return replace(config, dt_max_depth=best["dt_max_depth"]), {
        "status": "selected_on_development_cv", "selected_dt_max_depth": best["dt_max_depth"], "trials": trials,
        "caveat": "CV após tuning é descritiva; o holdout externo é a estimativa final reservada."}


# Dois perfis de grade, com as mesmas chaves: por modelo, cada parâmetro é um campo do TrainingConfig,
# para aplicar o vencedor sem mapeamento manual.
# - "full" (SEARCH_SPACES): grade do experimento de referência, com limites escolhidos numa exploração
#   só com os participantes de desenvolvimento. A cada execução, `boundary_hits` aponta o vencedor que
#   ainda ficar na borda e diz se ela é um limite natural do parâmetro (ver NATURAL_FLOORS).
# - "compact" (COMPACT_SEARCH_SPACES): recorte da grade completa em torno dos vencedores dela, para o
#   retreino agendado no Airflow, que roda com 1 CPU e 1,4 GB.
# Listas em ordem crescente, com None (sem limite de profundidade) por último: no empate total vence
# a primeira combinação na ordem da grade, isto é, a mais simples.
SEARCH_SPACES = {
    # O baseline também é ajustado: compará-lo sem busca favoreceria os outros modelos.
    "logistic_regression_baseline": {"lr_c": [0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]},
    "decision_tree": {"dt_max_depth": [3, 5, 7, 9, 12, 16, None], "dt_min_samples_leaf": [1, 3, 5]},
    "random_forest": {"rf_n_estimators": [10, 25, 50, 100, 200], "rf_max_depth": [6, 8, 10, 12, None], "rf_min_samples_leaf": [1, 2, 4]},
    "mlp_compact": {"mlp_hidden_layers": [(16,), (16, 8), (32, 16), (64, 32), (128, 64)], "mlp_alpha": [1e-4, 1e-3, 1e-2, 1e-1]},
    "knn": {"knn_n_neighbors": [1, 3, 5, 7, 11, 15], "knn_weights": ["uniform", "distance"]},
    # A taxa vai até 1,0, que é o AdaBoost original (sem encolhimento do peso de cada estimador).
    "adaboost": {"ada_n_estimators": [100, 200, 400, 800], "ada_learning_rate": [0.25, 0.5, 1.0], "ada_base_depth": [1, 2, 3, 4, 6]},
}

# Todo valor do perfil compacto existe na grade completa (conferido nos testes).
COMPACT_SEARCH_SPACES = {
    "logistic_regression_baseline": {"lr_c": [10.0, 100.0, 1000.0]},
    "decision_tree": {"dt_max_depth": [9, 16, None], "dt_min_samples_leaf": [1, 3]},
    "random_forest": {"rf_n_estimators": [25, 50, 100], "rf_max_depth": [10, 12, None], "rf_min_samples_leaf": [1, 2]},
    "mlp_compact": {"mlp_hidden_layers": [(32, 16), (64, 32)], "mlp_alpha": [1e-3, 1e-2]},
    "knn": {"knn_n_neighbors": [1, 3, 5], "knn_weights": ["uniform", "distance"]},
    "adaboost": {"ada_n_estimators": [100, 200], "ada_learning_rate": [0.5, 1.0], "ada_base_depth": [1, 2, 3]},
}

SEARCH_PROFILES = {"full": SEARCH_SPACES, "compact": COMPACT_SEARCH_SPACES}

# Limites naturais: valores além dos quais a grade não tem para onde crescer. Um vencedor neles está
# na borda, mas a grade não ficou curta. None na profundidade é um teto, e não um piso, e a taxa 1,0
# do AdaBoost é o limite do método usado (acima dela o peso de cada estimador é ampliado, o que já
# não é o AdaBoost original); os dois usam o mesmo campo `natural_floor` no resultado.
NATURAL_FLOORS = {
    "dt_min_samples_leaf": {1: "Uma amostra por folha: não há folha menor."},
    "rf_min_samples_leaf": {1: "Uma amostra por folha: não há folha menor."},
    "knn_n_neighbors": {1: "Um vizinho: não há k menor."},
    "ada_base_depth": {1: "Toco (profundidade 1): não há árvore base menor."},
    "ada_learning_rate": {1.0: "Taxa 1,0: o AdaBoost original, sem encolhimento; a grade não passa dela."},
    "dt_max_depth": {None: "Árvore sem limite de profundidade: não há profundidade maior."},
    "rf_max_depth": {None: "Árvores sem limite de profundidade: não há profundidade maior."},
    "mlp_hidden_layers": {(64, 32): "Maior rede da grade que cabe no orçamento de flash da ESP32 (32 KB)."},
}

# Parâmetros sem ordem entre os valores: primeiro e último da lista não são borda de nada.
CATEGORICAL_PARAMS = frozenset({"knn_weights"})


def _as_json(value):
    """Valor de hiperparâmetro no formato do resultado: tupla vira lista; None fica None (null)."""
    return list(value) if isinstance(value, tuple) else value


def _boundary_hits(space, trials, best):
    """Parâmetros ordenados cujo valor vencedor ficou no primeiro ou no último valor da grade.

    `space` é a grade da família, `trials` as tentativas avaliadas e `best` a vencedora, com os
    parâmetros no formato do resultado (listas no lugar de tuplas). Para cada parâmetro ordenado com
    pelo menos 2 valores e vencedor na borda, `gain_vs_neighbor` é o F1 de validação do vencedor
    menos o da combinação igual a ele, exceto por este parâmetro no valor vizinho da grade; fica None
    quando essa combinação não foi avaliada (Random Search). Função pura: não treina nada.
    """
    hits = []
    for param, values in space.items():
        if param in CATEGORICAL_PARAMS or len(values) < 2:
            continue
        grid = [_as_json(v) for v in values]
        value = best["params"][param]
        if value == grid[0]:
            edge, neighbor = "first", grid[1]
        elif value == grid[-1]:
            edge, neighbor = "last", grid[-2]
        else:
            continue
        # Busca por igualdade, não por hash: valores podem ser listas (camadas da MLP).
        note = next((text for limit, text in NATURAL_FLOORS.get(param, {}).items() if _as_json(limit) == value), None)
        target = {**best["params"], param: neighbor}
        other = next((t for t in trials if t["params"] == target and t.get("cv_f1_macro") is not None), None)
        gain = None if other is None or best.get("cv_f1_macro") is None else float(best["cv_f1_macro"] - other["cv_f1_macro"])
        hits.append({"param": param, "value": value, "edge": edge, "natural_floor": note is not None,
                     "expandable": note is None, "note": note, "gain_vs_neighbor": gain})
    return hits


def search_hyperparameters(windows, config, group_attr, *, method="grid", n_iter=6, models=None, profile="full"):
    """Grid Search ou Random Search por família de modelo, só nos grupos de desenvolvimento.

    Cada combinação passa por `cross_validate_grouped`: k-fold agrupado, com cada participante inteiro
    em um fold, usando StratifiedGroupKFold quando cada classe aparece em grupos suficientes e
    GroupKFold como alternativa. A combinação é avaliada pelo F1-macro médio nos folds de validação,
    com o F1 de treino ao lado para expor sobreajuste. O teste reservado não participa.

    `profile` escolhe a grade: "full" (SEARCH_SPACES), do experimento de referência, ou "compact"
    (COMPACT_SEARCH_SPACES), recorte da completa para o retreino agendado no Airflow. No Random
    Search, `n_iter` combinações da grade são sorteadas por família e avaliadas na ordem da grade.

    Critério de escolha: maior F1-macro médio de validação; em empate, menor diferença
    treino-validação; persistindo o empate, a primeira combinação na ordem da grade. Como as listas
    são crescentes, entre árvores equivalentes vence a de menor profundidade. O vencedor de cada
    família é aplicado ao TrainingConfig devolvido.

    O resultado traz `profile` e, por família, a grade avaliada (`search_space`, serializável em JSON:
    tuplas viram listas e None vira null) e `boundary_hits`: os parâmetros ordenados cujo vencedor
    ficou no primeiro ou no último valor da grade, com a indicação de limite natural e o ganho sobre o
    valor vizinho (ver `_boundary_hits`). Vencedor na borda sem limite natural sugere ampliar a grade.
    """
    from dataclasses import replace
    from itertools import product
    import random

    if method not in ("grid", "random"):
        raise ValueError("Método de busca: grid ou random.")
    if profile not in SEARCH_PROFILES:
        raise ValueError(f"Perfil de busca desconhecido: {profile!r}. Use {' ou '.join(SEARCH_PROFILES)}.")
    spaces = SEARCH_PROFILES[profile]
    names = [m for m in (models or spaces) if m in spaces]
    if not config.include_extended_candidates:
        names = [m for m in names if m not in ("knn", "adaboost")]
    if not config.include_learned_baseline:
        names = [m for m in names if m != "logistic_regression_baseline"]
    rng = random.Random(config.seed)
    families, best_config = {}, config
    for name in names:
        space = spaces[name]
        keys = list(space)
        search_space = {k: [_as_json(v) for v in space[k]] for k in keys}
        combos = [dict(zip(keys, values)) for values in product(*(space[k] for k in keys))]
        if method == "random" and len(combos) > n_iter:
            # Sorteia posições e mantém a ordem da grade: o desempate final é o mesmo do Grid Search.
            combos = [combos[i] for i in sorted(rng.sample(range(len(combos)), n_iter))]
        trials = []
        for params in combos:
            cfg = replace(config, **params)
            candidate = build_candidate_models(cfg)[name]
            cv = cross_validate_grouped(windows, cfg, group_attr=group_attr, candidates={name: candidate})
            model = cv.get("models", {}).get(name, {})
            trials.append({"params": {k: _as_json(v) for k, v in params.items()},
                           "status": cv["status"], "cv_f1_macro": model.get("f1_macro_mean"),
                           "cv_f1_macro_std": model.get("f1_macro_std"),
                           "train_f1_macro": model.get("train_f1_macro_mean"),
                           "generalization_gap": model.get("generalization_gap")})
        complete = [t for t in trials if t["status"] == "evaluated" and t["cv_f1_macro"] is not None]
        if not complete:
            families[name] = {"status": "pending", "search_space": search_space, "boundary_hits": [], "trials": trials}
            continue
        effective_space, over_budget = space, []
        if name == "mlp_compact":
            # A MLP vai para a ESP32: redes maiores que o orçamento de flash ficam registradas, mas fora
            # da escolha (o seletor embarcado as descartaria e cairia num modelo pior).
            for trial in trials:
                flash = mlp_flash_bytes(trial["params"]["mlp_hidden_layers"])
                trial["estimated_flash_bytes"] = flash
                trial["within_embedded_budget"] = flash <= EMBEDDED_FLASH_BUDGET_BYTES
            fitting = [t for t in complete if t["within_embedded_budget"]]
            if fitting:
                over_budget = [{"params": t["params"], "cv_f1_macro": t["cv_f1_macro"],
                                "estimated_flash_bytes": t["estimated_flash_bytes"]}
                               for t in complete if not t["within_embedded_budget"]]
                complete = fitting
                effective_space = {**space, "mlp_hidden_layers": [h for h in space["mlp_hidden_layers"]
                                                                  if mlp_flash_bytes(h) <= EMBEDDED_FLASH_BUDGET_BYTES]}
        # Empate no F1: menor diferença treino-validação (modelo mais estável). Persistindo o empate,
        # max() devolve o primeiro encontrado, ou seja, a primeira combinação na ordem da grade.
        best = max(complete, key=lambda t: (t["cv_f1_macro"], -(t["generalization_gap"] or 0.0)))
        applied = {k: tuple(v) if isinstance(v, list) else v for k, v in best["params"].items()}
        best_config = replace(best_config, **applied)
        families[name] = {"status": "selected_on_development_cv", "best_params": best["params"],
                          "best_cv_f1_macro": best["cv_f1_macro"], "evaluated_combinations": len(trials),
                          "search_space": search_space, "boundary_hits": _boundary_hits(effective_space, trials, best),
                          "over_embedded_budget": over_budget,
                          "trials": trials}
    return best_config, {"status": "evaluated" if families else "not_applicable", "method": method, "profile": profile,
                         "cv": "StratifiedGroupKFold/GroupKFold (ver validation)", "group_attr": group_attr, "scope": "development_only",
                         "selection_metric": "f1_macro", "models": families,
                         "caveat": "Seleção feita na CV de desenvolvimento; o holdout externo é a estimativa final."}


def compare_models_statistically(cv_result, *, alpha=0.05):
    """Compara os modelos nos mesmos folds: teste de Friedman e Wilcoxon pareado contra o melhor.

    Os folds são os mesmos para todos os modelos, então as amostras são pareadas. Com poucos folds o
    poder é baixo: um p-valor alto significa "sem evidência de diferença", não "modelos iguais".
    p-valores do Wilcoxon são corrigidos por Holm para as comparações múltiplas.
    """
    from scipy.stats import friedmanchisquare, rankdata, wilcoxon

    models = {name: m for name, m in cv_result.get("models", {}).items()
              if m.get("valid_folds") and m["valid_folds"] == cv_result.get("n_splits")}
    if len(models) < 3 or cv_result.get("n_splits", 0) < 3:
        return {"status": "pending", "reason": "Exige 3+ modelos avaliados em todos os 3+ folds."}
    names = list(models)
    scores = np.array([[f["f1_macro"] for f in models[n]["folds"]] for n in names])  # modelos x folds
    ranks = np.mean([rankdata(-scores[:, j]) for j in range(scores.shape[1])], axis=0)
    friedman = friedmanchisquare(*scores)
    best = names[int(np.argmax(scores.mean(axis=1)))]
    raw = []
    for i, name in enumerate(names):
        if name == best:
            continue
        diff = scores[names.index(best)] - scores[i]
        p = 1.0 if np.allclose(diff, 0) else float(wilcoxon(scores[names.index(best)], scores[i]).pvalue)
        raw.append((name, p, float(diff.mean())))
    # Holm: ordena p crescente e multiplica pelo número de hipóteses restantes, mantendo monotonia.
    adjusted, running = {}, 0.0
    for k, (name, p, _) in enumerate(sorted(raw, key=lambda r: r[1])):
        running = max(running, min(1.0, p * (len(raw) - k)))
        adjusted[name] = running
    pairwise = [{"model": name, "mean_f1_difference": diff, "p_value": p, "p_value_holm": adjusted[name],
                 "significant": adjusted[name] < alpha} for name, p, diff in raw]
    return {"status": "evaluated", "cv_method": cv_result.get("method"), "n_folds": int(scores.shape[1]),
            "alpha": alpha, "mean_rank": {n: float(r) for n, r in zip(names, ranks)},
            "friedman": {"statistic": float(friedman.statistic), "p_value": float(friedman.pvalue)},
            "best_model": best, "pairwise_vs_best": sorted(pairwise, key=lambda r: r["mean_f1_difference"]),
            "caveat": "Folds de CV compartilham dados de treino; os testes indicam tendência, não independência estrita."}

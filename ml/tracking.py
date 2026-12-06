"""MLflow opcional em três experimentos: baseline, comparação de modelos e otimização de hiperparâmetros.

Cada execução abre um run pai por experimento e um run filho por modelo, com parâmetros, métricas,
artefatos e o modelo salvo. O modelo selecionado também é registrado no Model Registry.
"""
from __future__ import annotations

import json
from importlib.metadata import version
from pathlib import Path

REGISTERED_MODEL = "motionlab-gesture-classifier"
BASELINE_ROLES = ("baseline", "domain_reference")


def model_role(name, names):
    """Papel do modelo: baseline aprendido, referência de domínio (regras) ou candidato comparado."""
    if name == "logistic_regression_baseline":
        return "baseline"
    if name == "rule_baseline":
        # Sem o baseline aprendido, as regras são o único baseline da execução.
        return "domain_reference" if "logistic_regression_baseline" in names else "baseline"
    return "comparison"


def _log_candidate(mlflow, name, bundle, role, tags, manifest, report, run_dir):
    """Run filho de um modelo: configuração, métricas de validação e teste, modelo e bundle."""
    with mlflow.start_run(run_name=name, nested=True, tags={**tags, "role": role}):
        mlflow.log_params({k: json.dumps(v) if isinstance(v, (list, dict)) else v
                           for k, v in bundle.training_config.to_dict().items()})
        mlflow.log_params({f"preprocessing_{k}": v for k, v in bundle.preprocessing_config.to_dict().items()})
        metrics = report["models"][name]
        mlflow.log_metrics({"val_f1_macro": bundle.val_f1_macro, "selection_score": bundle.selection_score,
                            "test_f1_macro": metrics["test_f1_macro"], "test_accuracy": metrics["accuracy"],
                            "test_event_f1": metrics["event_level"]["event_f1"]})
        far_status = metrics.get("false_activation_rate_neutral_status", "pending")
        mlflow.set_tag("test_neutral_far_status", far_status)
        mlflow.log_metric("test_neutral_support", metrics.get("neutral_support", 0))
        if far_status == "evaluated":
            mlflow.log_metric("test_neutral_far", metrics["false_activation_rate_neutral"])
        # IC 95% do F1 de teste (bootstrap por bloco); relatórios antigos não têm o campo.
        ci = metrics.get("test_f1_macro_ci95")
        if ci:
            mlflow.log_metrics({"test_f1_ci_low": ci[0], "test_f1_ci_high": ci[1]})
        for method, validation in manifest["validation"].items():
            cv = validation.get("models", {}).get(name, {})
            if cv.get("f1_macro_mean") is not None:
                mlflow.log_metrics({f"{method}_f1_mean": cv["f1_macro_mean"], f"{method}_f1_std": cv["f1_macro_std"]})
            if cv.get("train_f1_macro_mean") is not None:
                mlflow.log_metrics({f"{method}_train_f1_mean": cv["train_f1_macro_mean"],
                                    f"{method}_generalization_gap": cv["generalization_gap"]})
                mlflow.set_tag(f"{method}_fit_diagnosis", cv["fit_diagnosis"])
        info = mlflow.sklearn.log_model(bundle.estimator, name="model", serialization_format="cloudpickle",
                                        code_paths=[str(Path(run_dir) / "source" / "ml")],
                                        pip_requirements=[f"scikit-learn=={version('scikit-learn')}",
                                                          f"numpy=={version('numpy')}", f"cloudpickle=={version('cloudpickle')}"])
        mlflow.log_artifact(str(Path(run_dir) / "models" / f"{name}.joblib"), artifact_path="bundle")
        return info


def _register_selected(mlflow, model_uri, manifest):
    """Registra o modelo selecionado e aponta o alias da coorte (ex.: demo_selecionado) para a versão nova."""
    from mlflow import MlflowClient

    registered = mlflow.register_model(model_uri, REGISTERED_MODEL, tags={
        "cohort": manifest["cohort"], "experiment_id": manifest["experiment_id"],
        "dataset_sha256": manifest["dataset_sha256"], "model_name": manifest["selected_model"],
        "physical_validation": "pending"})
    alias = f"{manifest['cohort']}_selecionado"
    MlflowClient().set_registered_model_alias(REGISTERED_MODEL, alias, registered.version)
    return {"status": "registered", "name": REGISTERED_MODEL, "version": str(registered.version), "alias": alias}


def log_experiment(uri, experiment_name, run_dir, manifest, bundles, report):
    """Baselines em `<experimento>-baseline`; modelos comparados e o selecionado em `<experimento>`."""
    import mlflow
    import mlflow.sklearn

    mlflow.set_tracking_uri(uri)
    tags = {"cohort": manifest["cohort"], "dataset_sha256": manifest["dataset_sha256"],
            "physical_validation": "pending", "experiment_id": manifest["experiment_id"]}
    params = {"seed": manifest["seed"], "split_strategy": manifest["split"]["strategy"],
              "selection": "validation_embedded_score", "cv_scope": "development_only"}
    names = list(bundles)
    roles = {name: model_role(name, names) for name in names}
    tracking = {"status": "logged", "tracking_uri": uri}

    baseline_names = [n for n in names if roles[n] in BASELINE_ROLES]
    if baseline_names:
        baseline_experiment = f"{experiment_name}-baseline"
        mlflow.set_experiment(baseline_experiment)
        with mlflow.start_run(run_name=f"baseline-{manifest['experiment_id']}", tags={**tags, "role": "baseline"}) as parent:
            mlflow.log_params(params)
            for name in baseline_names:
                _log_candidate(mlflow, name, bundles[name], roles[name], tags, manifest, report, run_dir)
        tracking["baseline"] = {"status": "logged", "run_id": parent.info.run_id,
                                "experiment_id": parent.info.experiment_id, "experiment_name": baseline_experiment}

    mlflow.set_experiment(experiment_name)
    with mlflow.start_run(run_name=manifest["experiment_id"], tags=tags) as parent:
        mlflow.log_params(params)
        selected_info = None
        for name in names:
            if roles[name] != "comparison":
                continue
            info = _log_candidate(mlflow, name, bundles[name], roles[name], tags, manifest, report, run_dir)
            if name == manifest.get("selected_model"):
                selected_info = info
        tracking.update(run_id=parent.info.run_id, experiment_id=parent.info.experiment_id)
        if selected_info is not None:
            tracking["registry"] = _register_selected(mlflow, selected_info.model_uri, manifest)
        manifest["tracking"] = tracking
        (Path(run_dir) / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        mlflow.log_artifacts(str(run_dir), artifact_path="experiment")
    return tracking


def log_hyperparameter_search(uri, experiment_name, manifest):
    """Experimento próprio para a otimização: um run pai por execução, um filho por combinação avaliada.

    O run pai registra o perfil da grade ("profile") quando o manifesto o traz; manifestos anteriores
    aos perfis não têm o campo e são registrados sem ele.
    """
    import mlflow

    def param_text(value):
        # Listas (camadas da MLP) em JSON; None (profundidade sem limite) como o texto "None".
        return json.dumps(value) if isinstance(value, list) else "None" if value is None else value

    search = manifest.get("hyperparameter_search", {})
    tuning = manifest.get("tuning", {})
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(experiment_name)
    tags = {"cohort": manifest["cohort"], "dataset_sha256": manifest["dataset_sha256"],
            "experiment_id": manifest["experiment_id"], "role": "hyperparameter_search",
            "physical_validation": "pending"}
    evaluated = search.get("status") == "evaluated"
    run_name = f"{search['method']}-search-{manifest['experiment_id']}" if evaluated else f"tuning-{manifest['experiment_id']}"
    with mlflow.start_run(run_name=run_name, tags=tags) as parent:
        mlflow.log_param("seed", manifest["seed"])
        if evaluated:
            mlflow.log_params({"method": search["method"], "cv": search["cv"], "group_attr": search["group_attr"],
                               "selection_metric": search["selection_metric"]})
            if search.get("profile"):
                mlflow.log_param("profile", search["profile"])
            for model, family in search["models"].items():
                if family.get("best_cv_f1_macro") is not None:
                    mlflow.log_metric(f"{model}_best_cv_f1_macro", family["best_cv_f1_macro"])
                    mlflow.log_dict(family["best_params"], f"best_params/{model}.json")
                for index, trial in enumerate(family["trials"]):
                    with mlflow.start_run(run_name=f"{model}-{index:02d}", nested=True, tags={**tags, "model": model}):
                        mlflow.log_params({k: param_text(v) for k, v in trial["params"].items()})
                        for key in ("cv_f1_macro", "cv_f1_macro_std", "train_f1_macro", "generalization_gap"):
                            if trial.get(key) is not None:
                                mlflow.log_metric(key, trial[key])
            mlflow.log_dict(search, "hyperparameter_search.json")
        # Busca rápida de profundidade da árvore (--tune), quando executada, no mesmo experimento.
        for trial in tuning.get("trials", []):
            with mlflow.start_run(run_name=f"tuning-tree-depth-{trial['dt_max_depth']}", nested=True,
                                  tags={**tags, "model": "decision_tree", "role": "tuning"}):
                mlflow.log_params({"dt_max_depth": trial["dt_max_depth"], "scope": "development_only"})
                if trial["cv_f1_macro"] is not None:
                    mlflow.log_metric("cv_f1_macro", trial["cv_f1_macro"])
        return {"status": "logged", "run_id": parent.info.run_id, "experiment_id": parent.info.experiment_id}

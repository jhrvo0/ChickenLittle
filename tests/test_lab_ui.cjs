// Funções puras do frontend do MotionLab (carregadas no Node sem DOM).
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

function load() {
  const context = {console, performance: {now: () => 0}, Math, Number, JSON, Object, Array, String, Float32Array};
  context.globalThis = context;
  vm.createContext(context);
  for (const f of ['canvas.js', 'music.js', 'intel.js', 'lab.js']) vm.runInContext(fs.readFileSync('terminal/web/static/' + f, 'utf8'), context, {filename: f});
  return context;
}

test('lab.js sem DOM só exporta o núcleo e não inicia nada', () => {
  const g = load();
  assert.ok(g.LabCore && g.IntelLib && g.AirMusicLib && g.MotionCanvasLib);
});

test('conexão: nunca diz "ao vivo" sem leituras e rotula a demonstração', () => {
  const {connectionView} = load().LabCore;
  assert.equal(connectionView(null).state, 'off');
  assert.equal(connectionView({status: 'connected', live: false, message: 'x'}).state, 'stale');
  assert.equal(connectionView({status: 'connected', live: true, origin: 'DEMO'}).label, 'Demonstração');
  assert.equal(connectionView({status: 'connected', live: true, origin: 'ESP32_HW', port: 'COM3', frames: 9}).state, 'live');
});

test('HUD: observado não aparece; rejeição mostra o motivo; confiança só para softmax', () => {
  const g = load(), {describeEvent} = g.LabCore, IL = g.IntelLib;
  const catalog = {'slides.next': {label: 'Deck: próximo slide'}};
  assert.equal(describeEvent({status: 'observed', gesture: 'APPROACH', source: 'ml'}, catalog, IL), null);
  const rej = describeEvent({status: 'rejected', reason: 'cooldown', gesture: 'RETREAT', source: 'rules', confidence: .85, confidence_kind: 'rule'}, catalog, IL);
  assert.match(rej.title, /cooldown/); assert.doesNotMatch(rej.detail, /%/);
  const ok = describeEvent({status: 'dispatched', action: 'slides.next', gesture: 'APPROACH', source: 'ml', confidence: .91, confidence_kind: 'softmax'}, catalog, IL);
  assert.equal(ok.title, 'Deck: próximo slide'); assert.match(ok.detail, /91%/);
  IL.setOrigin('DEMO'); assert.equal(IL.srcName('device'), 'Simulador');
  IL.setOrigin('ESP32_HW'); assert.equal(IL.srcName('device'), 'TinyML');
});

test('buffer por cursor não duplica nem cresce sem limite', () => {
  const {mergeById} = load().LabCore, buf = [];
  mergeById(buf, [{seq: 1}, {seq: 2}], 'seq', 3);
  mergeById(buf, [{seq: 2}, {seq: 3}, {seq: 4}], 'seq', 3);
  assert.deepEqual(buf.map(x => x.seq), [2, 3, 4]);
});

test('música: escala, nota por distância (perto = agudo) e camada cíclica do looper', () => {
  const {scaleNotes, pickNote, valueAt, noteName, loopSeconds} = load().AirMusicLib;
  const notes = scaleNotes(57, 'pent_major', 2);
  assert.equal(notes.length, 11); assert.equal(noteName(notes[0]), 'A3');
  assert.equal(pickNote(0, notes), notes.at(-1)); assert.equal(pickNote(1, notes), notes[0]); assert.equal(pickNote(null, notes), null);
  const ev = [{t: 0.5, midi: 60}, {t: 1.0, midi: null}, {t: 2.0, midi: 64}];
  assert.equal(valueAt(ev, 0.2), 64); assert.equal(valueAt(ev, 0.7), 60); assert.equal(valueAt(ev, 1.5), null); assert.equal(valueAt(ev, 2.2), 64);
  assert.ok(Math.abs(loopSeconds(90, 2) - 5.333) < 1e-3);
});

test('canvas: a mola segue o alvo sem ultrapassar', () => {
  const {spring} = load().MotionCanvasLib;
  let v = 0, vel = 0, max = 0;
  for (let i = 0; i < 120; i++) { [v, vel] = spring(v, vel, 1, 9, 1 / 60); max = Math.max(max, v); }
  assert.ok(v > 0.99 && max <= 1.0001);
});

test('rejeições agregadas por motivo, maiores primeiro', () => {
  const {rejectionTotals} = load().IntelLib;
  const rows = rejectionTotals({rules: {'rejected:cooldown': 3, dispatched: 2}, ir: {'rejected:disarmed': 5, 'rejected:cooldown': 1}});
  assert.deepEqual(JSON.parse(JSON.stringify(rows)), [['disarmed', 5], ['cooldown', 4]]);
});

// ---- Motion Intelligence · ML acadêmico. FIXTURES de teste (formato de /api/ml/*, valores fictícios só para lógica).
test('ML: estado do serviço distingue não configurado, indisponível, 403, pendente, inválido e publicado', () => {
  const {serviceView} = load().IntelLib.ML;
  assert.equal(serviceView(null).state, 'idle');
  assert.equal(serviceView({code: 0, net: true}).label, 'Sem comunicação');
  assert.equal(serviceView({code: 403, data: {}}).label, 'Chave local expirada');
  assert.equal(serviceView({code: 503, data: {error: 'ml_service_not_configured', status: 'unavailable'}}).state, 'off');
  assert.equal(serviceView({code: 503, data: {error: 'ml_service_unavailable', metrics: null}}).label, 'Serviço ML indisponível');
  assert.equal(serviceView({code: 200, data: {status: 'pending', deployment_status: 'pending'}}).label, 'Nenhum modelo publicado');
  assert.equal(serviceView({code: 200, data: {status: 'pending', deployment_status: 'invalid'}}).label, 'Publicação inválida');
  assert.equal(serviceView({code: 200, data: {status: 'ready', deployment_status: 'published', model_name: 'mlp_compact', model_sha256: 'a'.repeat(64)}}).state, 'ok');
});

test('ML: coorte exibida nunca é pendente; REAL vence quando avaliado; null não vira zero', () => {
  const {pickCohort, provOf} = load().IntelLib.ML;
  const evals = {physical_validation: 'pending', real: {status: 'pending', metrics: null}, synthetic: {status: 'invalid'}, demo: {status: 'evaluated'}};
  assert.equal(pickCohort(evals, 'real', 'demo'), 'demo');
  assert.equal(pickCohort(evals, null, null), 'demo');
  assert.equal(pickCohort({real: {status: 'pending'}, synthetic: {status: 'pending'}, demo: {status: 'pending'}}, null, 'demo'), null);
  assert.equal(pickCohort({real: {status: 'evaluated'}, demo: {status: 'evaluated'}}, null, null), 'real');
  assert.equal(provOf('demo').kind, 'demo'); assert.equal(provOf('synthetic').kind, 'synthetic');
  assert.equal(provOf(null).kind, 'pending'); assert.equal(provOf('synthetic_simulator').kind, 'pending');
});

test('ML: previsões ordenadas por data e amostras de inferência só do trecho contínuo', () => {
  const {sortedPredictions, samplesFromFrames, inferOrigin} = load().IntelLib.ML;
  const s = sortedPredictions({items: [{session_id: 'a', generated_at_iso: '2026-11-11T20:03:28Z'}, null, {session_id: 'b', generated_at_iso: '2026-11-11T20:05:12Z'}]});
  assert.deepEqual(s.map(p => p.session_id), ['b', 'a']);
  assert.equal(sortedPredictions({status: 'pending', items: []}).length, 0);
  // Reconexão no meio: ts reinicia e só o trecho final (crescente) é enviado.
  const frames = [...Array(5)].map((_, i) => ({ts: 9000 + i, d: 20, v: true, ir: false})).concat([...Array(12)].map((_, i) => ({ts: i * 75, d: i === 3 ? null : 15, v: i !== 3, ir: i === 4})));
  const out = samplesFromFrames(frames);
  assert.equal(out.length, 12); assert.equal(out[0].ts_ms, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(out[3])), {ts_ms: 225, distance_cm: null, valid_ultrasonic: false, ir_detected: false});
  assert.equal(samplesFromFrames(frames.slice(0, 5)), null);
  assert.equal(inferOrigin('ESP32_HW'), 'real'); assert.equal(inferOrigin('DEMO'), 'demo'); assert.equal(inferOrigin('NONE'), null);
});

test('Operação: serviços na ordem do fluxo, com estado em texto e tempo no relógio do servidor', () => {
  const ML = load().IntelLib.ML;
  const monitor = {generated_at_iso: '2026-12-01T03:40:00+00:00', services: [
    {name: 'api', status: 'up', latency_ms: 0, since_iso: '2026-12-01T03:30:00+00:00'},
    {name: 'dashboard', status: 'up', latency_ms: 0.8, since_iso: '2026-12-01T03:39:30+00:00'},
    {name: 'postgres', status: 'down', latency_ms: null, detail: 'ConnectionRefusedError', since_iso: '2026-12-01T03:39:15+00:00'},
    {name: 'mqtt', status: 'up', latency_ms: 0.9, since_iso: null},
    {name: 'airflow', status: 'pending', latency_ms: null, since_iso: null}]};
  const services = ML.opsServices(monitor);
  assert.deepEqual(Array.from(services, s => s.name), ['mqtt', 'postgres', 'airflow', 'api', 'dashboard']);
  const by = Object.fromEntries(services.map(s => [s.name, s]));
  assert.equal(by.api.label, 'API de inferência'); assert.equal(by.api.detail, 'no ar há 10 min'); assert.equal(by.api.latency, '');
  assert.equal(by.postgres.state, 'bad'); assert.equal(by.postgres.detail, 'fora do ar há 45 s'); assert.equal(by.postgres.reason, 'ConnectionRefusedError');
  assert.equal(by.mqtt.detail, 'no ar'); assert.equal(by.mqtt.latency, '0,9 ms');      // sem "desde": nada de datas inventadas
  assert.equal(by.airflow.state, 'pending');
  assert.deepEqual(JSON.parse(JSON.stringify(ML.opsSummary(monitor))), {text: '1 de 5 serviços fora do ar', on: false});
  monitor.services.forEach(s => { s.status = 'up'; });
  assert.deepEqual(JSON.parse(JSON.stringify(ML.opsSummary(monitor))), {text: '5 serviços no ar', on: true});
  assert.equal(ML.opsSummary(null).text, ''); assert.equal(ML.opsServices({}).length, 0);
  assert.equal(ML.sinceText(null, '2026-12-01T03:40:00+00:00'), '');
});

test('Operação: indicadores dizem a origem; ausência vira pendente; acerto em sessões novas vem separado', () => {
  const ML = load().IntelLib.ML;
  const monitor = {generated_at_iso: '2026-12-01T03:40:00+00:00', services: [{name: 'postgres', status: 'up'}, {name: 'airflow', status: 'up'}],
    model: {status: 'ready', model_name: 'mlp_compact', model_sha256: 'a'.repeat(64)},
    ingestion: {labelled_sessions: {real: 0, synthetic: 0, demo: 11}, storage: {engine: 'postgresql', status: 'up', labelled_sessions: {demo: {sessions: 11, samples: 1961}}},
      telemetry: {samples: 21092, devices: 1, sessions: 1, samples_per_second: 14.3, dropped_total: 0, last_received_at_iso: '2026-12-01T03:39:59+00:00'}},
    inference: {sessions_predicted: 11, live_devices: 1, evaluated_windows: 873, window_accuracy: 0.989, unseen_sessions: 1, unseen_windows: 81, unseen_window_accuracy: 0.975, errors: 0},
    pipeline: {published_at_iso: '2026-12-01T03:29:00+00:00', last_trained: {dataset_sha256: 'b'.repeat(64), cohort: 'demo', experiment_id: 'exp_1'}}};
  const rows = Object.fromEntries(ML.opsIndicators(monitor).map(r => [r.k, r]));
  assert.equal(rows['Leituras por segundo'].v, '14,3'); assert.equal(rows['Leituras guardadas'].v, '21.092'); assert.match(rows['Leituras guardadas'].scope, /PostgreSQL · 1 dispositivo$/);
  assert.equal(rows['Sessões rotuladas'].v, '11'); assert.match(rows['Sessões rotuladas'].scope, /PostgreSQL/);
  assert.equal(rows['Acerto em sessões novas'].v, '97,5%'); assert.match(rows['Acerto em sessões novas'].scope, /81 janelas · 1 sessão fora do treino/);
  assert.match(rows['Acerto em todas as sessões'].scope, /otimista/);
  assert.equal(ML.telemetryAge(monitor), 1);
  const path = ML.opsPipeline(monitor);
  assert.deepEqual(Array.from(path, n => n[0]), ['Dispositivo', 'Banco', 'Airflow', 'Publicação', 'API']);
  assert.deepEqual(Array.from(path, n => n[1]), ['ok', 'ok', 'ok', 'ok', 'ok']);
  assert.equal(path[1][2], 'PostgreSQL'); assert.match(path[2][3], /exp exp_1/); assert.equal(path[4][2], 'MLP compacto');
  // Sem sessões novas ainda: o número não é inventado nem copiado do acerto geral.
  monitor.inference.unseen_window_accuracy = null; monitor.inference.unseen_windows = 0; monitor.inference.unseen_sessions = 0;
  const pending = ML.opsIndicators(monitor).find(r => r.k === 'Acerto em sessões novas');
  assert.equal(pending.v, '—'); assert.equal(pending.pending, true); assert.match(pending.scope, /nenhuma sessão fora do treino/);
  // Banco fora do ar: o caminho mostra onde parou, e a API segue marcada como ativa.
  monitor.ingestion.telemetry = {status: 'unavailable'}; monitor.ingestion.storage.status = 'unavailable'; monitor.services[0].status = 'down';
  const down = ML.opsPipeline(monitor);
  assert.equal(down[1][1], 'bad'); assert.equal(down[1][2], 'PostgreSQL fora do ar'); assert.equal(down[4][1], 'ok');
  assert.equal(ML.opsIndicators(monitor)[0].v, '—'); assert.equal(ML.telemetryAge(monitor), null);
  assert.deepEqual(Array.from(ML.opsPipeline(null), n => n[1]), ['pending', 'pending', 'pending', 'pending', 'pending']);
});

test('Inferências: acerto separado por sessão nova ou vista; transição fica fora da conta', () => {
  const ML = load().IntelLib.ML;
  const session = (id, seen, predicted, expected, evaluated, at) => ({session_id: id, scope: 'last_window_of_session', seen_in_training: seen, generated_at_iso: at,
    class_names: ['NEUTRAL', 'APPROACH', 'RETREAT', 'HOLD'], evaluated_windows: evaluated.filter(Boolean).length,
    window_accuracy: predicted.filter((p, i) => evaluated[i] && p === expected[i]).length / evaluated.filter(Boolean).length,
    timeline: {t_ms: predicted.map((_, i) => 700 + i * 140), predicted, expected, evaluated, confidence: predicted.map(() => 0.9)}});
  const preds = {items: [
    session('nova', false, [0, 0, 1, 1, 1, 3], [0, 0, 0, 1, 1, 1], [true, true, false, true, true, true], '2026-12-01T03:40:00'),
    session('vista', true, [0, 0, 2, 2], [0, 0, 2, 2], [true, true, true, true], '2026-12-01T03:41:00'),
    {session_id: 'boot_x', scope: 'live_iot_unlabelled', generated_at_iso: '2026-12-01T03:42:00', timeline: {t_ms: [1], predicted: [0], confidence: [1]}}]};
  assert.deepEqual(Array.from(ML.labelledSessions(preds), p => p.session_id), ['vista', 'nova']);      // o dispositivo ao vivo não é sessão rotulada
  const summary = ML.inferenceSummary(preds);
  assert.equal(summary.unseen.sessions, 1); assert.equal(summary.unseen.windows, 5); assert.equal(summary.unseen.accuracy, 0.8);
  assert.equal(summary.seen.windows, 4); assert.equal(summary.seen.accuracy, 1);
  assert.equal(ML.inferenceSummary(null).unseen.accuracy, null);
  const view = ML.timelineView(preds.items[0]);
  assert.equal(view.windows.length, 6); assert.equal(view.labelled, 5); assert.equal(view.misses, 1);
  // A terceira janela errou o rótulo dominante, mas é de transição: aparece apagada e não conta como erro.
  assert.equal(view.windows[2].miss, false); assert.equal(view.windows[2].evaluated, false); assert.equal(view.windows[5].miss, true);
  assert.deepEqual(JSON.parse(JSON.stringify(view.segments)), [{cls: 0, start: 700, end: 980}, {cls: 1, start: 1120, end: 1400}]);
  assert.equal(ML.timelineView({timeline: {t_ms: [], predicted: []}}), null); assert.equal(ML.timelineView(null), null);
  // Previsões antigas, sem a marcação: todas as janelas rotuladas contam.
  const old = session('antiga', false, [0, 1], [0, 0], [true, true], '2026-12-01T03:00:00'); delete old.timeline.evaluated;
  assert.equal(ML.timelineView(old).misses, 1);
});

test('Inferências: sessões reais aparecem mesmo com mais de 40 previsões DEMO recentes', () => {
  const {ledgerPredictions, pickInferenceSession} = load().IntelLib.ML;
  const session = (id, origin, day, seen, stress = false) => ({
    session_id: id, input_origin: origin, scope: 'last_window_of_session',
    generated_at_iso: `2026-12-${day}T12:00:00Z`, timeline: {predicted: [0]},
    seen_in_training: seen, stress_test: stress,
  });
  const demo = Array.from({length: 50}, (_, i) => session(`demo-${i}`, 'demo', '11', false));
  const real = Array.from({length: 5}, (_, i) => session(`treino-${i}`, 'real', '06', true));
  real.push(session('estresse', 'real', '07', false, true),
    session('p06-1', 'real', '03', false), session('p06-2', 'real', '04', false));
  const preds = {items: [...demo, ...real]};

  const ledger = ledgerPredictions(preds);
  assert.equal(ledger.length, 40);
  assert.equal(ledger.slice(0, 8).every(p => p.input_origin === 'real'), true);
  assert.equal(ledger.slice(8).every(p => p.input_origin === 'demo'), true);
  assert.equal(pickInferenceSession(preds, null).session_id, 'p06-2');
  assert.equal(pickInferenceSession(preds, 'demo-0').session_id, 'demo-0');
  assert.equal(pickInferenceSession({items: demo}, null).session_id, 'demo-0');
});

test('Grid Search: todas as combinações por modelo e a escolhida; experimento sem busca cai no ajuste antigo', () => {
  const ML = load().IntelLib.ML;
  const search = {status: 'evaluated', method: 'grid', caveat: 'Seleção na CV de desenvolvimento.', models: {
    knn: {best_params: {knn_n_neighbors: 3, knn_weights: 'distance'}, best_cv_f1_macro: 0.949, evaluated_combinations: 2, trials: [
      {params: {knn_n_neighbors: 3, knn_weights: 'uniform'}, cv_f1_macro: 0.91, cv_f1_macro_std: 0.02, generalization_gap: 0.05},
      {params: {knn_n_neighbors: 3, knn_weights: 'distance'}, cv_f1_macro: 0.949, cv_f1_macro_std: 0.01, generalization_gap: 0.05}]},
    logistic_regression_baseline: {best_params: {lr_c: 100.0}, best_cv_f1_macro: 0.985, evaluated_combinations: 2, trials: [
      {params: {lr_c: 0.01}, cv_f1_macro: 0.75}, {params: {lr_c: 100.0}, cv_f1_macro: 0.985}]},
    mlp_compact: {best_params: {mlp_hidden_layers: [32, 16], mlp_alpha: 0.0001}, best_cv_f1_macro: 0.991, evaluated_combinations: 1, trials: [
      {params: {mlp_hidden_layers: [32, 16], mlp_alpha: 0.0001}, cv_f1_macro: 0.991}]}}};
  const view = ML.gridSearchView(search);
  assert.equal(view.method, 'Grid Search'); assert.equal(view.total, 5);
  assert.deepEqual(Array.from(view.rows, r => r.name), ['logistic_regression_baseline', 'mlp_compact', 'knn']);      // mesma ordem da comparação de modelos
  const knn = view.rows[2];
  assert.equal(knn.bestText, 'k 3 · pesos distância'); assert.deepEqual(Array.from(knn.trials, t => t.chosen), [false, true]);
  assert.equal(view.rows[0].bestText, 'C 100'); assert.equal(view.rows[1].bestText, 'camadas 32×16 · alpha 0,0001');
  assert.equal(ML.gridSearchView({status: 'not_requested'}), null); assert.equal(ML.gridSearchView(null), null);
  assert.equal(ML.gridSearchView({...search, method: 'random'}).method, 'Random Search');
  // Profundidade nula é árvore sem limite; a profundidade do estimador base do AdaBoost tem nome próprio; o perfil da grade aparece.
  assert.equal(view.profile, ''); assert.equal(ML.gridSearchView({...search, profile: 'compact'}).profile, 'grade compacta');
  assert.equal(ML.gridSearchView({...search, profile: 'full'}).profile, 'grade completa');
  const deep = ML.gridSearchView({status: 'evaluated', method: 'grid', profile: 'full', models: {
    decision_tree: {best_params: {dt_max_depth: null, dt_min_samples_leaf: 1}, best_cv_f1_macro: 0.909, evaluated_combinations: 2, trials: [
      {params: {dt_max_depth: 16, dt_min_samples_leaf: 1}, cv_f1_macro: 0.9}, {params: {dt_max_depth: null, dt_min_samples_leaf: 1}, cv_f1_macro: 0.909}]},
    adaboost: {best_params: {ada_n_estimators: 400, ada_learning_rate: 1.0, ada_base_depth: 3}, best_cv_f1_macro: 0.966, evaluated_combinations: 1, trials: [
      {params: {ada_n_estimators: 400, ada_learning_rate: 1.0, ada_base_depth: 3}, cv_f1_macro: 0.966}]}}});
  const tree = deep.rows.find(r => r.name === 'decision_tree'), ada = deep.rows.find(r => r.name === 'adaboost');
  assert.equal(tree.bestText, 'profundidade sem limite · mín. por folha 1'); assert.deepEqual(Array.from(tree.trials, t => t.chosen), [false, true]);
  assert.equal(ada.bestText, 'estimadores 400 · taxa 1 · profundidade da base 3');
});

test('Inferências: experimento real conta à parte e não se mistura ao modelo publicado', () => {
  const ML = load().IntelLib.ML;
  const item = (id, extra, accuracy, windows) => ({session_id: id, scope: 'last_window_of_session', generated_at_iso: '2026-12-03T10:00:00',
    class_names: ['NEUTRAL', 'APPROACH', 'RETREAT', 'HOLD'], evaluated_windows: windows, window_accuracy: accuracy,
    timeline: {t_ms: [700], predicted: [0], expected: [0], evaluated: [true], confidence: [1]}, ...extra});
  const preds = {items: [
    item('demo', {seen_in_training: false}, 1, 10),
    item('p06', {source: 'ml_reference', seen_in_training: false, stress_test: false}, 0.9, 100),
    item('p01', {source: 'ml_reference', seen_in_training: true, stress_test: false}, 0.99, 100),
    item('p05', {source: 'ml_reference', seen_in_training: false, stress_test: true}, 0.24, 50)]};
  const summary = ML.inferenceSummary(preds);
  assert.equal(summary.unseen.sessions, 1); assert.equal(summary.unseen.accuracy, 1);    // só o modelo publicado
  assert.equal(summary.seen.sessions, 0);                                                // pessoa de desenvolvimento real fica fora
  assert.equal(summary.real.sessions, 1); assert.equal(summary.real.accuracy, 0.9);
  assert.equal(summary.stress.sessions, 1); assert.equal(summary.stress.accuracy, 0.24);
});

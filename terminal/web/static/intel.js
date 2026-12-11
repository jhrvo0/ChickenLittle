'use strict';
/* Motion Intelligence — telemetria, comparação de reconhecedores, coleta e avaliação.
   Regra de honestidade da interface: número real só aparece com origem dita (real, sintético,
   pendente). Confiança só é desenhada como barra quando é probabilística (ML/TinyML). */
(() => {
  const GLYPH = {APPROACH: '↓', RETREAT: '↑', HOLD: '■', IR_TAP: '•', IR_HOLD: '◉', IR_ON: '+', IR_OFF: '−'};
  const GESTURE_PT = {APPROACH: 'Aproximar', RETREAT: 'Afastar', HOLD: 'Segurar', LONG_HOLD: 'Segurar 5 s', NEUTRAL: 'Repouso', IR_TAP: 'Toque IR', IR_HOLD: 'Toque longo IR', IR_ON: 'IR ativo', IR_OFF: 'IR livre', IMPULSE: 'Impulso', DOUBLE: 'Duplo'};
  const SOURCE_PT = {rules: 'Regras', ml: 'ML host', device: 'TinyML', ir: 'IR', presence: 'Presença', ui: 'Interface'};
  const REASON_PT = {
    disarmed: 'gestos pausados', low_confidence: 'confiança baixa', cooldown: 'cooldown', repeat_lock: 'repetição bloqueada',
    out_of_zone: 'fora da zona ativa', stale_signal: 'sinal atrasado', unmapped: 'sem ação no perfil', external_disabled: 'ações no sistema desligadas',
    external_unavailable: 'teclas indisponíveis', rate_limited: 'limite de taxa', no_module: 'nenhum módulo aberto', not_core_gesture: 'gesto experimental',
    after_long_hold: 'após segurar: vale se a mão ficar',
    exit_after_long_hold: 'mão saiu após segurar (retirada)',
  };
  let ORIGIN = 'NONE';
  const setOrigin = o => { ORIGIN = o || 'NONE'; };
  /** Na demonstração a faixa "device" é o detector heurístico do simulador, não o TinyML. */
  const srcName = s => s === 'device' && ORIGIN === 'DEMO' ? 'Simulador' : (SOURCE_PT[s] || s);
  const LANES = ['rules', 'ml', 'device'];
  const LANE_COLOR = {rules: '#ecebe6', ml: '#a99cf0', device: '#dc8fb0'};
  const fmt = (v, d = 1) => v === null || v === undefined ? '—' : Number(v).toLocaleString('pt-BR', {minimumFractionDigits: d, maximumFractionDigits: d});
  const pct = v => v === null || v === undefined ? '—' : Math.round(v * 100) + '%';
  const reasonText = r => r ? (REASON_PT[r] || String(r)) : '';

  function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }

  /** Agrupa contagens do motor ({fonte: {"rejected:motivo": n}}) por motivo. Pura. */
  function rejectionTotals(counts) {
    const out = {};
    for (const bucket of Object.values(counts || {})) for (const [k, n] of Object.entries(bucket)) {
      if (k.startsWith('rejected:')) { const r = k.slice(9); out[r] = (out[r] || 0) + n; }
    }
    return Object.entries(out).sort((a, b) => b[1] - a[1]);
  }

  // ------------------------------------------------------------ gráfico
  function drawChart(canvas, frames, events, settings) {
    const dpr = Math.min(2, window.devicePixelRatio || 1), rect = canvas.getBoundingClientRect();
    const w = Math.round(rect.width * dpr), h = Math.round(rect.height * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    const N = 220, maxCm = 90, laneH = 22 * dpr, top = laneH * 3 + 18 * dpr, irH = 3 * dpr, bottom = h - irH - 14 * dpr, left = 64 * dpr, right = w - 4 * dpr;
    const mono = `500 ${9.5 * dpr}px "Cascadia Mono", Consolas, monospace`;
    // trilhas de eventos (sempre desenhadas, para a tela vazia já mostrar a estrutura)
    ctx.font = mono; ctx.textAlign = 'left';
    LANES.forEach((lane, i) => {
      const y = laneH * i + laneH / 2;
      ctx.fillStyle = LANE_COLOR[lane]; ctx.globalAlpha = .75; ctx.fillText(srcName(lane).toUpperCase(), 0, y + 3 * dpr); ctx.globalAlpha = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.05)'; ctx.lineWidth = dpr; ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
    });
    if (!frames.length) {
      ctx.strokeStyle = '#3d3c39'; ctx.setLineDash([3 * dpr, 5 * dpr]); ctx.beginPath(); ctx.moveTo(left, (top + bottom) / 2); ctx.lineTo(right, (top + bottom) / 2); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = '#64625d'; ctx.textAlign = 'center'; ctx.fillText('SEM FRAMES · CONECTE A ESP32 OU A DEMONSTRAÇÃO', (left + right) / 2, (top + bottom) / 2 - 12 * dpr); return;
    }
    const last = frames[frames.length - 1].seq, first = last - N + 1;
    const X = seq => left + (seq - first) / (N - 1) * (right - left);
    const Y = cm => top + (1 - Math.min(maxCm, Math.max(0, cm)) / maxCm) * (bottom - top);
    if (settings) {
      ctx.fillStyle = 'rgba(124,201,192,0.04)';
      ctx.fillRect(left, Y(settings.far_cm), right - left, Y(settings.near_cm) - Y(settings.far_cm));
    }
    ctx.strokeStyle = 'rgba(255,255,255,0.05)'; ctx.fillStyle = '#64625d'; ctx.lineWidth = dpr; ctx.textAlign = 'right';
    for (const cm of [20, 45, 70]) { const y = Y(cm); ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke(); ctx.fillText(cm + ' cm', left - 10 * dpr, y + 3 * dpr); }
    const visible = frames.filter(f => f.seq >= first);
    // IR: barra de luz na base
    ctx.fillStyle = 'rgba(255,255,255,0.05)'; ctx.fillRect(left, h - irH - 2 * dpr, right - left, irH);
    ctx.fillStyle = '#e2a15c';
    const step = (right - left) / (N - 1);
    for (const f of visible) if (f.ir) ctx.fillRect(X(f.seq) - step / 2, h - irH - 2 * dpr, step + .5, irH);
    ctx.textAlign = 'left'; ctx.fillStyle = '#64625d'; ctx.fillText('IR', 0, h - 1 * dpr);
    // bruta (pontos) e falhas de leitura (marcas na base)
    ctx.fillStyle = 'rgba(124,201,192,0.35)';
    for (const f of visible) if (f.d !== null && f.v) ctx.fillRect(X(f.seq) - .75 * dpr, Y(f.d) - .75 * dpr, 1.5 * dpr, 1.5 * dpr);
    ctx.fillStyle = 'rgba(224,115,95,0.7)';
    for (const f of visible) if (!f.v) ctx.fillRect(X(f.seq) - .5 * dpr, bottom - 5 * dpr, dpr, 5 * dpr);
    // filtrada
    ctx.strokeStyle = '#7cc9c0'; ctx.lineWidth = 1.5 * dpr; ctx.lineJoin = 'round'; ctx.beginPath(); let pen = false;
    for (const f of visible) { if (f.f === null) { pen = false; continue; } const x = X(f.seq), y = Y(f.f); pen ? ctx.lineTo(x, y) : ctx.moveTo(x, y); pen = true; }
    ctx.stroke();
    // eventos: cheio = executado/enviado · contorno = observado · tracejado = rejeitado
    ctx.textAlign = 'center'; ctx.font = `500 ${10 * dpr}px "Cascadia Mono", Consolas, monospace`;
    for (const e of events) {
      if (e.frame_seq < first) continue;
      const lane = LANES.indexOf(e.source); if (lane < 0) continue;
      const x = X(e.frame_seq), y = laneH * lane + laneH / 2, color = LANE_COLOR[e.source], r = 7.5 * dpr;
      if (e.status === 'executed' || e.status === 'dispatched') {
        ctx.strokeStyle = color; ctx.globalAlpha = .25; ctx.lineWidth = dpr; ctx.beginPath(); ctx.moveTo(x, y + r); ctx.lineTo(x, bottom); ctx.stroke(); ctx.globalAlpha = 1;
        ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); ctx.fillStyle = '#0a0a0b';
      } else {
        ctx.fillStyle = '#0a0a0b'; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
        ctx.globalAlpha = e.status === 'observed' ? 0.55 : 1;
        ctx.strokeStyle = color; ctx.lineWidth = dpr; ctx.setLineDash(e.status === 'rejected' ? [2 * dpr, 2 * dpr] : []); ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = color;
      }
      ctx.fillText(GLYPH[e.gesture] || '?', x, y + 3.5 * dpr);
      ctx.globalAlpha = 1;
    }
  }

  // ------------------------------------------------------------ painéis
  function renderRecognizers(root, lab) {
    const driver = lab.store.settings.driver;
    root.replaceChildren(...lab.recognizers.map(r => {
      const card = el('article', 'panel rec-card'); card.dataset.driver = String(r.source === driver);
      const head = el('header', 'panel-head');
      const title = el('div'); title.append(el('span', 'eyebrow', r.source === 'device' ? 'embarcado' : 'host'), el('h2', '', r.label));
      head.append(title); card.append(head);
      const badges = el('div', 'rec-badges');
      if (r.source === driver) badges.append(el('span', 'badge driver', 'controla os módulos'));
      if (!r.available) badges.append(el('span', 'badge off', r.source === 'device' ? 'sem ESP32' : 'indisponível'));
      if (r.origin === 'synthetic') badges.append(el('span', 'badge synthetic', 'treino sintético'));
      if (r.origin === 'real') badges.append(el('span', 'badge real', 'treino real'));
      if (r.origin === 'deterministic') badges.append(el('span', 'badge', 'sem treino'));
      if (r.origin === 'simulator') badges.append(el('span', 'badge demo', 'simulador'));
      if (r.model) badges.append(el('span', 'badge', r.model.model_name));
      card.append(badges);
      const lastRaw = r.last_raw;
      const lastBox = el('div', 'rec-last');
      lastBox.append(el('b', '', lastRaw ? (GESTURE_PT[lastRaw.label] || lastRaw.label) : '—'), el('span', 'hint', r.source === 'device' ? 'último evento' : 'última janela'));
      card.append(lastBox);
      if (r.kind === 'ml' && lastRaw && typeof lastRaw.confidence === 'number') {
        const bar = el('div', 'conf'), fill = el('span'); fill.style.width = pct(lastRaw.confidence); bar.append(fill); card.append(bar);
      }
      const grid = el('dl', 'kv-grid');
      const kv = (k, v) => { const d = el('div', 'kv'); d.append(el('dt', '', k), el('b', '', v)); grid.append(d); };
      if (r.source !== 'device') {
        kv('Janelas', String(r.windows)); kv('Eventos', String(r.events));
        kv('Latência média', r.latency.mean_ms === null ? '—' : fmt(r.latency.mean_ms, 3) + ' ms');
        kv('Latência p95', r.latency.p95_ms === null ? '—' : fmt(r.latency.p95_ms, 3) + ' ms');
      } else {
        kv('Eventos recebidos', String(r.events)); kv('Origem no fio', lastRaw ? lastRaw.wire_source : '—');
      }
      card.append(grid);
      const note = el('p', 'hint', `Confiança: ${r.confidence_meaning}.` + (r.error ? ' ' + r.error : '') + (r.note ? ' ' + r.note : ''));
      card.append(note);
      return card;
    }));
  }

  function renderFlow(root, lab, live) {
    const a = lab.agreement, p = lab.sample_period;
    const items = [
      ['Regras × ML', a.rules_vs_ml.rate === null ? '—' : pct(a.rules_vs_ml.rate)],
      ['Regras × TinyML', a.rules_vs_device.rate === null ? '—' : pct(a.rules_vs_device.rate)],
      ['Só regras / só ML', `${a.rules_vs_ml.only_a} / ${a.rules_vs_ml.only_b}`],
      ['Período médio', p ? fmt(p.mean_ms, 1) + ' ms' : '—'],
      ['Período p95', p ? p.p95_ms + ' ms' : '—'],
      ['Idade do último frame', live && live.age_ms !== null ? live.age_ms + ' ms' : '—'],
    ];
    root.replaceChildren(...items.map(([k, v]) => { const d = el('div', 'kv'); d.append(el('span', '', k), el('b', '', v)); return d; }));
  }

  function renderRejections(root, lab) {
    const rows = rejectionTotals(lab.counts);
    if (!rows.length) { root.replaceChildren(el('p', 'hint', 'Nenhuma rejeição registrada ainda.')); return; }
    const max = rows[0][1];
    root.replaceChildren(...rows.slice(0, 9).map(([reason, n]) => {
      const row = el('div', 'bar-row'), track = el('div', 'track'), fill = el('span');
      fill.style.width = (100 * n / max) + '%'; track.append(fill);
      row.append(el('span', '', reasonText(reason)), track, el('span', 'n', String(n))); return row;
    }));
  }

  function renderHistory(body, events) {
    const rows = events.filter(e => e.gesture && !['IR_ON', 'IR_OFF'].includes(e.gesture)).slice(-60).reverse();
    body.replaceChildren(...rows.map(e => {
      const tr = el('tr');
      tr.append(el('td', 'mono', (e.t / 1000).toFixed(1) + ' s'));
      const src = el('td'); src.append(el('span', 'src ' + e.source, srcName(e.source))); tr.append(src);
      tr.append(el('td', '', GESTURE_PT[e.gesture] || e.gesture));
      tr.append(el('td', 'mono', e.confidence_kind === 'softmax' ? pct(e.confidence) : e.confidence_kind === 'rule' ? 'n/a' : '—'));
      const out = el('td'); out.append(el('span', 'out ' + e.status, e.status === 'rejected' ? reasonText(e.reason) : e.status === 'observed' ? 'observado' : e.status === 'dispatched' ? 'enviado ao módulo' : e.status === 'deferred' ? 'aguardando a mão sair' : 'executado')); tr.append(out);
      tr.append(el('td', 'mono', e.action || '—'));
      return tr;
    }));
  }

  function confusion(names, matrix) {
    const table = el('table', 'cm'), head = el('tr'); head.append(el('th', 'row', 'real \\ prev.'));
    for (const n of names) head.append(el('th', '', n.slice(0, 4)));
    table.append(head);
    const max = Math.max(1, ...matrix.flat());
    matrix.forEach((row, i) => {
      const tr = el('tr'); tr.append(el('th', 'row', names[i]));
      row.forEach((v, j) => { const td = el('td', '', String(v)); const a = v / max; td.style.background = i === j ? `rgba(124,201,192,${0.08 + 0.5 * a})` : v ? `rgba(224,115,95,${0.08 + 0.5 * a})` : 'rgba(255,255,255,0.025)'; tr.append(td); });
      table.append(tr);
    });
    return table;
  }

  function renderEvaluation(realRoot, synthRoot, data) {
    const real = data && data.evaluation ? data.evaluation.real : null;
    if (!real) realRoot.replaceChildren(el('div', 'pending', 'Clique em Avaliar para calcular com as sessões reais gravadas.'));
    else if (real.status === 'pending') realRoot.replaceChildren(el('div', 'pending', real.message));
    else {
      const wrap = el('div');
      const meta = el('p', 'hint', `${real.sessions} sessão(ões) · participantes: ${real.participants.join(', ')} · avaliação por janela, mesma pureza de rótulo do pipeline.`);
      wrap.append(meta);
      if (real.caveat) wrap.append(el('p', 'warn', real.caveat));
      const grid = el('div', 'eval-grid');
      for (const [source, r] of Object.entries(real.results)) {
        const card = el('div', 'eval-card'); card.append(el('h3', '', SOURCE_PT[source] + (r.model_name ? ` · ${r.model_name}` : '')));
        if (!r.available) card.append(el('p', 'hint', r.error || 'Indisponível.'));
        else if (!r.windows) card.append(el('p', 'hint', 'Nenhuma janela rotulada válida.'));
        else {
          const big = el('div', 'metric-big', fmt(r.f1_macro, 3)); big.append(el('small', '', 'F1-macro'), el('span', 'tag real', 'real'));
          card.append(big, el('p', 'hint', `Acurácia ${fmt(r.accuracy, 3)} · falsa ativação em repouso ${pct(r.false_activation_rate_neutral)} · ${r.windows} janelas` + (r.trained_on && r.trained_on.length ? ` · treinado com: ${r.trained_on.join(', ')}` : '')));
          card.append(confusion(r.class_names, r.confusion_matrix));
        }
        grid.append(card);
      }
      wrap.append(grid); realRoot.replaceChildren(wrap);
    }
    const syn = data && data.evaluation ? data.evaluation.synthetic : null;
    if (!syn) { synthRoot.replaceChildren(el('p', 'hint', 'Relatório sintético não encontrado em data/reports/.')); return; }
    const table = el('table'), head = el('tr');
    for (const h of ['Modelo', 'F1 teste', 'Acurácia', 'Falsa ativação']) head.append(el('th', '', h));
    table.append(head);
    for (const [name, m] of Object.entries(syn.models)) { const tr = el('tr'); tr.append(el('td', '', name), el('td', '', fmt(m.test_f1_macro, 3)), el('td', '', fmt(m.accuracy, 3)), el('td', '', pct(m.false_activation_rate_neutral))); table.append(tr); }
    synthRoot.replaceChildren(el('p', 'warn', syn.disclaimer), table);
  }

  const COLLECT_LABEL = {...GESTURE_PT, NEUTRAL: 'Repouso', APPROACH: 'Aproximar', RETREAT: 'Afastar', HOLD: 'Segurar'};
  const COLLECT_READY = 'Conecte a ESP32 e informe o código do participante, como p01.';

  function renderCollect(ui, rec, sessions) {
    const active = !!rec?.active;
    ui.start.hidden = active; ui.stop.hidden = !active; ui.prompt.hidden = !active;
    ui.participant.disabled = active; ui.repeats.disabled = active;
    if (rec?.plan && !ui.plan.children.length) {
      ui.plan.replaceChildren(...rec.plan.map(stage => {
        const li = el('li', '', COLLECT_LABEL[stage.label]);
        li.append(el('span', '', `${stage.prepare_seconds} s de preparo + ${stage.capture_seconds} s de gravação`));
        return li;
      }));
    }
    const current = active ? rec.stage_in_repeat : 0;
    if (ui.plan.dataset.current !== String(current)) {
      ui.plan.dataset.current = String(current);
      Array.from(ui.plan.children).forEach((li, i) => {
        if (i + 1 === current) li.setAttribute('aria-current', 'step');
        else li.removeAttribute('aria-current');
      });
    }
    if (active && rec.phase) {
      const phase = rec.phase === 'capture' ? 'Gravando' : 'Prepare-se';
      const label = COLLECT_LABEL[rec.label] || rec.label;
      if (ui.phase.textContent !== phase) ui.phase.textContent = phase;
      if (ui.label.textContent !== label) ui.label.textContent = label;
      if (ui.text.textContent !== rec.prompt) ui.text.textContent = rec.prompt;
      ui.seconds.textContent = `${Math.ceil(rec.seconds_left)} s`;
      const remaining = Math.max(0, Math.min(100, 100 * rec.seconds_left / rec.phase_seconds));
      ui.ring.setAttribute('stroke-dashoffset', String(100 - remaining));
      ui.prompt.dataset.origin = rec.origin;
      ui.prompt.dataset.phase = rec.phase;
      const origin = rec.origin === 'real' ? 'ESP32' : 'Demonstração';
      const next = rec.next_label ? ` · Próximo: ${COLLECT_LABEL[rec.next_label]}` : '';
      ui.meta.textContent = `${origin} · Repetição ${rec.repeat}/${rec.repeats} · Etapa ${rec.stage_in_repeat}/${rec.plan.length}${next}`;
    }
    const last = rec?.last_result;
    let result = active ? '' : COLLECT_READY;
    if (last?.ok) result = `${last.message} ${last.samples} amostras. Sessão ${last.session_id}. Arquivo ${last.path}.`;
    if (last && !last.ok) result = [last.message, ...(last.errors || []), 'Nenhum arquivo desta sessão foi salvo.'].join(' ');
    if (ui.result.textContent !== result) ui.result.textContent = result;
    ui.result.dataset.outcome = last ? (last.ok ? 'saved' : 'failed') : '';
    ui.result.title = last?.warnings?.join(' ') || '';
    if (sessions) ui.sessions.textContent = `Sessões reais: ${sessions.real.length} · de demonstração: ${sessions.demo.length}.`;
  }

  // ================================================================ ML acadêmico (/api/ml/*)
  /* Três papéis de origem nunca se misturam: input_origin (dados da inferência), training_cohort
     (experimento que treinou o modelo publicado) e a coorte de cada avaliação. Ausente/null
     vira PENDENTE, nunca zero; nada sintético ou de demonstração é apresentado como validado na placa. */
  const SVGNS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs, text) { const n = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v)); if (text !== undefined) n.textContent = text; return n; }
  const CLASSES = ['NEUTRAL', 'APPROACH', 'RETREAT', 'HOLD'];
  const CLASS_GLYPH = {NEUTRAL: '○', APPROACH: '↓', RETREAT: '↑', HOLD: '■'};
  const COHORTS = ['real', 'synthetic', 'demo'];
  const COHORT_PT = {real: 'Dados físicos', synthetic: 'Simulador · verificação', demo: 'Demonstração'};
  const MODEL_PT = {logistic_regression_baseline: 'Regressão logística', decision_stump_baseline: 'Árvore depth 1', rule_baseline: 'Regras', decision_tree: 'Decision Tree', random_forest: 'Random Forest', mlp_compact: 'MLP compacto', knn: 'KNN', adaboost: 'AdaBoost'};
  const MODEL_ROLE = {logistic_regression_baseline: 'baseline aprendido', decision_stump_baseline: 'baseline aprendido', rule_baseline: 'referência · sem treino'};
  const MODEL_ORDER = ['logistic_regression_baseline', 'decision_stump_baseline', 'rule_baseline', 'decision_tree', 'random_forest', 'mlp_compact', 'knn', 'adaboost'];
  const PROV = {
    real: {kind: 'real', text: 'Real', long: 'Dados físicos declarados no corpus'},
    synthetic: {kind: 'synthetic', text: 'Sintético', long: 'Experimento sintético · verificação do pipeline'},
    demo: {kind: 'demo', text: 'Demo', long: 'Demonstração · dados sintéticos'},
  };
  const PENDING = {kind: 'pending', text: 'Pendente', long: 'Sem evidência'};
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  const f3 = v => isNum(v) ? fmt(v, 3) : '—';
  /** Confiança do serviço: nunca arredonda para 100% (não é certeza nem probabilidade calibrada). */
  const confPct = v => !isNum(v) ? '—' : v >= 0.995 && v < 1 ? '>99%' : v > 0 && v < 0.005 ? '<1%' : Math.round(v * 100) + '%';
  const modelName = n => MODEL_PT[n] || n || '—';
  const shortHash = h => typeof h === 'string' && h.length > 16 ? h.slice(0, 8) + '…' + h.slice(-4) : (h || '—');
  const provOf = origin => PROV[origin] || PENDING;
  function provTag(origin, prefix) { const p = provOf(origin); const t = el('span', 'tag ' + p.kind, (prefix ? prefix + ' · ' : '') + p.text); t.title = p.long; return t; }
  function cohortCaption(c) {
    return c === 'real' ? 'Avaliação offline sobre dados reais · benchmark na placa pendente'
      : c === 'synthetic' ? 'Sintético — verificação do pipeline · não é desempenho no hardware'
      : c === 'demo' ? 'Demonstração — dados sintéticos · não é desempenho no hardware' : '';
  }

  /** Estado do serviço a partir da última resposta de /api/ml/status. Pura. */
  function serviceView(res) {
    if (!res) return {state: 'idle', label: 'Serviço ML', detail: 'Aguardando a primeira leitura.'};
    if (res.net) return {state: 'bad', label: 'Sem comunicação', detail: 'O servidor local do MotionLab não respondeu.'};
    if (res.code === 403) return {state: 'bad', label: 'Chave local expirada', detail: 'O painel foi reiniciado: recarregue a página (F5).'};
    const err = res.data && res.data.error;
    if (res.code === 503 && err === 'ml_service_not_configured') return {state: 'off', label: 'Serviço ML não configurado', detail: 'Painel iniciado sem --ml-api-url. Os sinais ao vivo seguem normais.'};
    if (res.code !== 200 || !res.data) return {state: 'bad', label: 'Serviço ML indisponível', detail: 'API parada, sem resposta ou incompatível. Os sinais ao vivo seguem normais.'};
    const s = res.data;
    if (s.deployment_status === 'invalid') return {state: 'bad', label: 'Publicação inválida', detail: 'Hash ou bundle divergente: nenhuma classificação é feita.'};
    if (s.status !== 'ready') return {state: 'pending', label: 'Nenhum modelo publicado', detail: 'Inferência pendente até uma publicação explícita.'};
    return {state: 'ok', label: s.deployment_status === 'fixed' ? 'Modelo fixo' : 'Modelo publicado', detail: `${modelName(s.model_name)} · ${shortHash(s.model_sha256)}`};
  }
  function ageText(ms) {
    if (!isNum(ms)) return '';
    if (ms < 5000) return 'agora';
    if (ms < 60000) return `há ${Math.round(ms / 1000)} s`;
    if (ms < 3600000) return `há ${Math.round(ms / 60000)} min`;
    return `há ${Math.round(ms / 3600000)} h`;
  }
  function timeOf(iso) { const d = new Date(iso); return isNaN(d) ? '—' : d.toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', second: '2-digit'}); }
  function dateOf(iso) { const d = new Date(iso); return isNaN(d) ? '—' : d.toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit'}) + ' ' + d.toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'}); }

  /** Coorte exibida: a escolhida, senão a do treino publicado, senão a primeira avaliada (REAL primeiro). */
  function pickCohort(evals, preferred, trainingCohort) {
    if (!evals) return null;
    const ok = c => evals[c] && evals[c].status === 'evaluated';
    if (preferred && ok(preferred)) return preferred;
    if (trainingCohort && ok(trainingCohort)) return trainingCohort;
    return COHORTS.find(ok) || null;
  }
  /** Previsões persistidas válidas, mais recentes primeiro. */
  function sortedPredictions(data) {
    const items = data && Array.isArray(data.items) ? data.items.filter(p => p && typeof p === 'object') : [];
    return items.slice().sort((a, b) => String(b.generated_at_iso || '').localeCompare(String(a.generated_at_iso || '')));
  }
  /** Frames ao vivo → amostras de /api/ml/infer: só o trecho final com ts estritamente crescente (uma sessão). */
  function samplesFromFrames(frames, max = 512, min = 10) {
    const out = [];
    for (let i = frames.length - 1; i >= 0 && out.length < max; i--) {
      const f = frames[i];
      if (!Number.isInteger(f.ts) || f.ts < 0 || (out.length && f.ts >= out[0].ts_ms)) break;
      const d = isNum(f.d) ? f.d : null;
      out.unshift({ts_ms: f.ts, distance_cm: d, valid_ultrasonic: !!f.v && d !== null, ir_detected: !!f.ir});
    }
    return out.length >= min ? out : null;
  }
  const inferOrigin = origin => ({ESP32_HW: 'real', DEMO: 'demo'})[origin] || null;

  // ---------------------------------------------------------------- serviço
  function renderService(root, view, ageMs, stale) {
    const dot = el('span', 'sdot'); dot.dataset.state = view.state;
    const top = el('span', 'svc-top'); top.append(dot, el('b', '', view.label));
    const age = ageText(ageMs);
    root.replaceChildren(top, el('small', '', view.state === 'ok' ? view.detail : view.label === 'Serviço ML' ? view.detail : ''), el('small', 'svc-age' + (stale ? ' stale' : ''), age ? (stale ? 'desatualizado · leitura ' : 'leitura ') + age : ''));
    root.title = view.detail;
  }
  /** Linha única no topo de B e C: só aparece quando há algo a dizer. */
  function renderNotice(root, view, stale, lastOkIso) {
    const show = view.state !== 'ok' || stale;
    root.hidden = !show; if (!show) return;
    const dot = el('span', 'sdot'); dot.dataset.state = stale && view.state === 'ok' ? 'warn' : view.state;
    root.replaceChildren(dot, el('b', '', stale && view.state === 'ok' ? 'Dados desatualizados' : view.label), el('span', '', view.detail + (stale && lastOkIso ? ` Exibindo a leitura de ${lastOkIso}.` : '')));
  }

  // ---------------------------------------------------------------- B · modelos e experimentos
  function renderPublished(root, status, view) {
    const eyebrow = el('span', 'eyebrow', status && status.deployment_status === 'fixed' ? 'Modelo fixo · sem publicação atômica' : 'Modelo publicado');
    if (!status || status.status !== 'ready') {
      // Sem leitura do serviço, o motivo já está na linha de aviso: aqui só a ausência, sem repetir.
      if (view.state === 'bad' || view.state === 'off' || view.state === 'idle') { root.replaceChildren(eyebrow, el('h2', 'muted', 'Sem leitura do modelo')); return; }
      root.replaceChildren(eyebrow, el('h2', 'muted', 'Nenhum modelo publicado'),
        el('div', 'pending', 'Sem publicação explícita, a inferência fica pendente: nenhum resultado é estimado no lugar dela.'));
      return;
    }
    const ids = el('p', 'ml-ids');
    ids.append(el('span', '', `sha256 ${shortHash(status.model_sha256)}`), el('span', '', `exp ${status.experiment_id || '—'}`));
    ids.title = status.model_sha256 || '';
    const marks = el('div', 'ml-marks');
    marks.append(provTag(status.training_cohort, 'Treino'));
    if (status.physical_validation !== 'validated') { const t = el('span', 'tag pending', 'Validação física · pendente'); t.title = 'Nenhum benchmark na ESP32/sensores reais'; marks.append(t); }
    const trained = Array.isArray(status.trained_on) && status.trained_on.length ? status.trained_on.join(', ') : 'origem não declarada';
    root.replaceChildren(eyebrow, el('h2', '', modelName(status.model_name)), ids, marks,
      el('p', 'hint', `Treinado com: ${trained}.` + (status.experimental_status === 'AWAITING_REAL_DATA' ? ' Aguardando dados reais.' : '')));
  }

  function renderHeadline(root, entry, cohort, hasEvals) {
    if (!entry) {
      root.replaceChildren(el('span', 'eyebrow', 'F1-macro · teste reservado'), el('div', 'ml-f1 none', '—'), el('span', 'tag pending', hasEvals ? 'Pendente · nenhuma avaliação completa' : 'Sem leitura das avaliações'));
      return;
    }
    const sel = entry.selected_model, m = (entry.metrics || {})[sel] || {};
    const cv = (((entry.validation || {}).group_kfold || {}).models || {})[sel] || {};
    const big = el('div', 'ml-f1' + (isNum(m.test_f1_macro) ? '' : ' none'), f3(m.test_f1_macro)); big.dataset.prov = cohort;
    const tag = provTag(cohort);
    const test = ((entry.split || {}).test_groups || []).join(', ');
    const sub = el('p', 'ml-sub', `${modelName(sel)} · teste ${test || '—'} · validação ${f3(m.val_f1_macro)} · CV ${f3(cv.f1_macro_mean)}${isNum(cv.f1_macro_std) ? ' ± ' + f3(cv.f1_macro_std) : ''}`);
    root.replaceChildren(el('span', 'eyebrow', 'F1-macro · teste reservado'), big, tag, el('p', 'ml-caption', cohortCaption(cohort)), sub);
  }

  function renderCohorts(root, evals, active, onPick) {
    root.replaceChildren(...COHORTS.map(c => {
      const e = evals ? evals[c] : null, evaluated = !!(e && e.status === 'evaluated');
      const b = el('button', 'cohort'); b.type = 'button'; b.disabled = !evaluated; b.setAttribute('aria-pressed', String(c === active));
      const head = el('span', 'cohort-head'); head.append(provTag(c), el('span', 'cohort-name', COHORT_PT[c])); b.append(head);
      if (evaluated) {
        const m = (e.metrics || {})[e.selected_model] || {};
        const v = el('span', 'cohort-val'); v.append(el('b', isNum(m.test_f1_macro) ? '' : 'none', f3(m.test_f1_macro)), el('small', '', `F1 teste · ${modelName(e.selected_model)}`)); b.append(v);
        b.append(el('small', 'cohort-meta', `exp ${e.experiment_id} · ${dateOf(e.generated_at_iso)}`));
      } else if (e && e.status === 'invalid') {
        b.append(el('span', 'cohort-bad', 'Artefatos inconsistentes'), el('small', 'cohort-meta', e.message || ''));
      } else {
        b.append(el('span', 'tag pending', 'Pendente'), el('small', 'cohort-meta', !evals ? 'Sem leitura do serviço.' : (e && e.message) || 'Nenhum experimento completo para esta origem.'));
      }
      if (c === 'real' && (!evals || evals.physical_validation !== 'validated')) b.append(el('small', 'cohort-meta', 'Validação física na placa: pendente.'));
      b.addEventListener('click', () => evaluated && onPick(c));
      return b;
    }));
  }

  function renderCompare(root, entry, focus, publishedName, onFocus) {
    const metrics = entry.metrics || {};
    const names = [...MODEL_ORDER.filter(n => n in metrics), ...Object.keys(metrics).filter(n => !MODEL_ORDER.includes(n))];
    const cv = (((entry.validation || {}).group_kfold || {}).models) || {};
    const W = Math.max(420, Math.round(root.clientWidth || 640)), rowH = 50, top = 30, labelW = Math.min(190, Math.round(W * 0.28)), numW = 66;
    const x0 = labelW + 12, x1 = W - numW - 8, H = top + names.length * rowH + 2;
    const X = v => x0 + Math.max(0, Math.min(1, v)) * (x1 - x0);
    const s = svg('svg', {class: 'mlplot', width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'group', 'aria-label': 'F1-macro por modelo: folds da validação cruzada, média e desvio, validação e teste reservado'});
    for (const t of [0, .25, .5, .75, 1]) {
      s.append(svg('line', {class: 'axis', x1: X(t), x2: X(t), y1: top - 6, y2: H}));
      s.append(svg('text', {x: X(t), y: 12, 'text-anchor': 'middle'}, fmt(t, 2)));
    }
    s.append(svg('text', {x: W, y: 12, 'text-anchor': 'end'}, 'TESTE'));
    names.forEach((name, i) => {
      const m = metrics[name] || {}, c = cv[name] || {}, y = top + i * rowH + rowH / 2;
      const pub = name === publishedName, g = svg('g', {class: 'row' + (name === focus ? ' focus' : '') + (pub ? ' pub' : ''), tabindex: 0, role: 'button', 'aria-pressed': String(name === focus)});
      g.append(svg('title', {}, `${modelName(name)} — teste ${f3(m.test_f1_macro)} · validação ${f3(m.val_f1_macro)} · CV ${f3(c.f1_macro_mean)}${isNum(c.f1_macro_std) ? ' ± ' + f3(c.f1_macro_std) : ''}`));
      g.append(svg('rect', {class: 'hit', x: -8, y: y - rowH / 2 + 2, width: W + 8, height: rowH - 4, rx: 4}));
      g.append(svg('text', {class: 'name', x: 0, y: y - 1}, modelName(name)));
      const role = pub ? 'publicado' : name === entry.selected_model ? 'selecionado' : MODEL_ROLE[name] || 'candidato';
      g.append(svg('text', {class: 'role' + (pub ? ' pub' : ''), x: 0, y: y + 14}, role.toUpperCase()));
      g.append(svg('line', {class: 'base', x1: X(0), x2: X(1), y1: y, y2: y}));
      if (isNum(c.f1_macro_mean)) {
        const sd = isNum(c.f1_macro_std) ? c.f1_macro_std : 0;
        g.append(svg('line', {class: 'cv', x1: X(c.f1_macro_mean - sd), x2: X(c.f1_macro_mean + sd), y1: y, y2: y}));
        g.append(svg('line', {class: 'cvm', x1: X(c.f1_macro_mean), x2: X(c.f1_macro_mean), y1: y - 7, y2: y + 7}));
      }
      for (const f of (Array.isArray(c.folds) ? c.folds : [])) if (isNum(f.f1_macro)) g.append(svg('circle', {class: 'fold', cx: X(f.f1_macro), cy: y - 12, r: 1.9}));
      if (isNum(m.val_f1_macro)) g.append(svg('circle', {class: 'val', cx: X(m.val_f1_macro), cy: y, r: 4.5}));
      if (isNum(m.test_f1_macro)) g.append(svg('circle', {class: 'test', cx: X(m.test_f1_macro), cy: y, r: 5}));
      g.append(svg('text', {class: 'num' + (isNum(m.test_f1_macro) ? '' : ' none'), x: W, y: y + 6, 'text-anchor': 'end'}, f3(m.test_f1_macro)));
      g.addEventListener('click', () => onFocus(name));
      g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onFocus(name); } });
      s.append(g);
    });
    root.replaceChildren(s);
  }

  function matrixView(names, matrix) {
    const table = el('table', 'cm cm2'), head = el('tr'); head.append(el('th', 'corner', 'verdade ↓ · previsto →'));
    for (const n of names) { const th = el('th', '', CLASS_GLYPH[n] || n.slice(0, 2)); th.title = GESTURE_PT[n] || n; head.append(th); }
    table.append(head);
    matrix.forEach((row, i) => {
      const tr = el('tr'), total = row.reduce((a, b) => a + (isNum(b) ? b : 0), 0);
      tr.append(el('th', 'row', GESTURE_PT[names[i]] || names[i]));
      row.forEach((v, j) => {
        const share = total && isNum(v) ? v / total : 0, td = el('td', i === j ? 'hit' : v ? 'miss' : '', isNum(v) ? String(v) : '—');
        td.style.setProperty('--a', String(i === j ? 0.1 + 0.55 * share : v ? 0.12 + 0.6 * share : 0));
        td.title = `${GESTURE_PT[names[i]] || names[i]} → ${GESTURE_PT[names[j]] || names[j]}: ${v} de ${total}`;
        tr.append(td);
      });
      table.append(tr);
    });
    return table;
  }

  function renderFocus(root, entry, name, publishedName) {
    const m = entry && (entry.metrics || {})[name];
    if (!m) { root.replaceChildren(); return; }
    const cv = (((entry.validation || {}).group_kfold || {}).models || {})[name] || {};
    const head = el('header', 'panel-head'), title = el('div');
    title.append(el('span', 'eyebrow', name === publishedName ? 'Em foco · publicado' : 'Em foco'), el('h2', '', modelName(name)));
    head.append(title); root.replaceChildren(head);
    const names = m.per_class && typeof m.per_class === 'object' ? Object.keys(m.per_class) : CLASSES;
    if (Array.isArray(m.confusion_matrix) && m.confusion_matrix.length === names.length) root.append(matrixView(names, m.confusion_matrix));
    else root.append(el('div', 'pending', 'Matriz de confusão ausente neste experimento.'));
    const grid = el('dl', 'kv-grid ml-kv');
    const kv = (k, v, scope, pending) => { const d = el('div', 'kv'); d.append(el('dt', '', k), el('b', pending ? 'none' : '', v)); if (scope) d.append(el('small', '', scope)); grid.append(d); };
    kv('Acurácia', f3(m.accuracy), 'teste reservado');
    kv('CV média ± dp', isNum(cv.f1_macro_mean) ? `${f3(cv.f1_macro_mean)} ± ${f3(cv.f1_macro_std)}` : '—', isNum(cv.valid_folds) ? `${cv.valid_folds} folds · desenvolvimento` : 'desenvolvimento', !isNum(cv.f1_macro_mean));
    const far = m.far_neutral || {};
    if (far.status === 'evaluated' && isNum(far.value)) kv('Falsa ativação em repouso', `${fmt(100 * far.value, 1)}%`, isNum(far.support) ? `${far.support} janelas neutras` : '');
    else kv('Falsa ativação em repouso', 'não estimável', 'sem janelas neutras suficientes', true);
    const ev = m.event_level || {};
    kv('Eventos', isNum(ev.event_f1) ? `F1 ${f3(ev.event_f1)}` : '—', isNum(ev.true_episodes) ? `${ev.matched_episodes}/${ev.true_episodes} episódios · ${ev.false_activations} falsos` : '', !isNum(ev.event_f1));
    kv('Latência média', isNum(m.latency_mean_ms) ? `${fmt(m.latency_mean_ms, 3)} ms` : '—', m.latency_scope === 'notebook_python' ? 'no notebook (Python), não na placa' : (m.latency_scope || ''), !isNum(m.latency_mean_ms));
    const mem = m.memory || {};
    kv('Memória', isNum(mem.estimated_esp32_flash_bytes) ? `${fmt(mem.estimated_esp32_flash_bytes / 1024, 1)} KB` : '—', m.memory_scope === 'estimated_esp32' ? `estimativa ESP32 · ${isNum(mem.estimated_esp32_sram_bytes) ? mem.estimated_esp32_sram_bytes + ' B SRAM' : ''}` : (m.memory_scope || ''), !isNum(mem.estimated_esp32_flash_bytes));
    root.append(grid);
  }

  function renderTuning(root, tuning) {
    const trials = tuning && Array.isArray(tuning.trials) ? tuning.trials.filter(t => t && isNum(t.cv_f1_macro)) : [];
    const head = el('header', 'panel-head'), title = el('div');
    if (!trials.length) { title.append(el('span', 'eyebrow', 'Tuning'), el('h2', '', 'Hiperparâmetros')); head.append(title); root.replaceChildren(head, el('div', 'pending', 'Nenhuma busca de hiperparâmetros registrada neste experimento.')); return; }
    const param = Object.keys(trials[0]).find(k => !['status', 'cv', 'cv_f1_macro'].includes(k)) || 'param';
    const modelKey = Object.keys(((trials[0].cv || {}).models) || {})[0];
    title.append(el('span', 'eyebrow', `Tuning · ${modelName(modelKey)}`), el('h2', '', param === 'dt_max_depth' ? 'Profundidade máxima' : param)); head.append(title);
    const sd = t => { const v = ((((t.cv || {}).models) || {})[modelKey] || {}).f1_macro_std; return isNum(v) ? v : 0; };
    const lo = Math.max(0, Math.floor(Math.min(...trials.map(t => t.cv_f1_macro - sd(t))) * 10) / 10);
    const hi = Math.min(1, Math.ceil(Math.max(...trials.map(t => t.cv_f1_macro + sd(t))) * 10) / 10 || 1);
    const W = Math.max(240, Math.round(root.clientWidth || 300)), H = 168, l = 40, r = 16, t0 = 14, b = 34;
    const X = i => trials.length === 1 ? (l + W - r) / 2 : l + i * (W - l - r) / (trials.length - 1), Y = v => t0 + (1 - (v - lo) / ((hi - lo) || 1)) * (H - t0 - b);
    const s = svg('svg', {class: 'mlplot tune', width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'F1-macro médio da validação cruzada por valor testado'});
    for (const v of [lo, (lo + hi) / 2, hi]) { s.append(svg('line', {class: 'axis', x1: l, x2: W - r, y1: Y(v), y2: Y(v)})); s.append(svg('text', {x: l - 8, y: Y(v) + 3, 'text-anchor': 'end'}, fmt(v, 2))); }
    s.append(svg('polyline', {class: 'tline', points: trials.map((t, i) => `${X(i)},${Y(t.cv_f1_macro)}`).join(' ')}));
    const chosen = tuning['selected_' + param];
    trials.forEach((t, i) => {
      const sel = t[param] === chosen, d = sd(t);
      if (d) s.append(svg('line', {class: 'terr', x1: X(i), x2: X(i), y1: Y(t.cv_f1_macro - d), y2: Y(t.cv_f1_macro + d)}));
      s.append(svg('circle', {class: 'tpt' + (sel ? ' sel' : ''), cx: X(i), cy: Y(t.cv_f1_macro), r: sel ? 5 : 4}));
      s.append(svg('text', {class: sel ? 'sel' : '', x: X(i), y: H - 16, 'text-anchor': 'middle'}, String(t[param])));
      s.append(svg('text', {class: 'val' + (sel ? ' sel' : ''), x: X(i), y: H - 3, 'text-anchor': 'middle'}, sel ? 'ESCOLHIDA' : f3(t.cv_f1_macro)));
    });
    const status = tuning.status === 'selected_on_development_cv' ? 'Escolha pela CV de desenvolvimento; o teste reservado não escolhe hiperparâmetros.' : (tuning.status || '');
    root.replaceChildren(head, s, el('p', 'hint', [status, tuning.caveat].filter(Boolean).join(' ')));
  }

  function renderPipeline(root, entry, status, view, titleNode, cohort, storageEngine) {
    if (titleNode) titleNode.textContent = cohort === 'real' ? 'Do sensor físico à API' : entry ? 'Do sensor simulado à API' : 'Do sensor à API';
    const split = (entry && entry.split) || {}, eda = (entry && entry.eda) || {};
    const groups = [...(split.train_groups || []), ...(split.validation_groups || []), ...(split.test_groups || [])];
    const dist = eda.class_distribution && typeof eda.class_distribution === 'object' ? Object.values(eda.class_distribution).filter(isNum).reduce((a, b) => a + b, 0) : null;
    const orch = entry && entry.orchestration, tr = entry && entry.tracking;
    const uriLocal = tr && /^https?:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(tr.tracking_uri || '');
    const sameExp = status && entry && status.experiment_id === entry.experiment_id;
    const dep = status ? status.deployment_status : null;
    const nodes = [
      ['Aquisição', entry ? 'ok' : 'pending', entry ? `${groups.length} participantes` : 'Sem corpus avaliado', entry ? `MQTT → ${storageEngine === 'postgresql' ? 'PostgreSQL' : 'JSONL'} · ${dist ? dist + (eda.scope === 'development_only' ? ' janelas de desenvolvimento' : ' janelas') : ''} · sha ${shortHash(entry.dataset_sha256)}` : ''],
      ['Airflow', orch && orch.run_id ? 'ok' : 'pending', orch && orch.dag_id ? orch.dag_id : 'Sem execução registrada', orch && orch.run_id ? orch.run_id : ''],
      ['MLflow', tr && tr.status === 'logged' ? 'ok' : 'pending', tr && tr.run_id ? `run ${tr.run_id.slice(0, 8)}…` : 'Sem run registrado', tr && tr.run_id ? `experimento ${tr.experiment_id} · ${tr.tracking_uri}${uriLocal ? '' : ' (rede interna do Compose)'}` : ''],
      ['Publicação', dep === 'published' ? (sameExp ? 'ok' : 'warn') : dep === 'fixed' ? 'warn' : dep === 'invalid' ? 'bad' : 'pending',
        dep === 'published' ? 'deployment.json' : dep === 'fixed' ? 'Bundle fixo' : dep === 'invalid' ? 'Publicação inválida' : status ? 'Não publicado' : 'Sem leitura',
        dep === 'published' ? (sameExp ? 'publica este experimento' : `publica outro experimento: ${status.experiment_id}`) : dep === 'fixed' ? 'sem publicação atômica' : ''],
      ['API', view.state === 'ok' ? 'ok' : view.state === 'pending' ? 'pending' : 'bad', view.state === 'ok' ? 'Inferência ativa' : view.label, view.state === 'ok' ? `${modelName(status.model_name)} · ${shortHash(status.model_sha256)}` : ''],
    ];
    const list = el('ol', 'ml-path');
    for (const [step, state, value, detail] of nodes) { const li = el('li'); li.dataset.state = state; li.append(el('span', 'step', step), el('b', '', value), el('small', '', detail)); list.append(li); }
    root.replaceChildren(list);
  }

  // ---------------------------------------------------------------- C · inferências
  function probBar(probabilities, label) {
    const bar = el('span', 'prob');
    if (!probabilities || typeof probabilities !== 'object') { bar.classList.add('none'); return bar; }
    const keys = CLASSES.filter(k => isNum(probabilities[k])).concat(Object.keys(probabilities).filter(k => !CLASSES.includes(k) && isNum(probabilities[k])));
    for (const k of keys) { const s = el('span', k === label ? 'top' : ''); s.style.flexGrow = String(probabilities[k]); s.title = `${GESTURE_PT[k] || k}: ${fmt(100 * probabilities[k], 1)}%`; bar.append(s); }
    bar.title = keys.map(k => `${GESTURE_PT[k] || k} ${fmt(100 * probabilities[k], 1)}%`).join(' · ');
    return bar;
  }
  function labelLine(label, cls) {
    const line = el('div', cls); line.append(el('span', 'inf-glyph', label ? CLASS_GLYPH[label] || '·' : ''), el('span', 'inf-name', GESTURE_PT[label] || label || '—')); return line;
  }

  function renderInfLatest(root, preds, status, view) {
    const items = sortedPredictions(preds), eyebrow = el('span', 'eyebrow', 'Última sessão persistida');
    if (!items.length) {
      const why = !preds ? (view.state === 'ok' || view.state === 'idle' ? 'Aguardando a leitura das previsões.' : 'Sem leitura do serviço: nenhuma previsão é exibida.')
        : preds.status === 'invalid' ? 'Arquivo de previsões ilegível: nenhuma previsão é exibida no lugar dele.'
        : status && status.status !== 'ready' ? 'Sem modelo publicado, nenhuma sessão é classificada.'
        : 'Nenhuma sessão persistida foi processada pelo modelo publicado ainda.';
      root.replaceChildren(eyebrow, labelLine(null, 'inf-label none'), el('div', 'pending', why));
      return;
    }
    const persisted = items.find(i => i.scope !== 'live_iot_unlabelled'), p = persisted || items[0];
    if (!persisted) eyebrow.textContent = 'Dispositivo ao vivo · última janela';
    const conf = el('div', 'inf-conf');
    conf.append(el('b', isNum(p.confidence) ? '' : 'none', isNum(p.confidence) ? confPct(p.confidence) : '—'), el('small', '', 'confiança · não calibrada'));
    const row = el('div', 'inf-row'); row.append(labelLine(p.label, 'inf-label'), conf);
    const marks = el('div', 'ml-marks');
    marks.append(provTag(p.input_origin, 'Entrada'), provTag(p.training_cohort, 'Treino'));
    const kind = el('span', 'tag persisted', persisted ? 'Sessão persistida' : 'Leituras ao vivo'); kind.title = persisted ? 'Última janela causal de uma sessão gravada · fora do portão de gestos' : 'Última janela das leituras do dispositivo, sem rótulo'; marks.append(kind);
    const meta = el('p', 'ml-ids');
    meta.append(el('span', '', p.session_id || '—'), el('span', '', `${dateOf(p.generated_at_iso)}`), el('span', '', `${isNum(p.samples) ? p.samples : '—'} amostras · ${isNum(p.windows) ? p.windows : '—'} janela${p.windows === 1 ? '' : 's'}`), el('span', '', `${modelName(p.model_name)} · ${shortHash(p.model_sha256)}`));
    root.replaceChildren(eyebrow, row, probBar(p.probabilities, p.label), marks, meta);
  }

  function renderInfLive(root, events, origin, fresh) {
    const last = (events || []).filter(e => e.gesture && !['IR_ON', 'IR_OFF'].includes(e.gesture)).slice(-1)[0];
    const mark = origin === 'ESP32_HW' ? provTag('real', 'Sinal') : origin === 'DEMO' ? provTag('demo', 'Sinal') : el('span', 'tag pending', 'Sem sinal');
    const live = el('span', 'live-mark' + (fresh ? ' on' : ''), fresh ? 'ao vivo' : 'parado');
    const head = el('div', 'ml-marks'); head.append(live, mark);
    if (!last) { root.replaceChildren(labelLine(null, 'inf-label small none'), head); return; }
    const line = labelLine(last.gesture, 'inf-label small'); line.dataset.src = last.source;
    const out = last.status === 'rejected' ? `rejeitado · ${reasonText(last.reason)}` : last.status === 'observed' ? 'observado' : last.status === 'dispatched' ? 'enviado ao módulo' : last.status === 'deferred' ? 'aguardando a mão sair' : 'executado';
    root.replaceChildren(line, head, el('p', 'ml-ids', `${srcName(last.source)} · t ${(last.t / 1000).toFixed(1)} s · ${out}`));
  }

  function renderQuery(root, q) {
    if (!q) { root.replaceChildren(); return; }
    if (q.busy) { root.replaceChildren(el('p', 'hint', 'Consultando o serviço…')); return; }
    if (q.error) { const p = el('p', 'q-err'); p.append(el('span', 'sdot'), el('span', '', q.error)); p.firstChild.dataset.state = 'bad'; root.replaceChildren(p); return; }
    const r = q.result, box = el('div', 'q-result');
    const head = el('div', 'inf-row'); head.append(labelLine(r.label, 'inf-label small'), el('b', 'q-conf', isNum(r.confidence) ? confPct(r.confidence) : '—'));
    const marks = el('div', 'ml-marks'); marks.append(provTag(r.input_origin, 'Entrada'), provTag(r.training_cohort, 'Treino'), el('span', 'tag', 'janela única'));
    box.append(head, probBar(r.probabilities, r.label), marks, el('p', 'ml-ids', `${q.samples} amostras enviadas · ${q.at} · ${modelName(r.model_name)}`));
    root.replaceChildren(box);
  }

  function ledgerPredictions(preds) {
    const items = sortedPredictions(preds);
    const real = items.filter(p => p.input_origin === 'real');
    const other = items.filter(p => p.input_origin !== 'real');
    return real.concat(other.slice(0, Math.max(0, 40 - real.length)));
  }

  function renderLedger(body, preds, selectedId, onPick) {
    const rows = [];
    for (const p of ledgerPredictions(preds)) {
      const tr = el('tr');
      // Sessão rotulada: a linha abre a linha do tempo com todas as janelas.
      if (onPick && p.scope === 'last_window_of_session' && p.timeline) {
        tr.className = 'pick' + (p.session_id === selectedId ? ' sel' : ''); tr.tabIndex = 0; tr.setAttribute('role', 'button'); tr.setAttribute('aria-pressed', String(p.session_id === selectedId));
        tr.addEventListener('click', () => onPick(p.session_id));
        tr.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(p.session_id); } });
      }
      tr.append(el('td', 'mono', timeOf(p.generated_at_iso)));
      const sid = el('td', 'mono sid', p.session_id || '—'); sid.title = `corpus ${p.dataset_sha256 || '—'}`; tr.append(sid);
      const o = el('td'); o.append(provTag(p.input_origin)); tr.append(o);
      const lab = el('td', 'pred'); lab.append(el('span', 'g', CLASS_GLYPH[p.label] || '?'), el('span', '', GESTURE_PT[p.label] || p.label || '—')); tr.append(lab);
      const pb = el('td'); pb.append(probBar(p.probabilities, p.label)); tr.append(pb);
      tr.append(el('td', 'mono num', isNum(p.confidence) ? confPct(p.confidence) : '—'));
      tr.append(el('td', 'mono num', `${isNum(p.samples) ? p.samples : '—'} / ${isNum(p.windows) ? p.windows : '—'}`));
      const labelled = p.scope === 'last_window_of_session' && isNum(p.window_accuracy);
      const acc = el('td', 'mono num' + (labelled ? '' : ' none'), labelled ? pct1(p.window_accuracy) : '—');
      if (labelled) acc.title = `${p.evaluated_windows} janelas com rótulo dominante · F1-macro ${f3(p.window_f1_macro)}`;
      tr.append(acc);
      const seen = el('td');
      if (p.scope === 'live_iot_unlabelled') { const t = el('span', 'tag', 'ao vivo'); t.title = 'Leituras do dispositivo, sem rótulo: não há acerto a medir'; seen.append(t); }
      else if (p.stress_test) { const t = el('span', 'tag pending', 'estresse'); t.title = 'Gravada com um objeto parado na zona do sensor: fora do protocolo, avaliada à parte'; seen.append(t); }
      else if (typeof p.seen_in_training === 'boolean') {
        const t = el('span', 'tag ' + (p.seen_in_training ? 'pending' : 'persisted'), p.seen_in_training ? 'vista' : 'nova');
        t.title = p.seen_in_training ? 'Sessão usada no treino ou na validação do modelo publicado: acerto otimista' : 'Sessão que o modelo publicado não usou: medida honesta';
        seen.append(t);
      }
      tr.append(seen);
      const mdl = el('td', 'mono'); mdl.textContent = `${modelName(p.model_name)} · ${shortHash(p.model_sha256).slice(0, 8)}`; mdl.append(' ', provTag(p.training_cohort)); tr.append(mdl);
      const st = el('td'); const s = el('span', 'state ' + (p.status === 'ready' ? 'ok' : 'pending'), p.status === 'ready' ? 'processada' : (p.status || 'pendente')); st.append(s); tr.append(st);
      rows.push(tr);
    }
    for (const e of (preds && Array.isArray(preds.errors) ? preds.errors : [])) {
      const tr = el('tr', 'err');
      tr.append(el('td', 'mono', '—'), el('td', 'mono sid', e.file || '—'));
      const o = el('td'); o.append(provTag(e.cohort)); tr.append(o);
      const msg = el('td'); msg.colSpan = 7; msg.textContent = `Sessão não classificada · ${e.error || 'erro'}`; tr.append(msg);
      const st = el('td'); st.append(el('span', 'state bad', 'falhou')); tr.append(st);
      rows.push(tr);
    }
    if (!rows.length) { const tr = el('tr'), td = el('td', 'empty'); td.colSpan = 11; td.textContent = 'Nenhuma inferência de sessão persistida disponível.'; tr.append(td); rows.push(tr); }
    body.replaceChildren(...rows);
  }

  // ================================================================ 05.4 · operação (/api/ml/monitor + /api/ml/telemetry)
  /* Monitoramento em tempo de execução: o que a stack está fazendo agora. Tudo aqui vem da API;
     ausência vira PENDENTE. As leituras do dispositivo simulado são marcadas como sintéticas. */
  const SERVICE_PT = {
    api: ['API de inferência', 'classifica e monitora'], mqtt: ['Broker MQTT', 'recebe as leituras'],
    postgres: ['PostgreSQL', 'guarda leituras e sessões'], mlflow: ['MLflow', 'experimentos e modelos'],
    airflow: ['Airflow', 'agenda o pipeline'], dashboard: ['Dashboard', 'esta interface'],
  };
  const CLASS_SHORT = {NEUTRAL: 'REPOUSO', APPROACH: 'APROXIMAR', RETREAT: 'AFASTAR', HOLD: 'SEGURAR'};
  const int = v => isNum(v) ? Math.round(v).toLocaleString('pt-BR') : '—';
  const pct1 = v => isNum(v) ? fmt(100 * v, 1) + '%' : '—';
  const sessionsText = n => `${int(n)} sess${n === 1 ? 'ão' : 'ões'}`;
  /** "há 12 min", medido no relógio do servidor (generated_at_iso), não no do navegador. */
  function sinceText(sinceIso, nowIso) {
    if (!sinceIso || !nowIso) return '';
    const a = new Date(sinceIso).getTime(), b = new Date(nowIso).getTime();
    if (!isNum(a) || !isNum(b) || b < a) return '';
    const s = (b - a) / 1000;
    return s < 60 ? `há ${Math.round(s)} s` : s < 3600 ? `há ${Math.round(s / 60)} min` : `há ${fmt(s / 3600, 1)} h`;
  }
  /** Serviços da stack na ordem do fluxo de dados. Pura. */
  function opsServices(monitor) {
    const list = monitor && Array.isArray(monitor.services) ? monitor.services : [];
    const order = ['mqtt', 'postgres', 'airflow', 'mlflow', 'api', 'dashboard'];
    const rank = n => { const i = order.indexOf(n); return i < 0 ? order.length : i; };
    return list.filter(s => s && typeof s.name === 'string').slice().sort((a, b) => rank(a.name) - rank(b.name)).map(s => {
      const [label, role] = SERVICE_PT[s.name] || [s.name, ''];
      const state = s.status === 'up' ? 'ok' : s.status === 'down' ? 'bad' : 'pending';
      const since = sinceText(s.since_iso, monitor.generated_at_iso);
      const detail = state === 'ok' ? `no ar${since ? ' ' + since : ''}` : state === 'bad' ? `fora do ar${since ? ' ' + since : ''}` : 'aguardando a primeira sonda';
      return {name: s.name, label, role, state, detail, latency: isNum(s.latency_ms) && s.name !== 'api' ? `${fmt(s.latency_ms, 1)} ms` : '', reason: state === 'bad' ? String(s.detail || '') : ''};
    });
  }
  /** Resumo do nível no seletor. Pura. */
  function opsSummary(monitor) {
    const services = opsServices(monitor);
    if (!services.length) return {text: '', on: false};
    const down = services.filter(s => s.state === 'bad').length, pending = services.filter(s => s.state === 'pending').length;
    if (down) return {text: `${down} de ${services.length} serviços fora do ar`, on: false};
    if (pending) return {text: 'conferindo os serviços', on: false};
    return {text: `${services.length} serviços no ar`, on: true};
  }
  /** Idade da última leitura do dispositivo, em segundos, no relógio do servidor. Pura. */
  function telemetryAge(monitor) {
    const t = monitor && monitor.ingestion && monitor.ingestion.telemetry;
    if (!t || !t.last_received_at_iso) return null;
    const age = (new Date(monitor.generated_at_iso).getTime() - new Date(t.last_received_at_iso).getTime()) / 1000;
    return isNum(age) ? Math.max(0, age) : null;
  }
  /** Indicadores da aplicação. Cada um diz de onde vem; null vira PENDENTE. Pura. */
  function opsIndicators(monitor) {
    const ing = (monitor && monitor.ingestion) || {}, inf = (monitor && monitor.inference) || {}, tel = ing.telemetry || {}, storage = ing.storage || {};
    const files = ing.labelled_sessions && typeof ing.labelled_sessions === 'object' ? Object.values(ing.labelled_sessions).filter(isNum).reduce((a, b) => a + b, 0) : null;
    const inDb = storage.labelled_sessions && typeof storage.labelled_sessions === 'object' ? Object.values(storage.labelled_sessions).map(c => c && c.sessions).filter(isNum).reduce((a, b) => a + b, 0) : null;
    const engine = storage.engine === 'postgresql' ? 'PostgreSQL' : storage.engine === 'sqlite' ? 'SQLite' : 'armazenamento';
    const telDown = tel.status === 'unavailable' || tel.status === 'invalid';
    const out = [];
    const add = (k, v, scope, pending, key) => out.push({k, v, scope: scope || '', pending: !!pending, key: key || ''});
    add('Leituras por segundo', telDown ? '—' : isNum(tel.samples_per_second) ? fmt(tel.samples_per_second, 1) : '—', telDown ? `${engine} fora do ar` : 'dispositivo → MQTT → banco · últimos 10 s', !isNum(tel.samples_per_second), 'rate');
    add('Leituras guardadas', int(tel.samples), isNum(tel.devices) ? `${engine} · ${tel.devices} dispositivo${tel.devices === 1 ? '' : 's'}` : engine, !isNum(tel.samples));
    add('Leituras perdidas', int(tel.dropped_total), 'contador do próprio dispositivo', !isNum(tel.dropped_total));
    add('Sessões rotuladas', int(inDb !== null ? inDb : files), inDb !== null ? `recebidas por MQTT · ${engine}` : 'recebidas por MQTT · arquivos JSONL', inDb === null && files === null);
    add('Acerto em sessões novas', pct1(inf.unseen_window_accuracy), isNum(inf.unseen_windows) && inf.unseen_windows ? `${int(inf.unseen_windows)} janelas · ${sessionsText(inf.unseen_sessions)} fora do treino` : 'nenhuma sessão fora do treino ainda', !isNum(inf.unseen_window_accuracy), 'unseen');
    add('Acerto em todas as sessões', pct1(inf.window_accuracy), isNum(inf.evaluated_windows) ? `${int(inf.evaluated_windows)} janelas · inclui sessões do treino (otimista)` : '', !isNum(inf.window_accuracy));
    add('Sessões classificadas', int(inf.sessions_predicted), isNum(inf.live_devices) ? `mais ${inf.live_devices} dispositivo${inf.live_devices === 1 ? '' : 's'} ao vivo` : '', !isNum(inf.sessions_predicted));
    add('Falhas de processamento', int(inf.errors), 'sessões ou leituras que a API não conseguiu classificar', !isNum(inf.errors), isNum(inf.errors) && inf.errors > 0 ? 'bad' : '');
    return out;
  }
  /** Caminho dos dados, do dispositivo ao modelo em produção. Pura. */
  function opsPipeline(monitor) {
    const m = monitor || {}, ing = m.ingestion || {}, tel = ing.telemetry || {}, storage = ing.storage || {}, model = m.model || {}, pipe = m.pipeline || {};
    const svc = Object.fromEntries(opsServices(m).map(s => [s.name, s.state]));
    const age = telemetryAge(m), flowing = isNum(tel.samples_per_second) && tel.samples_per_second > 0;
    const engine = storage.engine === 'postgresql' ? 'PostgreSQL' : storage.engine === 'sqlite' ? 'SQLite' : null;
    const dbDown = storage.status === 'unavailable' || tel.status === 'unavailable' || svc.postgres === 'bad';
    const trained = pipe.last_trained || null;
    return [
      ['Dispositivo', !monitor ? 'pending' : flowing ? 'ok' : isNum(tel.samples) && tel.samples ? 'warn' : 'pending',
        flowing ? `${fmt(tel.samples_per_second, 1)} leituras/s` : isNum(tel.samples) && tel.samples ? 'Parado' : 'Sem leituras', age === null ? '' : `última leitura há ${age < 60 ? Math.round(age) + ' s' : Math.round(age / 60) + ' min'} · MQTT QoS 1`],
      ['Banco', !monitor ? 'pending' : dbDown ? 'bad' : engine ? 'ok' : 'pending', dbDown ? `${engine || 'Banco'} fora do ar` : engine || 'Não configurado',
        dbDown ? 'o broker guarda as leituras até o banco voltar' : isNum(tel.samples) ? `${int(tel.samples)} leituras guardadas` : ''],
      ['Airflow', !monitor ? 'pending' : svc.airflow === 'bad' ? 'bad' : trained ? 'ok' : 'pending', trained ? 'Último treino' : svc.airflow === 'ok' ? 'Aguardando o primeiro treino' : 'Sem leitura',
        trained ? `exp ${trained.experiment_id || '—'} · dados ${shortHash(trained.dataset_sha256)}` : ''],
      ['Publicação', pipe.published_at_iso ? 'ok' : 'pending', pipe.published_at_iso ? dateOf(pipe.published_at_iso) : 'Nenhuma publicação', pipe.published_at_iso ? 'modelo entregue à API' : ''],
      ['API', model.status === 'ready' ? 'ok' : monitor ? 'pending' : 'pending', model.status === 'ready' ? modelName(model.model_name) : 'Nenhum modelo publicado', model.status === 'ready' ? `sha256 ${shortHash(model.model_sha256)}` : ''],
    ];
  }

  function renderOpsServices(root, monitor) {
    const services = opsServices(monitor);
    if (!services.length) { root.replaceChildren(el('li', 'pending', 'Sem leitura do monitor da stack.')); return; }
    root.replaceChildren(...services.map(s => {
      const li = el('li'); li.dataset.state = s.state;
      const dot = el('span', 'sdot'); dot.dataset.state = s.state;
      const name = el('span', 'svc-name'); name.append(el('b', '', s.label), el('small', '', s.role));
      const state = el('span', 'svc-state'); state.append(el('span', '', s.detail), el('small', '', s.state === 'bad' ? s.reason : s.latency));
      li.append(dot, name, state);
      li.title = `${s.label}: ${s.detail}${s.reason ? ' · ' + s.reason : ''}`;
      return li;
    }));
  }
  function renderOpsIndicators(root, monitor) {
    const rows = monitor ? opsIndicators(monitor) : [];
    if (!rows.length) { root.replaceChildren(el('div', 'pending', 'Sem leitura do monitor da stack.')); return; }
    root.replaceChildren(...rows.map(r => {
      const d = el('div', 'kv' + (r.key ? ' ' + r.key : '')); d.append(el('dt', '', r.k), el('b', r.pending ? 'none' : '', r.v));
      if (r.scope) d.append(el('small', '', r.scope));
      return d;
    }));
  }
  function renderOpsPipeline(root, monitor) {
    const list = el('ol', 'ml-path');
    for (const [step, state, value, detail] of opsPipeline(monitor)) { const li = el('li'); li.dataset.state = state; li.append(el('span', 'step', step), el('b', '', value), el('small', '', detail)); list.append(li); }
    root.replaceChildren(list);
  }
  function renderOpsDevice(root, telemetry, monitor) {
    const age = telemetryAge(monitor), live = age !== null && age < 3;
    const mark = el('span', 'live-mark' + (live ? ' on' : ''), live ? 'ao vivo' : age === null ? 'sem leituras' : 'parado');
    if (!telemetry || telemetry.status !== 'ready') {
      const why = !telemetry ? 'Aguardando a leitura da telemetria.' : telemetry.status === 'unavailable' ? 'Banco de dados fora do ar: as leituras ficam no broker até ele voltar.'
        : telemetry.status === 'invalid' ? 'Armazenamento de telemetria ilegível.' : 'Nenhum dispositivo publicou leituras ainda.';
      root.replaceChildren(mark, el('span', 'hint', why)); return;
    }
    const p = telemetry.prediction, last = telemetry.samples[telemetry.samples.length - 1] || {};
    const ids = el('span', 'ml-ids');
    ids.append(el('span', '', telemetry.device_id || '—'), el('span', '', shortHash(telemetry.session_id)),
      el('span', '', `leitura nº ${int(last.sample_idx)}`), el('span', '', isNum(last.distance_cm) ? `${fmt(last.distance_cm, 1)} cm` : 'sem eco'));
    const now = el('span', 'ops-now');
    if (p && p.label) now.append(el('span', 'inf-glyph', CLASS_GLYPH[p.label] || '·'), el('b', '', GESTURE_PT[p.label] || p.label), el('small', '', `${confPct(p.confidence)} · ${modelName(p.model_name)}`));
    else now.append(el('small', '', 'classificação pendente · aguardando modelo publicado ou janela completa'));
    root.replaceChildren(mark, provTag(telemetry.input_origin, 'Sinal'), now, ids);
  }

  /** Leituras do dispositivo da stack + classe prevista em cada janela recente (trilhas no topo). */
  function drawTelemetry(canvas, telemetry) {
    const dpr = Math.min(2, window.devicePixelRatio || 1), rect = canvas.getBoundingClientRect();
    const w = Math.round(rect.width * dpr), h = Math.round(rect.height * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    const span = 15000, maxCm = 90, laneH = 18 * dpr, top = laneH * 4 + 18 * dpr, irH = 3 * dpr, bottom = h - irH - 14 * dpr, left = 84 * dpr, right = w - 4 * dpr;
    const mono = `500 ${9.5 * dpr}px "Cascadia Mono", Consolas, monospace`;
    const samples = telemetry && telemetry.status === 'ready' && Array.isArray(telemetry.samples) ? telemetry.samples : [];
    const p = telemetry && telemetry.prediction, names = p && Array.isArray(p.class_names) ? p.class_names : CLASSES;
    ctx.font = mono; ctx.textAlign = 'left';
    names.forEach((name, i) => {
      const y = laneH * i + laneH / 2;
      ctx.fillStyle = '#a99cf0'; ctx.globalAlpha = .75; ctx.fillText(CLASS_SHORT[name] || name, 0, y + 3 * dpr); ctx.globalAlpha = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.05)'; ctx.lineWidth = dpr; ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
    });
    if (!samples.length) {
      ctx.strokeStyle = '#3d3c39'; ctx.setLineDash([3 * dpr, 5 * dpr]); ctx.beginPath(); ctx.moveTo(left, (top + bottom) / 2); ctx.lineTo(right, (top + bottom) / 2); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = '#64625d'; ctx.textAlign = 'center';
      ctx.fillText(telemetry && telemetry.status === 'unavailable' ? 'BANCO FORA DO AR · LEITURAS AGUARDANDO NO BROKER' : 'SEM LEITURAS DO DISPOSITIVO DA STACK', (left + right) / 2, (top + bottom) / 2 - 12 * dpr);
      return;
    }
    const lastTs = samples[samples.length - 1].ts_ms, first = lastTs - span;
    const X = ts => left + (ts - first) / span * (right - left);
    const Y = cm => top + (1 - Math.min(maxCm, Math.max(0, cm)) / maxCm) * (bottom - top);
    ctx.strokeStyle = 'rgba(255,255,255,0.05)'; ctx.fillStyle = '#64625d'; ctx.lineWidth = dpr; ctx.textAlign = 'right';
    for (const cm of [20, 45, 70]) { const y = Y(cm); ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke(); ctx.fillText(cm + ' cm', left - 10 * dpr, y + 3 * dpr); }
    const visible = samples.filter(s => s.ts_ms >= first), step = Math.max(dpr, (right - left) * 70 / span);
    // IR: barra de luz na base; leituras sem eco: marcas vermelhas
    ctx.fillStyle = 'rgba(255,255,255,0.05)'; ctx.fillRect(left, h - irH - 2 * dpr, right - left, irH);
    ctx.fillStyle = '#e2a15c';
    for (const s of visible) if (s.ir_detected) ctx.fillRect(X(s.ts_ms) - step / 2, h - irH - 2 * dpr, step + .5, irH);
    ctx.textAlign = 'left'; ctx.fillStyle = '#64625d'; ctx.fillText('IR', 0, h - 1 * dpr);
    // eixo do tempo: os últimos 15 s no relógio do dispositivo
    ctx.fillText('−15 s', left, bottom + 11 * dpr); ctx.textAlign = 'right'; ctx.fillText('agora', right, bottom + 11 * dpr); ctx.textAlign = 'left';
    ctx.fillStyle = 'rgba(224,115,95,0.7)';
    for (const s of visible) if (!s.valid_ultrasonic || !isNum(s.distance_cm)) ctx.fillRect(X(s.ts_ms) - .5 * dpr, bottom - 5 * dpr, dpr, 5 * dpr);
    // distância (linha interrompida onde não houve eco)
    ctx.strokeStyle = '#7cc9c0'; ctx.lineWidth = 1.5 * dpr; ctx.lineJoin = 'round'; ctx.beginPath(); let pen = false;
    for (const s of visible) { if (!s.valid_ultrasonic || !isNum(s.distance_cm)) { pen = false; continue; } const x = X(s.ts_ms), y = Y(s.distance_cm); pen ? ctx.lineTo(x, y) : ctx.moveTo(x, y); pen = true; }
    ctx.stroke();
    // classe prevista em cada janela: um traço na trilha da classe, no instante em que a janela termina
    const tl = p && p.timeline;
    if (tl && Array.isArray(tl.t_ms)) {
      ctx.fillStyle = '#a99cf0';
      const tickW = Math.max(2 * dpr, step * 1.6);
      tl.t_ms.forEach((t, i) => {
        if (t < first || t > lastTs) return;
        const lane = tl.predicted[i]; if (!Number.isInteger(lane) || lane < 0 || lane >= names.length) return;
        const conf = isNum(tl.confidence[i]) ? tl.confidence[i] : 1;
        ctx.globalAlpha = .3 + .7 * Math.max(0, Math.min(1, (conf - .5) * 2));
        ctx.fillRect(X(t) - tickW / 2, laneH * lane + laneH / 2 - 4 * dpr, tickW, 8 * dpr);
      });
      ctx.globalAlpha = 1;
    }
  }

  // ---------------------------------------------------------------- 05.3 · sessão em detalhe (todas as janelas)
  /** Sessões rotuladas com linha do tempo, mais recentes primeiro. Pura. */
  function labelledSessions(preds) { return sortedPredictions(preds).filter(p => p.scope === 'last_window_of_session' && p.timeline && Array.isArray(p.timeline.predicted)); }
  function pickInferenceSession(preds, selectedId) {
    const sessions = labelledSessions(preds);
    return sessions.find(p => p.session_id === selectedId)
      || sessions.find(p => p.input_origin === 'real' && p.seen_in_training === false && !p.stress_test)
      || sessions.find(p => !p.seen_in_training) || sessions[0] || null;
  }

  /** Acerto por janela separado entre sessões novas e sessões que o modelo viu no treino. Pura. */
  function inferenceSummary(preds) {
    const groups = {unseen: {sessions: 0, windows: 0, hits: 0}, seen: {sessions: 0, windows: 0, hits: 0},
      real: {sessions: 0, windows: 0, hits: 0}, stress: {sessions: 0, windows: 0, hits: 0}};
    for (const p of labelledSessions(preds)) {
      if (!isNum(p.window_accuracy) || !isNum(p.evaluated_windows) || !p.evaluated_windows) continue;
      // Experimento real (fora da stack): conta à parte, só a pessoa de teste e o estresse; as pessoas
      // de desenvolvimento seriam otimistas. Os grupos unseen/seen medem só o modelo publicado.
      const g = p.source === 'ml_reference' ? (p.stress_test ? groups.stress : (p.seen_in_training ? null : groups.real))
        : groups[p.seen_in_training ? 'seen' : 'unseen'];
      if (!g) continue;
      g.sessions += 1; g.windows += p.evaluated_windows; g.hits += p.window_accuracy * p.evaluated_windows;
    }
    for (const g of Object.values(groups)) g.accuracy = g.windows ? g.hits / g.windows : null;
    return groups;
  }
  /** Janelas de uma sessão: prevista × esperada. `expected` −1 marca janela de transição, fora da conta. Pura. */
  function timelineView(p) {
    const tl = p && p.timeline, names = p && Array.isArray(p.class_names) ? p.class_names : CLASSES;
    if (!tl || !Array.isArray(tl.predicted) || !tl.predicted.length) return null;
    const expected = Array.isArray(tl.expected) ? tl.expected : [], counted = Array.isArray(tl.evaluated) ? tl.evaluated : null;
    const t0 = tl.t_ms[0], t1 = tl.t_ms[tl.t_ms.length - 1];
    const windows = tl.predicted.map((pred, i) => {
      const exp = Number.isInteger(expected[i]) ? expected[i] : -1;
      // Janela de transição entre gestos: tem rótulo dominante, mas fica fora do acerto (como no treino).
      const evaluated = exp >= 0 && (counted ? !!counted[i] : true);
      return {t: tl.t_ms[i], predicted: pred, expected: exp, evaluated, confidence: tl.confidence ? tl.confidence[i] : null, miss: evaluated && exp !== pred};
    });
    // Trechos contíguos do rótulo esperado, para desenhar a faixa de referência.
    const segments = [];
    for (const wnd of windows) { const last = segments[segments.length - 1]; if (last && last.cls === wnd.expected) last.end = wnd.t; else segments.push({cls: wnd.expected, start: wnd.t, end: wnd.t}); }
    return {names, windows, segments: segments.filter(s => s.cls >= 0), t0, t1, misses: windows.filter(wnd => wnd.miss).length, labelled: windows.filter(wnd => wnd.evaluated).length};
  }
  function renderInferenceSummary(root, preds) {
    const g = inferenceSummary(preds);
    const cell = (title, group, note, strong) => {
      const d = el('div', 'kv' + (strong ? ' unseen' : '')); d.append(el('dt', '', title), el('b', group.accuracy === null ? 'none' : '', pct1(group.accuracy)));
      d.append(el('small', '', group.windows ? `${int(group.windows)} janelas · ${sessionsText(group.sessions)} · ${note}` : note)); return d;
    };
    const cells = [cell('Acerto em sessões novas', g.unseen, g.unseen.windows ? 'o modelo publicado nunca viu estes dados' : 'nenhuma sessão fora do treino ainda', true),
      cell('Acerto em sessões do treino', g.seen, g.seen.windows ? 'otimista: o modelo aprendeu com elas' : 'nenhuma sessão do treino processada')];
    if (g.real.windows || g.stress.windows) {
      cells.push(cell('Dados reais · pessoa nova', g.real, 'modelo treinado com pessoas reais, em quem não estava no treino', true),
        cell('Teste de estresse', g.stress, 'objeto parado na zona do sensor: fora do protocolo'));
    }
    root.replaceChildren(...cells);
  }
  function renderSessionTimeline(root, p) {
    const head = el('header', 'panel-head'), title = el('div');
    title.append(el('span', 'eyebrow', 'Sessão em detalhe · todas as janelas'), el('h2', '', p ? (p.session_id || '—') : 'Previsto × esperado'));
    head.append(title);
    const view = timelineView(p);
    if (!view) { root.replaceChildren(head, el('div', 'pending', 'Nenhuma sessão rotulada foi classificada janela a janela ainda. Clique em uma sessão do histórico para vê-la aqui.')); return; }
    const legend = el('div', 'legend');
    for (const [cls, text] of [['exp', 'esperado'], ['hit', 'previsto · acerto'], ['err', 'previsto · erro']]) legend.append(el('span', 'lg ' + cls, text));
    head.append(legend);
    const marks = el('div', 'ml-marks');
    marks.append(provTag(p.input_origin, 'Entrada'));
    const seen = el('span', 'tag ' + (p.seen_in_training || p.stress_test ? 'pending' : 'persisted'),
      p.stress_test ? 'Teste de estresse' : p.seen_in_training ? 'Vista no treino' : 'Sessão nova');
    seen.title = p.seen_in_training ? 'Esta sessão entrou no treino ou na validação do modelo publicado: o acerto nela é otimista.' : 'O modelo publicado não usou esta sessão: o acerto nela é uma medida honesta.';
    marks.append(seen);
    const W = Math.max(420, Math.round(root.clientWidth || 720)), laneH = 26, top = 8, labelW = 96, x0 = labelW, x1 = W - 6, H = top + view.names.length * laneH + 22;
    const X = t => view.t1 === view.t0 ? (x0 + x1) / 2 : x0 + (t - view.t0) / (view.t1 - view.t0) * (x1 - x0);
    const s = svg('svg', {class: 'mlplot tl', width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img',
      'aria-label': `Classe prevista e classe esperada em cada janela da sessão: ${view.misses} erros em ${view.labelled} janelas avaliadas`});
    view.names.forEach((name, i) => {
      const y = top + i * laneH + laneH / 2;
      s.append(svg('text', {class: 'lane', x: 0, y: y + 3}, `${CLASS_GLYPH[name] || '·'} ${CLASS_SHORT[name] || name}`));
      s.append(svg('line', {class: 'base', x1: x0, x2: x1, y1: y, y2: y}));
    });
    const half = Math.max(1.5, (x1 - x0) / Math.max(1, view.windows.length) / 2);
    for (const seg of view.segments) {
      const y = top + seg.cls * laneH + laneH / 2;
      s.append(svg('rect', {class: 'exp', x: X(seg.start) - half, y: y - 8, width: Math.max(2, X(seg.end) - X(seg.start) + 2 * half), height: 16, rx: 2}));
    }
    for (const wnd of view.windows) {
      if (!Number.isInteger(wnd.predicted) || wnd.predicted < 0 || wnd.predicted >= view.names.length) continue;
      const y = top + wnd.predicted * laneH + laneH / 2, dot = svg('rect', {class: wnd.miss ? 'err' : wnd.evaluated ? 'hit' : 'amb', x: X(wnd.t) - 1.25, y: y - 5, width: 2.5, height: 10, rx: 1});
      const exp = wnd.expected < 0 ? 'sem rótulo' : (GESTURE_PT[view.names[wnd.expected]] || view.names[wnd.expected]) + (wnd.evaluated ? '' : ' · transição, fora do acerto');
      dot.append(svg('title', {}, `t ${fmt(wnd.t / 1000, 2)} s — previsto ${GESTURE_PT[view.names[wnd.predicted]] || view.names[wnd.predicted]} (${confPct(wnd.confidence)}) · esperado ${exp}`));
      s.append(dot);
    }
    s.append(svg('text', {x: x0, y: H - 4}, `${fmt(view.t0 / 1000, 1)} s`), svg('text', {x: x1, y: H - 4, 'text-anchor': 'end'}, `${fmt(view.t1 / 1000, 1)} s`));
    const grid = el('dl', 'kv-grid tl-kv');
    const kv = (k, v, scope, none) => { const d = el('div', 'kv'); d.append(el('dt', '', k), el('b', none ? 'none' : '', v)); if (scope) d.append(el('small', '', scope)); grid.append(d); };
    kv('Acerto por janela', pct1(p.window_accuracy), isNum(p.evaluated_windows) ? `${p.evaluated_windows} janelas com rótulo dominante` : '', !isNum(p.window_accuracy));
    kv('F1-macro', f3(p.window_f1_macro), 'nas mesmas janelas', !isNum(p.window_f1_macro));
    kv('Erros', String(view.misses), `em ${view.labelled} janelas avaliadas · ${view.windows.length - view.labelled} de transição`);
    kv('Participante', p.participant_id || '—', `${isNum(p.samples) ? p.samples : '—'} leituras`);
    root.replaceChildren(head, marks, s, grid,
      el('p', 'hint', 'Cada traço é uma janela de 10 leituras, na trilha do gesto previsto. A faixa clara mostra o gesto esperado; traço vermelho é erro. Janelas de transição entre dois gestos aparecem apagadas e não entram no acerto, como no treino.'));
  }

  // ---------------------------------------------------------------- 05.2 · busca de hiperparâmetros (Grid Search)
  const PARAM_PT = {lr_c: 'C', dt_max_depth: 'profundidade', dt_min_samples_leaf: 'mín. por folha', rf_n_estimators: 'árvores', rf_max_depth: 'profundidade',
    rf_min_samples_leaf: 'mín. por folha', mlp_hidden_layers: 'camadas', mlp_alpha: 'alpha', knn_n_neighbors: 'k', knn_weights: 'pesos', ada_n_estimators: 'estimadores', ada_learning_rate: 'taxa', ada_base_depth: 'profundidade da base'};
  const VALUE_PT = {distance: 'distância', uniform: 'uniforme'};
  // Profundidade nula no experimento é árvore sem limite; listas são as camadas da MLP.
  const paramValue = v => v === null || v === undefined ? 'sem limite' : Array.isArray(v) ? v.join('×') : typeof v === 'number' ? String(v).replace('.', ',') : (VALUE_PT[v] || String(v));
  const paramText = params => Object.entries(params || {}).map(([k, v]) => `${PARAM_PT[k] || k} ${paramValue(v)}`).join(' · ');
  const SEARCH_PROFILE_PT = {full: 'grade completa', compact: 'grade compacta'};
  /** Resultado da busca por família de modelo: todas as combinações avaliadas e a escolhida. Pura. */
  function gridSearchView(search) {
    const models = search && search.status === 'evaluated' && search.models && typeof search.models === 'object' ? search.models : null;
    if (!models) return null;
    const names = [...MODEL_ORDER.filter(n => n in models), ...Object.keys(models).filter(n => !MODEL_ORDER.includes(n))];
    const rows = names.map(name => {
      const fam = models[name] || {}, trials = (Array.isArray(fam.trials) ? fam.trials : []).filter(t => t && isNum(t.cv_f1_macro));
      const best = JSON.stringify(fam.best_params || {});
      return {name, label: modelName(name), combos: isNum(fam.evaluated_combinations) ? fam.evaluated_combinations : trials.length, best: isNum(fam.best_cv_f1_macro) ? fam.best_cv_f1_macro : null,
        bestText: paramText(fam.best_params), trials: trials.map(t => ({f1: t.cv_f1_macro, sd: isNum(t.cv_f1_macro_std) ? t.cv_f1_macro_std : null, gap: isNum(t.generalization_gap) ? t.generalization_gap : null,
          text: paramText(t.params), chosen: JSON.stringify(t.params || {}) === best}))};
    }).filter(r => r.trials.length);
    if (!rows.length) return null;
    return {rows, total: rows.reduce((a, r) => a + r.combos, 0), method: search.method === 'random' ? 'Random Search' : 'Grid Search',
      profile: SEARCH_PROFILE_PT[search.profile] || '', caveat: search.caveat || ''};
  }
  function renderGridSearch(root, search, tuning) {
    const view = gridSearchView(search);
    if (!view) { renderTuning(root, tuning); return; }        // experimentos antigos só têm o ajuste da árvore
    const head = el('header', 'panel-head'), title = el('div');
    title.append(el('span', 'eyebrow', `Hiperparâmetros · ${view.method}${view.profile ? ' · ' + view.profile : ''}`), el('h2', '', `${view.total} combinações avaliadas`));
    const legend = el('div', 'legend'); legend.append(el('span', 'lg fold', 'combinação'), el('span', 'lg test', 'escolhida'));
    head.append(title, legend);
    const W = Math.max(420, Math.round(root.clientWidth || 640)), rowH = 46, top = 30, labelW = Math.min(190, Math.round(W * 0.26)), textW = Math.min(300, Math.round(W * 0.34));
    const x0 = labelW + 12, x1 = W - textW - 16, H = top + view.rows.length * rowH + 2;
    const lo = Math.max(0, Math.floor(Math.min(...view.rows.flatMap(r => r.trials.map(t => t.f1))) * 10) / 10), X = v => x0 + Math.max(0, Math.min(1, (v - lo) / ((1 - lo) || 1))) * (x1 - x0);
    const s = svg('svg', {class: 'mlplot grid', width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'F1-macro médio na validação cruzada de cada combinação de hiperparâmetros, por modelo'});
    for (const t of [lo, (lo + 1) / 2, 1]) { s.append(svg('line', {class: 'axis', x1: X(t), x2: X(t), y1: top - 6, y2: H})); s.append(svg('text', {x: X(t), y: 12, 'text-anchor': 'middle'}, fmt(t, 2))); }
    s.append(svg('text', {x: W, y: 12, 'text-anchor': 'end'}, 'ESCOLHIDA · F1 NA CV'));
    view.rows.forEach((r, i) => {
      const y = top + i * rowH + rowH / 2, g = svg('g', {class: 'row'});
      g.append(svg('text', {class: 'name', x: 0, y: y - 1}, r.label), svg('text', {class: 'role', x: 0, y: y + 14}, `${r.combos} COMBINAÇÕES`));
      g.append(svg('line', {class: 'base', x1: X(lo), x2: X(1), y1: y, y2: y}));
      r.trials.filter(t => !t.chosen).concat(r.trials.filter(t => t.chosen)).forEach((t, k) => {
        const dot = svg('circle', {class: t.chosen ? 'test' : 'fold', cx: X(t.f1), cy: t.chosen ? y : y + ((k % 5) - 2) * 2.4, r: t.chosen ? 5 : 2.6});
        dot.append(svg('title', {}, `${r.label} — ${t.text} · F1 ${f3(t.f1)}${t.sd !== null ? ' ± ' + f3(t.sd) : ''}${t.gap !== null ? ' · treino − validação ' + f3(t.gap) : ''}${t.chosen ? ' · escolhida' : ''}`));
        g.append(dot);
      });
      g.append(svg('text', {class: 'best', x: W, y: y - 1, 'text-anchor': 'end'}, r.bestText || '—'), svg('text', {class: 'num', x: W, y: y + 16, 'text-anchor': 'end'}, f3(r.best)));
      s.append(g);
    });
    root.replaceChildren(head, s, el('p', 'hint', ['Cada ponto é uma combinação, avaliada por validação cruzada agrupada por participante, só nos dados de desenvolvimento.', view.caveat].filter(Boolean).join(' ')));
  }

  const MLLib = {serviceView, pickCohort, sortedPredictions, samplesFromFrames, inferOrigin, provOf, ageText, shortHash, modelName, cohortCaption,
    renderService, renderNotice, renderPublished, renderHeadline, renderCohorts, renderCompare, renderFocus, renderTuning, renderPipeline,
    renderInfLatest, renderInfLive, renderQuery, renderLedger, ledgerPredictions, pickInferenceSession,
    opsServices, opsSummary, opsIndicators, opsPipeline, telemetryAge, sinceText, labelledSessions, inferenceSummary, timelineView, gridSearchView,
    renderOpsServices, renderOpsIndicators, renderOpsPipeline, renderOpsDevice, drawTelemetry, renderInferenceSummary, renderSessionTimeline, renderGridSearch};

  globalThis.IntelLib = {setOrigin, srcName, drawChart, renderRecognizers, renderFlow, renderRejections, renderHistory, renderEvaluation, renderCollect, rejectionTotals, GESTURE_PT, SOURCE_PT, REASON_PT, GLYPH, reasonText, ML: MLLib};
})();

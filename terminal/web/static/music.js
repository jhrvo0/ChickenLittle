'use strict';
/* Air Music Pro — instrumento por distância com Web Audio nativo.
   A distância escolhe a nota (leitura direta, sem ML); a presença da mão abre o som; o IR
   (pelo perfil "Música") grava/para camadas do looper. O looper guarda eventos de nota, não
   áudio: cada camada é tocada por uma voz própria, sincronizada ao relógio do AudioContext. */
(() => {
  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALES = {
    pent_major: {name: 'Pentatônica maior', steps: [0, 2, 4, 7, 9]},
    pent_minor: {name: 'Pentatônica menor', steps: [0, 3, 5, 7, 10]},
    major: {name: 'Maior', steps: [0, 2, 4, 5, 7, 9, 11]},
    dorian: {name: 'Dórica', steps: [0, 2, 3, 5, 7, 9, 10]},
    chromatic: {name: 'Cromática', steps: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]},
  };
  const TIMBRES = [
    {id: 'glass', name: 'Vidro'}, {id: 'pad', name: 'Pad'}, {id: 'pluck', name: 'Pluck'}, {id: 'theremin', name: 'Teremim'},
  ];
  const MAX_LAYERS = 4;

  // ------------------------------------------------------------ funções puras (testadas no Node)
  function scaleNotes(root, scaleId, octaves) {
    const steps = (SCALES[scaleId] || SCALES.pent_major).steps, out = [];
    for (let o = 0; o < octaves; o++) for (const s of steps) out.push(root + 12 * o + s);
    out.push(root + 12 * octaves);
    return out;
  }
  /** Posição 0 (mão perto) → nota mais aguda, como num teremim. */
  function pickNote(position, notes) {
    if (position === null || position === undefined || !notes.length) return null;
    const p = Math.min(1, Math.max(0, position));
    return notes[Math.round((1 - p) * (notes.length - 1))];
  }
  const midiToFreq = m => 440 * Math.pow(2, (m - 69) / 12);
  const noteName = m => m === null ? '—' : NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);
  /** Valor de uma camada no instante `t` (eventos em degrau, cíclicos no loop). */
  function valueAt(events, t) {
    if (!events.length) return null;
    let lo = 0, hi = events.length - 1, idx = -1;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (events[mid].t <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1; }
    return idx < 0 ? events[events.length - 1].midi : events[idx].midi;
  }
  function loopSeconds(bpm, bars) { return bars * 4 * 60 / bpm; }

  // ------------------------------------------------------------ modo Piano (teclas na mesa)
  /* A distância vira teclas de largura fixa a partir de uma distância inicial. A nota toca uma vez
     quando a mão se firma numa tecla (N leituras seguidas na mesma faixa), não re-dispara com a mão
     parada, troca de tecla gera nova nota e a ausência da mão solta a nota. Usa a distância BRUTA
     de cada frame: o EMA do servidor leva ~4 leituras para chegar a 90% de um degrau e passaria
     por teclas intermediárias. A histerese nas bordas e a confirmação por N leituras fazem o papel
     do filtro. */
  const SOLFEGE = ['Dó', 'Ré', 'Mi', 'Fá', 'Sol', 'Lá', 'Si'];
  const MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11];
  const PIANO_DEFAULTS = {startCm: 5, keyCm: 3, keys: 8, hysteresisCm: 0.6, confirm: 2, release: 2, root: 60};
  // [mínimo, máximo, passo]
  const PIANO_LIMITS = {startCm: [2, 40, 0.5], keyCm: [1.5, 6, 0.5], keys: [5, 15, 1], hysteresisCm: [0, 1.5, 0.1], confirm: [1, 4, 1], release: [1, 5, 1]};
  function pianoConfig(partial) {
    const out = {...PIANO_DEFAULTS};
    for (const [k, [lo, hi, step]] of Object.entries(PIANO_LIMITS)) {
      const v = Number(partial && partial[k]);
      if (partial == null || partial[k] === undefined || partial[k] === null || !Number.isFinite(v)) continue;
      out[k] = Number((Math.round(Math.min(hi, Math.max(lo, v)) / step) * step).toFixed(2));
    }
    // A histerese nunca pode engolir uma tecla inteira.
    out.hysteresisCm = Number(Math.min(out.hysteresisCm, out.keyCm / 3).toFixed(2));
    return out;
  }
  /** Rótulo da tecla i: Dó, Ré, … Si, Dó′, Ré′ (uma plica por oitava acima da primeira). */
  function pianoLabel(i) { return SOLFEGE[i % 7] + '′'.repeat(Math.floor(i / 7)); }
  function pianoKeys(cfg) {
    const out = [];
    for (let i = 0; i < cfg.keys; i++) {
      const fromCm = cfg.startCm + i * cfg.keyCm;
      out.push({index: i, midi: cfg.root + 12 * Math.floor(i / 7) + MAJOR_STEPS[i % 7], label: pianoLabel(i),
        fromCm: Number(fromCm.toFixed(2)), toCm: Number((fromCm + cfg.keyCm).toFixed(2))});
    }
    return out;
  }
  /** Tecla sob a mão (ou null). Com `current`, a faixa dela é alargada pela histerese. */
  function keyAt(distanceCm, cfg, current) {
    if (typeof distanceCm !== 'number' || !Number.isFinite(distanceCm)) return null;
    if (current !== null && current !== undefined) {
      const lo = cfg.startCm + current * cfg.keyCm - cfg.hysteresisCm, hi = lo + cfg.keyCm + 2 * cfg.hysteresisCm;
      if (distanceCm >= lo && distanceCm < hi) return current;
    }
    const k = Math.floor((distanceCm - cfg.startCm) / cfg.keyCm);
    return k >= 0 && k < cfg.keys ? k : null;
  }
  /** Máquina de estados do teclado: uma leitura por frame do sensor, sem relógio próprio. */
  class PianoTracker {
    constructor(cfg) { this.configure(cfg); }
    configure(cfg) { this.cfg = pianoConfig(cfg); this.keys = pianoKeys(this.cfg); this.reset(); }
    reset() { this.active = null; this.candidate = null; this.count = 0; this.misses = 0; this.lastCm = null; }
    /** Uma leitura (cm, ou null se inválida). Devolve {type: 'attack'|'release', key} ou null. */
    push(distanceCm) {
      const d = typeof distanceCm === 'number' && Number.isFinite(distanceCm) ? distanceCm : null;
      this.lastCm = d;
      const k = keyAt(d, this.cfg, this.active !== null ? this.active : this.candidate);
      if (k === null) {
        this.candidate = null; this.count = 0;
        if (this.active !== null && ++this.misses >= this.cfg.release) {
          const key = this.keys[this.active]; this.active = null; this.misses = 0;
          return {type: 'release', key};
        }
        return null;
      }
      this.misses = 0;
      if (k === this.active) { this.candidate = null; this.count = 0; return null; }
      if (k !== this.candidate) { this.candidate = k; this.count = 0; }
      if (++this.count >= this.cfg.confirm) {
        this.active = k; this.candidate = null; this.count = 0;
        return {type: 'attack', key: this.keys[k]};
      }
      return null;
    }
  }
  /** Marcas para a régua ou o papel na mesa: bordas das teclas, em cm a partir do sensor. */
  function rulerMarks(cfg) {
    const out = [];
    for (let i = 0; i <= cfg.keys; i++) out.push(Number((cfg.startCm + i * cfg.keyCm).toFixed(2)));
    return out;
  }
  // Índices das teclas: 0 = Dó, 1 = Ré, 2 = Mi, 3 = Fá, 4 = Sol, 5 = Lá.
  const SONGS = {
    twinkle: {name: 'Brilha, brilha, estrelinha', notes: [
      0, 0, 4, 4, 5, 5, 4, 3, 3, 2, 2, 1, 1, 0,
      4, 4, 3, 3, 2, 2, 1, 4, 4, 3, 3, 2, 2, 1,
      0, 0, 4, 4, 5, 5, 4, 3, 3, 2, 2, 1, 1, 0]},
  };
  /** Guia: avança quando a tecla tocada é a esperada; ao fim da música, volta ao início. */
  function songStep(song, pos, keyIndex) {
    if (!song || keyIndex !== song.notes[pos]) return pos;
    return pos + 1 >= song.notes.length ? 0 : pos + 1;
  }

  // ------------------------------------------------------------ voz
  class Voice {
    constructor(ctx, out, timbre) {
      this.ctx = ctx; this.timbre = timbre; this.midi = null; this.on = false;
      this.filter = ctx.createBiquadFilter(); this.filter.type = 'lowpass'; this.filter.Q.value = 0.8;
      this.amp = ctx.createGain(); this.amp.gain.value = 0;
      this.filter.connect(this.amp); this.amp.connect(out);
      const types = {glass: ['sine', 'triangle'], pad: ['sawtooth', 'sawtooth'], pluck: ['square', 'triangle'], theremin: ['sine', 'sine']}[timbre];
      this.oscs = types.map((type, i) => {
        const o = ctx.createOscillator(); o.type = type;
        if (timbre === 'pad') o.detune.value = i ? 7 : -7;
        const g = ctx.createGain(); g.gain.value = timbre === 'glass' && i ? 0.25 : timbre === 'theremin' && i ? 0 : 0.5;
        o.connect(g); g.connect(this.filter); o.start(); return {o, ratio: timbre === 'glass' && i ? 2 : 1};
      });
      this.brightness = 0.6; this.level = 0.7;
    }
    set(midi, level) {
      const ctx = this.ctx, now = ctx.currentTime;
      const glide = this.timbre === 'theremin' ? 0.09 : this.timbre === 'pad' ? 0.05 : 0.012;
      const cutoff = 300 + 6000 * this.brightness * this.brightness;
      this.filter.frequency.setTargetAtTime(cutoff * (this.timbre === 'pluck' ? 0.7 : 1), now, 0.05);
      if (midi === null) {
        if (this.on) { this.amp.gain.cancelScheduledValues(now); this.amp.gain.setTargetAtTime(0, now, this.timbre === 'pad' ? 0.25 : 0.08); }
        this.on = false; this.midi = null; return;
      }
      const freq = midiToFreq(midi), changed = midi !== this.midi;
      for (const {o, ratio} of this.oscs) o.frequency.setTargetAtTime(freq * ratio, now, glide);
      const peak = 0.22 * level;
      if (!this.on || (changed && (this.timbre === 'pluck' || this.timbre === 'glass'))) {
        const g = this.amp.gain; g.cancelScheduledValues(now); g.setValueAtTime(Math.max(0.0001, g.value), now);
        if (this.timbre === 'pluck') { g.linearRampToValueAtTime(peak, now + 0.004); g.setTargetAtTime(0.0001, now + 0.01, 0.12); }
        else if (this.timbre === 'glass') { g.linearRampToValueAtTime(peak, now + 0.006); g.setTargetAtTime(peak * 0.3, now + 0.02, 0.25); }
        else g.setTargetAtTime(peak, now, this.timbre === 'pad' ? 0.18 : 0.03);
      } else if (this.timbre === 'theremin' || this.timbre === 'pad') this.amp.gain.setTargetAtTime(peak, now, 0.05);
      this.on = true; this.midi = midi;
    }
    /** Ataque discreto (modo Piano): sempre re-dispara o envelope, sem glide entre notas. */
    strike(midi, level) {
      const ctx = this.ctx, now = ctx.currentTime, freq = midiToFreq(midi), peak = 0.24 * level;
      const cutoff = 300 + 6000 * this.brightness * this.brightness;
      this.filter.frequency.setTargetAtTime(cutoff * (this.timbre === 'pluck' ? 0.8 : 1), now, 0.02);
      const g = this.amp.gain, gap = this.on ? 0.006 : 0; // micro-silêncio separa notas repetidas
      g.cancelScheduledValues(now); g.setValueAtTime(Math.max(0.0001, g.value), now);
      if (gap) g.linearRampToValueAtTime(0.0001, now + gap);
      for (const {o, ratio} of this.oscs) { o.frequency.cancelScheduledValues(now); o.frequency.setValueAtTime(freq * ratio, now + gap); }
      g.linearRampToValueAtTime(peak, now + gap + 0.006);
      const sustain = {pluck: 0.0001, glass: peak * 0.25, pad: peak * 0.6, theremin: peak * 0.7}[this.timbre];
      const tau = {pluck: 0.35, glass: 0.4, pad: 0.5, theremin: 0.4}[this.timbre];
      g.setTargetAtTime(sustain, now + gap + 0.02, tau);
      this.on = true; this.midi = midi;
    }
    dispose() {
      const now = this.ctx.currentTime;
      this.amp.gain.setTargetAtTime(0, now, 0.05);
      setTimeout(() => { for (const {o} of this.oscs) { try { o.stop(); } catch (_) {} } this.amp.disconnect(); }, 400);
    }
  }

  function impulse(ctx, seconds) {
    const len = Math.round(ctx.sampleRate * seconds), buf = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6); }
    return buf;
  }

  // ------------------------------------------------------------ instrumento + looper
  class AirMusic {
    constructor() {
      this.ctx = null; this.enabled = false;
      this.timbreIndex = 0; this.scale = 'pent_major'; this.root = 57; this.octaves = 2;
      this.volume = 0.7; this.brightness = 0.6; this.echo = 0.25; this.space = 0.3; this.muted = false;
      this.bpm = 90; this.bars = 2;
      this.layers = []; this.playing = false; this.recording = null; this.loopStart = 0;
      this.current = null; this.live = null; this.onChange = null; this.onPianoEvent = null;
      this.mode = 'theremin'; // 'theremin' (contínuo) ou 'piano' (teclas discretas)
      this.piano = new PianoTracker(PIANO_DEFAULTS); this.pianoKey = null;
      this.guide = {on: false, song: 'twinkle', pos: 0};
    }
    setMode(mode) {
      if (mode !== 'theremin' && mode !== 'piano') return;
      if (mode === this.mode) return;
      this.silenceLive(); this.piano.reset(); this.pianoKey = null; this.mode = mode;
      this._changed();
    }
    configurePiano(cfg) {
      this.silenceLive(); this.pianoKey = null;
      this.piano.configure({...this.piano.cfg, ...cfg});
      this._changed();
    }
    /** Uma leitura bruta do sensor no modo Piano (cm, ou null sem leitura válida). */
    pianoInput(distanceCm) {
      const ev = this.piano.push(distanceCm);
      if (!ev) return null;
      if (ev.type === 'attack') {
        this.pianoKey = ev.key; this.current = ev.key.midi;
        if (this.live && this.enabled && !this.muted) this.live.strike(ev.key.midi, 0.9);
        if (this.guide.on) this.guide.pos = songStep(SONGS[this.guide.song], this.guide.pos, ev.key.index);
      } else {
        this.pianoKey = null; this.current = null;
        if (this.live && this.enabled) this.live.set(null, 0);
      }
      if (this.recording) this._capture(this.current);
      if (this.onPianoEvent) this.onPianoEvent(ev);
      this._changed();
      return ev;
    }
    get timbre() { return TIMBRES[this.timbreIndex].id; }
    get notes() { return scaleNotes(this.root, this.scale, this.octaves); }
    get loopLength() { return this.layers.length ? this.layers[0].length : loopSeconds(this.bpm, this.bars); }

    async enable() {
      if (!this.ctx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) throw new Error('Este navegador não oferece Web Audio.');
        const ctx = this.ctx = new Ctx();
        this.master = ctx.createGain();
        const comp = ctx.createDynamicsCompressor(); comp.threshold.value = -14; comp.ratio.value = 3;
        this.bus = ctx.createGain();
        this.delay = ctx.createDelay(2); this.feedback = ctx.createGain(); this.echoWet = ctx.createGain();
        this.reverb = ctx.createConvolver(); this.reverb.buffer = impulse(ctx, 2.6); this.spaceWet = ctx.createGain();
        this.bus.connect(this.master);
        this.bus.connect(this.delay); this.delay.connect(this.feedback); this.feedback.connect(this.delay); this.delay.connect(this.echoWet); this.echoWet.connect(this.master);
        this.bus.connect(this.reverb); this.reverb.connect(this.spaceWet); this.spaceWet.connect(this.master);
        this.master.connect(comp); comp.connect(ctx.destination);
        this._timer = setInterval(() => this._tick(), 20);
      }
      await this.ctx.resume();
      this.enabled = true; this.applyMix(); this._newLiveVoice(); this._changed();
    }
    disable() {
      this.enabled = false;
      if (this.live) { this.live.dispose(); this.live = null; }
      for (const l of this.layers) if (l.voice) l.voice.set(null, 0);
      if (this.ctx) this.ctx.suspend();
      this._changed();
    }
    applyMix() {
      if (!this.ctx) return;
      const now = this.ctx.currentTime, beat = 60 / this.bpm;
      this.master.gain.setTargetAtTime(this.volume, now, 0.05);
      this.delay.delayTime.setTargetAtTime(beat * 0.75, now, 0.05);
      this.feedback.gain.setTargetAtTime(0.25 + 0.45 * this.echo, now, 0.05);
      this.echoWet.gain.setTargetAtTime(this.echo, now, 0.05);
      this.spaceWet.gain.setTargetAtTime(this.space * 0.8, now, 0.05);
      for (const v of [this.live, ...this.layers.map(l => l.voice)]) if (v) v.brightness = this.brightness;
    }
    _newLiveVoice() {
      if (!this.ctx) return;
      if (this.live) this.live.dispose();
      this.live = new Voice(this.ctx, this.bus, this.timbre); this.live.brightness = this.brightness;
    }
    nextTimbre() { this.timbreIndex = (this.timbreIndex + 1) % TIMBRES.length; this._newLiveVoice(); this._changed(); }
    setTimbre(id) { const i = TIMBRES.findIndex(t => t.id === id); if (i >= 0) { this.timbreIndex = i; this._newLiveVoice(); this._changed(); } }

    /** Entrada contínua a cada quadro (somente com o módulo de música aberto). */
    input({position, velocity}) {
      if (this.mode === 'piano') return; // o piano recebe cada frame bruto por `pianoInput`
      const midi = this.muted ? null : pickNote(position, this.notes);
      const level = 0.75 + 0.25 * Math.min(1, Math.abs(velocity || 0) / 60);
      if (this.live && this.enabled) this.live.set(midi, level);
      if (midi !== this.current) {
        this.current = midi;
        if (this.recording) this._capture(midi);
        this._changed();
      }
    }
    silenceLive() {
      if (this.live) this.live.set(null, 0);
      const sounding = this.current !== null || this.pianoKey !== null;
      this.current = null; this.pianoKey = null; this.piano.reset();
      if (this.recording) this._capture(null);
      if (sounding) this._changed();
    }

    action(name) {
      if (name === 'music.toggle_record') this.recording ? this.stopRecording() : this.startRecording();
      else if (name === 'music.toggle_play') this.togglePlay();
      else if (name === 'music.next_timbre') this.nextTimbre();
      else if (name === 'music.clear_layer') this.undo();
      else if (name === 'music.toggle_mute') { this.muted = !this.muted; this._changed(); }
      else return false;
      return true;
    }
    _pos() { return this.ctx ? ((this.ctx.currentTime - this.loopStart) % this.loopLength + this.loopLength) % this.loopLength : 0; }
    startRecording() {
      if (!this.enabled) throw new Error('Ative o áudio antes de gravar.');
      if (this.layers.length >= MAX_LAYERS) throw new Error('Limite de 4 camadas. Apague uma para gravar outra.');
      const first = this.layers.length === 0;
      if (first) { this.loopStart = this.ctx.currentTime; this.playing = true; }
      const length = first ? loopSeconds(this.bpm, this.bars) : this.loopLength;
      this.recording = {events: [], startedAt: this.ctx.currentTime, length, timbre: this.timbre};
      this._capture(this.current);
      this._changed();
    }
    _capture(midi) {
      const r = this.recording; if (!r) return;
      const t = this.layers.length ? this._pos() : this.ctx.currentTime - this.loopStart;
      r.events.push({t: Math.max(0, Math.min(r.length - 1e-3, t)), midi});
    }
    stopRecording() {
      const r = this.recording; if (!r) return;
      this.recording = null;
      const events = r.events.slice().sort((a, b) => a.t - b.t);
      if (events.some(e => e.midi !== null)) {
        const voice = new Voice(this.ctx, this.bus, r.timbre); voice.brightness = this.brightness;
        this.layers.push({events, length: r.length, timbre: r.timbre, voice, muted: false});
      } else if (!this.layers.length) this.playing = false;
      this._changed();
    }
    togglePlay() {
      if (!this.layers.length) return;
      this.playing = !this.playing;
      if (this.playing && this.ctx) this.loopStart = this.ctx.currentTime;
      if (!this.playing) for (const l of this.layers) l.voice.set(null, 0);
      this._changed();
    }
    undo() {
      if (this.recording) { this.recording = null; if (!this.layers.length) this.playing = false; this._changed(); return; }
      const l = this.layers.pop(); if (l) l.voice.dispose();
      if (!this.layers.length) this.playing = false;
      this._changed();
    }
    toggleLayer(i) { const l = this.layers[i]; if (l) { l.muted = !l.muted; if (l.muted) l.voice.set(null, 0); this._changed(); } }
    _tick() {
      if (!this.ctx || !this.enabled) return;
      if (this.recording && this.ctx.currentTime - this.recording.startedAt >= this.recording.length) this.stopRecording();
      if (!this.playing) return;
      const pos = this._pos();
      for (const l of this.layers) if (!l.muted) l.voice.set(valueAt(l.events, pos), 0.8);
    }
    pause() { if (this.ctx && this.enabled) { this.silenceLive(); for (const l of this.layers) l.voice.set(null, 0); this.ctx.suspend(); } }
    resume() { if (this.ctx && this.enabled) this.ctx.resume(); }
    position() { return this.playing || this.recording ? this._pos() / this.loopLength : null; }
    _changed() { if (this.onChange) this.onChange(); }
  }

  globalThis.AirMusicLib = {AirMusic, SCALES, TIMBRES, NAMES, scaleNotes, pickNote, midiToFreq, noteName, valueAt, loopSeconds,
    SOLFEGE, PIANO_DEFAULTS, PIANO_LIMITS, pianoConfig, pianoKeys, pianoLabel, keyAt, PianoTracker, rulerMarks, SONGS, songStep};
})();

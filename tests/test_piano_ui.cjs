// Modo Piano do Air Music: funções puras de music.js (carregadas no Node sem DOM nem Web Audio).
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

function lib() {
  const context = {console, performance: {now: () => 0}, Math, Number, JSON, Object, Array, String, Float32Array};
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('terminal/web/static/music.js', 'utf8'), context, {filename: 'music.js'});
  return context.AirMusicLib;
}
const ML = lib();
const plain = v => JSON.parse(JSON.stringify(v));
const feed = (tracker, readings) => readings.map(d => tracker.push(d)).filter(Boolean).map(e => `${e.type}:${e.key.label}`);

test('teclas: Dó Ré Mi Fá Sol Lá Si Dó′ de 3 cm a partir da 1ª tecla, escala maior natural', () => {
  const cfg = ML.pianoConfig({startCm: 5});
  const keys = plain(ML.pianoKeys(cfg));
  assert.deepEqual(keys.map(k => k.label), ['Dó', 'Ré', 'Mi', 'Fá', 'Sol', 'Lá', 'Si', 'Dó′']);
  assert.deepEqual(keys.map(k => k.midi), [60, 62, 64, 65, 67, 69, 71, 72]);
  assert.deepEqual([keys[0].fromCm, keys[0].toCm, keys[7].fromCm, keys[7].toCm], [5, 8, 26, 29]);
  assert.deepEqual(plain(ML.rulerMarks(cfg)), [5, 8, 11, 14, 17, 20, 23, 26, 29]);
  assert.equal(ML.pianoKeys(ML.pianoConfig({keys: 12}))[11].label, 'Sol′');
});

test('configuração: limites, passo e histerese nunca maior que 1/3 da tecla', () => {
  const cfg = ML.pianoConfig({startCm: 1, keyCm: 9, keys: 30, hysteresisCm: 1.5, confirm: 0});
  assert.equal(cfg.startCm, 2); assert.equal(cfg.keyCm, 6); assert.equal(cfg.keys, 15); assert.equal(cfg.confirm, 1);
  assert.equal(ML.pianoConfig({keyCm: 1.5, hysteresisCm: 1.5}).hysteresisCm, 0.5);
  assert.equal(ML.pianoConfig({startCm: 7.3}).startCm, 7.5);
  assert.deepEqual(plain(ML.pianoConfig(null)), plain(ML.PIANO_DEFAULTS));
  assert.equal(ML.pianoConfig({startCm: 'x'}).startCm, 5);
});

test('keyAt: faixas, fora do teclado e histerese só a favor da tecla atual', () => {
  const cfg = ML.pianoConfig({startCm: 5, hysteresisCm: 0.6});
  assert.equal(ML.keyAt(5, cfg), 0); assert.equal(ML.keyAt(7.99, cfg), 0); assert.equal(ML.keyAt(8, cfg), 1);
  assert.equal(ML.keyAt(4.9, cfg), null); assert.equal(ML.keyAt(29, cfg), null); assert.equal(ML.keyAt(null, cfg), null);
  assert.equal(ML.keyAt(8.5, cfg, 0), 0, 'dentro da histerese fica na tecla atual');
  assert.equal(ML.keyAt(8.7, cfg, 0), 1, 'passou da histerese: troca');
  assert.equal(ML.keyAt(4.5, cfg, 0), 0, 'histerese também na borda externa');
});

test('disparo discreto: ataque após N leituras, sem re-disparo parado, troca gera nota, ausência solta', () => {
  const t = new ML.PianoTracker({startCm: 5, confirm: 2, release: 2});
  assert.deepEqual(feed(t, [6.5]), [], 'uma leitura não basta');
  assert.deepEqual(feed(t, [6.4]), ['attack:Dó']);
  assert.deepEqual(feed(t, [6.6, 6.2, 6.9, 6.5, 6.4]), [], 'mão parada não re-dispara');
  assert.deepEqual(feed(t, [18, 18.3]), ['attack:Sol']);
  assert.deepEqual(feed(t, [null]), [], 'uma leitura perdida não solta');
  assert.deepEqual(feed(t, [18.1, null, 120]), ['release:Sol'], 'mão fora (inválida ou longe) solta');
  assert.equal(t.active, null);
  assert.deepEqual(feed(t, [18, 18.2]), ['attack:Sol'], 'tirar e voltar repete a nota');
});

test('histerese: ruído de ±0,5 cm na borda entre Dó e Ré não alterna a nota', () => {
  const t = new ML.PianoTracker({startCm: 5, confirm: 2, hysteresisCm: 0.6});
  const noisy = [7.2, 7.4, 7.6, 8.4, 7.7, 8.5, 7.5, 8.3, 8.5, 7.6, 8.2, 8.4];
  assert.deepEqual(feed(t, noisy), ['attack:Dó']);
  const raw = new ML.PianoTracker({startCm: 5, confirm: 1, hysteresisCm: 0});
  assert.ok(feed(raw, noisy).length > 4, 'sem histerese e sem confirmação a mesma entrada alterna');
});

test('pico isolado não dispara nota com confirmação 2; com confirmação 1 o ataque é imediato', () => {
  const t = new ML.PianoTracker({startCm: 5, confirm: 2});
  assert.deepEqual(feed(t, [6.5, 6.5, 20, 6.5, 6.5]), ['attack:Dó']);
  const fast = new ML.PianoTracker({startCm: 5, confirm: 1});
  assert.deepEqual(feed(fast, [12]), ['attack:Mi']);
});

test('reconfigurar zera o estado e a calibração desloca as teclas', () => {
  const t = new ML.PianoTracker({startCm: 5});
  feed(t, [6, 6]); assert.equal(t.active, 0);
  t.configure({startCm: 10});
  assert.equal(t.active, null);
  assert.deepEqual(feed(t, [6, 6, 11, 11]), ['attack:Dó']);
});

test('guia de "Brilha, brilha, estrelinha": cabe em 8 teclas e só avança na tecla certa', () => {
  const song = ML.SONGS.twinkle;
  assert.equal(song.notes.length, 42);
  assert.ok(song.notes.every(k => k >= 0 && k < 8));
  assert.deepEqual(plain(song.notes.slice(0, 7).map(ML.pianoLabel)), ['Dó', 'Dó', 'Sol', 'Sol', 'Lá', 'Lá', 'Sol']);
  assert.equal(ML.songStep(song, 0, 0), 1);
  assert.equal(ML.songStep(song, 1, 3), 1, 'tecla errada não avança');
  assert.equal(ML.songStep(song, song.notes.length - 1, 0), 0, 'fim volta ao início');
});

test('AirMusic no modo Piano: entrada contínua é ignorada e frames brutos tocam e soltam', () => {
  const m = new ML.AirMusic();
  m.setMode('piano'); m.guide.on = true;
  m.input({position: 0.5, velocity: 0});
  assert.equal(m.current, null);
  m.pianoInput(6); const ev = m.pianoInput(6.2);
  assert.equal(ev.type, 'attack'); assert.equal(m.current, 60); assert.equal(m.pianoKey.label, 'Dó');
  assert.equal(m.guide.pos, 1);
  m.pianoInput(null); m.pianoInput(null);
  assert.equal(m.current, null); assert.equal(m.pianoKey, null);
  m.setMode('theremin');
  assert.equal(m.mode, 'theremin'); assert.equal(m.piano.active, null);
});

test('Piano + Canvas: cada nota tem cor própria e posição no centro da tecla', () => {
  const ctx = {console, performance: {now: () => 0}, Math, Number, JSON, Object, Array, String, Float32Array};
  ctx.globalThis = ctx; vm.createContext(ctx);
  vm.runInContext(fs.readFileSync('terminal/web/static/canvas.js', 'utf8'), ctx, {filename: 'canvas.js'});
  const {noteVisual, NOTE_COLORS} = ctx.MotionCanvasLib;
  assert.equal(new Set(NOTE_COLORS.map(c => c.join())).size, 7, 'Dó..Si com cores diferentes');
  const first = plain(noteVisual(0, 8)), last = plain(noteVisual(7, 8));
  assert.equal(first.x, 0.0625); assert.equal(last.x, 0.9375);
  assert.deepEqual(last.color, first.color, 'Dó′ repete a cor do Dó');
  assert.equal(last.octave, 1);
  assert.equal(plain(noteVisual(99, 8)).x, 0.9375, 'índice fora do teclado é limitado');
});

test('AirMusic avisa cada ataque e soltura do Piano (é o que o canvas escuta)', () => {
  const m = new ML.AirMusic(), seen = [];
  m.setMode('piano'); m.onPianoEvent = ev => seen.push(`${ev.type}:${ev.key.index}`);
  for (const d of [12, 12, 12, null, null, 18, 18]) m.pianoInput(d);
  assert.deepEqual(seen, ['attack:2', 'release:2', 'attack:4']);
});

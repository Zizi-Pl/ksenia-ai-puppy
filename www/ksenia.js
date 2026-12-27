const NS = 'http://www.w3.org/2000/svg';
// repeatable randomness so the fur always looks the same
let seed = 11;
const rnd = () => {
  seed = (seed * 16807) % 2147483647;
  return seed / 2147483647;
};

// a strand's colour depends on the light (from the top left): lighter on top, darker in shadow
const C0 = [196, 157, 108], C1 = [255, 248, 233];
function tone(t) {
  t = Math.max(0, Math.min(1, t));
  const c = C0.map((v, i) => Math.round(v + (C1[i] - v) * t));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

function strand(g, d, color, w, op) {
  const el = document.createElementNS(NS, 'path');
  el.setAttribute('d', d); el.setAttribute('stroke', color);
  el.setAttribute('stroke-width', w); el.setAttribute('fill', 'none');
  el.setAttribute('stroke-linecap', 'round'); el.setAttribute('stroke-linejoin', 'round');
  el.setAttribute('opacity', op);
  g.appendChild(el);
}

// curl: a strand winding into a loose ring (typical maltipoo coat)
function curl(g, x, y, ang, L, curlAmt, w, color, op) {
  const steps = 9, dir = rnd() < .5 ? -1 : 1;
  let d = `M${x.toFixed(1)} ${y.toFixed(1)}`;
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    ang += dir * curlAmt * t * 0.35;          // winds tighter and tighter
    x += Math.cos(ang) * L / steps; y += Math.sin(ang) * L / steps;
    d += ` L${x.toFixed(1)} ${y.toFixed(1)}`;
  }
  strand(g, d, color, w, op);
}

function fur(id, cx, cy, rx, ry, o = {}) {
  const { rot = 0, edge = 60, inner = 50, len = 12, fall = 0.5, curlAmt = 2.2,
          base = .5, avoid = [] } = o;
  const g = document.getElementById(id);
  if (rot) g.setAttribute('transform', `rotate(${rot} ${cx} ${cy})`);
  const blocked = (x, y) => avoid.some(([ax, ay, ar, br]) =>
    ((x - ax) / ar) ** 2 + ((y - ay) / (br || ar)) ** 2 < 1);
  const light = (x, y) => base + (-(x - cx) / rx * 0.25) + (-(y - cy) / ry * 0.35);

  const pass = (n, onEdge, w, dark, op) => {
    for (let i = 0; i < n; i++) {
      let x, y, ang;
      if (onEdge) {
        const a = (i / n) * Math.PI * 2 + rnd() * 0.2, k = 0.85 + rnd() * 0.1;
        x = cx + Math.cos(a) * rx * k; y = cy + Math.sin(a) * ry * k;
        const nx = Math.cos(a) / rx, ny = Math.sin(a) / ry + fall / Math.max(rx, ry);
        ang = Math.atan2(ny, nx);
      } else {
        const a = rnd() * Math.PI * 2, r = Math.sqrt(rnd()) * 0.95;
        x = cx + Math.cos(a) * rx * r; y = cy + Math.sin(a) * ry * r;
        ang = Math.PI / 2 + (rnd() - .5) * 2.2;
      }
      if (blocked(x, y)) continue;
      const L = len * (0.6 + rnd() * 0.6) * (onEdge ? 1.15 : 1);
      curl(g, x, y, ang, L, curlAmt * (0.7 + rnd() * 0.6), w,
           tone(light(x, y) - dark + (rnd() - .5) * .15), op);
    }
  };
  pass(Math.round(inner * .6), false, 3.4, .35, .55);   // shadow – underside of the coat
  pass(edge, true, 3.2, .3, .7);                        // edge – shaded
  pass(inner, false, 2.2, 0, .95);                      // top
  pass(Math.round(edge * .8), true, 1.9, -.05, .95);    // edge – light
  pass(Math.round(inner * .35), false, 1.2, -.3, .9);   // shine
}

// places without fur on the face (eyes, nose, mouth)
const faceAvoid = [[126,112,14,15],[174,112,14,15],[150,150,24,18]];

fur('tailCurls', 228, 232, 14, 27, { rot: 35, edge: 50, inner: 50, len: 12, fall: .1, base: .55 });
fur('bodyCurls', 150, 242, 58, 60, { edge: 90, inner: 170, len: 11, base: .45 });
fur('bodyCurls', 150, 282, 68, 32, { edge: 70, inner: 90, len: 10, fall: .8, base: .4 });
fur('chestCurls', 150, 212, 28, 26, { edge: 0, inner: 60, len: 9, base: .8 });
fur('pawLCurls', 124, 268, 14, 43, { edge: 50, inner: 70, len: 8, fall: .3, base: .6 });
fur('pawRCurls', 176, 268, 14, 43, { edge: 50, inner: 70, len: 8, fall: .3, base: .55 });
fur('neckFur', 150, 178, 46, 14, { edge: 36, inner: 50, len: 8, fall: .6, base: .55 });
fur('earLCurls', 84, 128, 23, 38, { rot: 12, edge: 64, inner: 100, len: 11, fall: 1, base: .3 });
fur('earRCurls', 216, 128, 23, 38, { rot: -12, edge: 64, inner: 100, len: 11, fall: 1, base: .35 });
fur('headCurls', 150, 115, 68, 56, { edge: 110, inner: 200, len: 10, fall: .4, base: .6, avoid: faceAvoid });
fur('topCurls', 120, 64, 17, 14, { edge: 26, inner: 34, len: 9, fall: .3, base: .75 });
fur('topCurls', 180, 64, 17, 14, { edge: 26, inner: 34, len: 9, fall: .3, base: .75 });
fur('topCurls', 150, 56, 20, 16, { edge: 30, inner: 40, len: 10, fall: .3, base: .85 });
fur('fringe', 150, 84, 44, 11, { edge: 40, inner: 50, len: 10, fall: 2, base: .75,
  avoid: [[126,114,11,11],[174,114,11,11]] });
(() => {
  const q = (t, y0, yc) => [(1-t)*(1-t)*108 + 2*(1-t)*t*150 + t*t*192, (1-t)*(1-t)*y0 + 2*(1-t)*t*yc + t*t*y0];
  const studs = document.getElementById('studs');
  [0.2, 0.35, 0.65, 0.8].forEach(t => {
    const [x, y] = q(t, 172.5, 199);
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', x); c.setAttribute('cy', y); c.setAttribute('r', 2.2); c.setAttribute('fill', '#ffe7a8');
    c.setAttribute('stroke', '#c9a23a'); c.setAttribute('stroke-width', .8); studs.appendChild(c);
  });
  const g = document.getElementById('collarFur');
  for (let i = 0; i < 22; i++) {
    const t = .04 + rnd() * .92, [x, y] = q(t, 165, 190);
    curl(g, x, y - 3, Math.PI/2 + (rnd()-.5)*.8, 3 + rnd()*3, 2, 2.4, tone(.55 + rnd()*.3), .95);
  }
  for (let i = 0; i < 34; i++) {
    const t = .06 + rnd() * .88, [x, y] = q(t, 180, 207);
    if (Math.abs(x - 150) < 9) continue;
    curl(g, x, y + 1, -Math.PI/2 + (rnd()-.5)*1.4, 3 + rnd()*3, 2, 2.2, tone(.5 + rnd()*.25), .9);
  }
})();
fur('muzzleCurls', 150, 148, 37, 27, { edge: 56, inner: 26, len: 6, fall: 1, curlAmt: 1.5, base: .8,
  avoid: [[150,154,22,14],[150,138,15,10]] });

// --- animations ---
const head = document.getElementById('head');
const dog = document.getElementById('dog');
const tail = document.getElementById('tail');
const jaw = document.getElementById('jaw');
const tongue = document.getElementById('tongue');
const lids = document.getElementById('lids');
const pupils = document.getElementById('pupils');
let talking = false, timer = null;

function setMouth(open) {
  jaw.setAttribute('ry', open * 11);
  tongue.setAttribute('ry', open * 7);
  tongue.setAttribute('cy', 162 + open * 5);
}

var startTalking = () => {
  talking = true;
  head.classList.add('talk'); dog.classList.add('flop'); tail.classList.add('fast');
  clearInterval(timer);
  timer = setInterval(() => setMouth(0.2 + Math.random() * 0.8), 120);
}
var stopTalking = () => {
  talking = false;
  clearInterval(timer);
  head.classList.remove('talk'); dog.classList.remove('flop'); tail.classList.remove('fast');
  setMouth(0);
}

// blinking
setInterval(() => {
  lids.style.transform = 'scaleY(1)';
  setTimeout(() => lids.style.transform = 'scaleY(0)', 130);
}, 3800);

// looking around
setInterval(() => {
  const x = (Math.random() - .5) * 5, y = (Math.random() - .5) * 3;
  pupils.style.transform = `translate(${x}px, ${y}px)`;
}, 2000);

// sometimes pants with the tongue out
setInterval(() => {
  if (talking) return;
  let n = 0;
  const p = setInterval(() => {
    setMouth(n % 2 ? 0.45 : 0.7);
    if (++n > 8) { clearInterval(p); if (!talking) setMouth(0); }
  }, 180);
}, 9000);


// --- speech bubble ---
const bubble = document.getElementById('bubble');
function say(text) {
  bubble.textContent = text;
  bubble.classList.remove('pop'); void bubble.offsetWidth; bubble.classList.add('pop');
}

// --- petting: hearts, blush, bark ---
const blushes = document.querySelectorAll('.blush');
const heartsBox = document.getElementById('hearts');
let petTimer = null;

function bark() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext; if (!Ctx) return;
    const ctx = new Ctx(), t = ctx.currentTime;
    [[0, 420, 680, 340, .22, 'triangle'], [.22, 520, 820, 600, .16, 'sine']].forEach(([d, f0, f1, f2, v, type]) => {
      const o = ctx.createOscillator(), g = ctx.createGain(); o.type = type;
      o.frequency.setValueAtTime(f0, t + d);
      o.frequency.exponentialRampToValueAtTime(f1, t + d + .08);
      o.frequency.exponentialRampToValueAtTime(f2, t + d + .18);
      g.gain.setValueAtTime(.01, t + d); g.gain.linearRampToValueAtTime(v, t + d + .04);
      g.gain.exponentialRampToValueAtTime(.001, t + d + .2);
      o.connect(g); g.connect(ctx.destination); o.start(t + d); o.stop(t + d + .22);
    });
  } catch {}
}

function hearts() {
  const sym = ['❤️', '💖', '🧡', '🐾', '✨'];
  for (let i = 0; i < 6; i++) {
    const h = document.createElement('div'); h.className = 'heart';
    h.textContent = sym[Math.floor(Math.random() * sym.length)];
    h.style.left = (28 + Math.random() * 44) + '%'; h.style.top = (30 + Math.random() * 30) + '%';
    h.style.animationDelay = (i * .08) + 's';
    heartsBox.appendChild(h); setTimeout(() => h.remove(), 1700);
  }
}

document.getElementById('dogSvg').addEventListener('click', () => { if (typeof away !== 'undefined' && away) return;
  bark(); hearts();
  blushes.forEach(b => b.setAttribute('opacity', '.85'));
  tail.classList.add('fast'); dog.classList.add('flop');
  if (!talking) {
    setMouth(.7);
    const r = ['Hau! Ale przyjemnie! 🥰', 'Mrrr… podrap za uszkiem! 🐾', 'Hau hau! Dziękuję! 💖', 'Jeszcze trochę! Uwielbiam to! ✨'];
    say(r[Math.floor(Math.random() * r.length)]);
  }
  clearTimeout(petTimer);
  petTimer = setTimeout(() => {
    blushes.forEach(b => b.setAttribute('opacity', '.35'));
    if (!talking) { tail.classList.remove('fast'); dog.classList.remove('flop'); setMouth(0); }
  }, 1600);
});

// --- speech ---
const txt = document.getElementById('txt'), talkBtn = document.getElementById('talk');
const pitch = document.getElementById('pitch'), rate = document.getElementById('rate');
pitch.oninput = () => { document.getElementById('pv').textContent = (+pitch.value).toFixed(2); try { localStorage.setItem('ksenia-pitch', pitch.value); } catch {} };
rate.oninput = () => { document.getElementById('rv').textContent = (+rate.value).toFixed(2) + 'x'; try { localStorage.setItem('ksenia-rate', rate.value); } catch {} };
try {
  const sp = localStorage.getItem('ksenia-pitch'), sr = localStorage.getItem('ksenia-rate');
  if (sp) { pitch.value = sp; pitch.oninput(); }
  if (sr) { rate.value = sr; rate.oninput(); }
} catch {}

const serverVoice = { voice: '' };   // voice, pitch and rate saved on the server (from /api/status)
function applyServerVoice(s) {
  if (document.getElementById('sheet')?.classList.contains('on')) return;   // the parent is changing it right now
  if (s.wysokosc) { pitch.value = s.wysokosc; pitch.oninput(); }
  if (s.szybkosc) { rate.value = s.szybkosc; rate.oninput(); }
  if (s.glos && s.glos !== serverVoice.voice) { serverVoice.voice = s.glos; store.set('ksenia-voice', s.glos); buildVoiceList(); }
}

const synth = window.speechSynthesis;
const status = document.getElementById('status');
function showStatus(m) { status.textContent = m; status.style.display = m ? 'block' : 'none'; }
if (!synth) showStatus('Ta przeglądarka nie ma syntezy mowy – otwórz stronę w Chrome. Animacja działa.');

// ===== VOICES: from the tablet and from the server (cloud) =====
let tabVoices = [], cloudVoices = [], cloudDefault = '';
const voiceSel = document.getElementById('voiceSel'), allBox = document.getElementById('allVoices');
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} }
};
allBox.checked = store.get('ksenia-all') === '1';

function plTablet() { return tabVoices.filter(v => v.lang?.toLowerCase().startsWith('pl')); }
function tabletVoice(uri) { return tabVoices.find(v => v.voiceURI === uri) || plTablet()[0] || null; }

function buildVoiceList() {
  const pl = plTablet();
  const shownTab = allBox.checked || !pl.length ? [...pl, ...tabVoices.filter(v => !pl.includes(v))] : pl;
  voiceSel.innerHTML = '';
  if (cloudVoices.length) {
    const g = document.createElement('optgroup'); g.label = '☁️ Głosy z serwera';
    cloudVoices.forEach(v => { const o = new Option(v.name, 'cloud:' + v.id); g.appendChild(o); });
    voiceSel.appendChild(g);
  }
  if (shownTab.length) {
    const g = document.createElement('optgroup'); g.label = '📱 Głosy tabletu';
    shownTab.forEach(v => g.appendChild(new Option(`${v.name} (${v.lang})`, 'tab:' + v.voiceURI)));
    voiceSel.appendChild(g);
  }
  if (!voiceSel.options.length) { voiceSel.appendChild(new Option('Ładowanie głosów…', '')); return; }
  let saved = serverVoice.voice || store.get('ksenia-voice') || '';   // the server's voice takes precedence
  if (saved && !saved.includes(':')) saved = 'tab:' + saved;       // saved by an older version
  const values = [...voiceSel.options].map(o => o.value);
  voiceSel.value = values.includes(saved) ? saved
    : (cloudDefault && values.includes('cloud:' + cloudDefault)) ? 'cloud:' + cloudDefault
    : values.find(v => v.startsWith('cloud:'))
    || values.find(v => v.startsWith('tab:') && tabletVoice(v.slice(4))?.name?.includes('Google'))
    || values[0];
  if (!pl.length && !cloudVoices.length && tabVoices.length)
    showStatus('Brak polskiego głosu: Ustawienia → Zamiana tekstu na mowę → Google, język polski.');
}

function loadVoices() {
  if (synth) tabVoices = synth.getVoices();
  buildVoiceList();
}

async function loadCloudVoices() {
  if (!location.protocol.startsWith('http')) return;      // page opened as a file – no server
  try {
    const r = await fetch('/api/voices', { cache: 'no-store' });
    if (!r.ok) return;
    const d = await r.json();
    cloudVoices = d.voices || []; cloudDefault = d.domyslny || '';
    buildVoiceList();
  } catch { /* no server – the tablet voices remain */ }
}

voiceSel.onchange = () => {
  store.set('ksenia-voice', voiceSel.value);
  serverVoice.voice = voiceSel.value;
  saveVoiceToServer();
  speak('Cześć! Tak teraz brzmię. Podoba ci się?');
};
pitch.addEventListener('change', () => saveVoiceToServer());
rate.addEventListener('change', () => saveVoiceToServer());

// saving the voice on the server (tablet settings are behind the PIN, so there is a parent token)
let voiceSaveTimer = null;
function saveVoiceToServer() {
  clearTimeout(voiceSaveTimer);
  voiceSaveTimer = setTimeout(async () => {
    let token = '';
    try { token = sessionStorage.getItem('ksenia-token') || ''; } catch {}
    if (!token || !location.protocol.startsWith('http')) return;
    try {
      const r = await fetch('/api/settings', { method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Token': token },
        body: JSON.stringify({ glos_tabletu: voiceSel.value, glos_wysokosc: +pitch.value, glos_szybkosc: +rate.value }) });
      if (r.ok) showStatus('');
      else if (r.status === 403) showStatus('Głos zapisany tylko na tym urządzeniu – wejdź jeszcze raz przez ⚙️ i PIN, żeby zapisać na komputerze.');
    } catch {}
  }, 400);
}
allBox.onchange = () => { store.set('ksenia-all', allBox.checked ? '1' : '0'); buildVoiceList(); };
document.getElementById('testVoice').onclick = () => speak('Hau! Cześć, jestem Ksenia. Tak brzmi mój głos!');
loadVoices(); if (synth) synth.onvoiceschanged = loadVoices;
[500, 1500, 3000].forEach(ms => setTimeout(() => { if (!tabVoices.length) loadVoices(); }, ms));
loadCloudVoices();

const origStart = startTalking, origStop = stopTalking;
startTalking = () => { origStart(); talkBtn.textContent = '⏹️ Zatrzymaj'; };
stopTalking = () => { origStop(); talkBtn.textContent = talkLabel(); };
function talkLabel() { return ai.on ? '🐶 Zapytaj!' : '🗣️ Powiedz to!'; }
const ai = { on: false };   // whether the server has a Claude key (filled in from /api/status)

// ----- playing the server voice, the mouth follows the loudness -----
let audioCtx = null, cloudSrc = null, rafId = null, loading = 0;
function unlockAudio() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return;
  audioCtx = audioCtx || new AC();
  if (audioCtx.state === 'suspended') audioCtx.resume();
}
function stopCloud() {
  if (cloudSrc) { const s = cloudSrc; cloudSrc = null; try { s.stop(); } catch {} }
  cancelAnimationFrame(rafId);
}
async function speakCloud(text, id) {
  const my = ++loading;
  talkBtn.textContent = '⏳ Chwileczkę…';
  const r = await fetch('/api/tts', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tekst: text, glos: id, wysokosc: +pitch.value, szybkosc: +rate.value })
  });
  if (!r.ok) {
    let m = 'Serwer nie dał głosu';
    try { m = (await r.json()).error || m; } catch {}
    throw new Error(m);
  }
  const buf = await r.arrayBuffer();
  if (my !== loading) return;                        // something else was clicked in the meantime
  if (!audioCtx) throw new Error('Przeglądarka nie odtwarza dźwięku');
  const audio = await audioCtx.decodeAudioData(buf);
  stopCloud(); if (synth) synth.cancel();
  const src = audioCtx.createBufferSource(); src.buffer = audio;
  const an = audioCtx.createAnalyser(); an.fftSize = 1024;
  src.connect(an); an.connect(audioCtx.destination);
  const data = new Uint8Array(an.fftSize);
  startTalking(); clearInterval(timer);              // the loudness now drives the mouth
  let level = 0;
  const loop = () => {
    an.getByteTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i++) { const v = (data[i] - 128) / 128; sum += v * v; }
    const target = Math.min(1, Math.sqrt(sum / data.length) * 5);
    level += (target - level) * 0.5;
    setMouth(level < 0.06 ? 0 : level);
    rafId = requestAnimationFrame(loop);
  };
  loop();
  src.onended = () => { if (cloudSrc === src) { cloudSrc = null; cancelAnimationFrame(rafId); stopTalking(); } };
  cloudSrc = src; src.start();
  showStatus('');
}

// ----- tablet voice -----
function speakTablet(text, voice) {
  const fallback = Math.max(1500, text.length * 70);
  if (!synth) { startTalking(); setTimeout(stopTalking, fallback); return; }
  synth.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = voice ? voice.lang : 'pl-PL'; if (voice) u.voice = voice;
  u.pitch = +pitch.value; u.rate = +rate.value;
  let started = false;
  u.onstart = () => { started = true; startTalking(); };
  u.onend = stopTalking;
  u.onerror = () => stopTalking();
  synth.speak(u);
  setTimeout(() => {
    if (!started) {
      showStatus(voice ? 'Głos nie wystartował – sprawdź głośność albo wybierz inny głos.'
        : 'Brak polskiego głosu: Ustawienia → Zamiana tekstu na mowę → Google, język polski.');
      startTalking(); setTimeout(stopTalking, fallback);
    }
  }, 1500);
}

function speak(text) {
  if ((talking || cloudSrc) && text == null) {
    if (synth) synth.cancel(); stopCloud(); loading++; stopTalking(); return;
  }
  text = (text ?? txt.value).trim();
  if (!text) { say('Wpisz najpierw jakieś słówko! 🐾'); txt.focus(); return; }
  say(text);
  const sel = voiceSel.value || '';
  if (sel.startsWith('cloud:')) {
    unlockAudio();                                   // must happen right after the click
    speakCloud(text, sel.slice(6)).catch(e => {
      talkBtn.textContent = talkLabel();
      showStatus(e.message + ' – mówię głosem tabletu.');
      speakTablet(text, tabletVoice(''));
    });
    return;
  }
  stopCloud();
  showStatus('');
  speakTablet(text, tabletVoice(sel.slice(4)));
}

document.querySelectorAll('.quick button').forEach(b => b.onclick = () => { txt.value = b.dataset.p; speak(b.dataset.p); });

// ===== CHAT WITH CLAUDE: emotions, games, bones, limits =====
const svgEl = document.getElementById('dogSvg');
const jumper = document.getElementById('jumper');
const bonesEl = document.getElementById('bones');
const gamesBox = document.getElementById('gamesBox');
const newChat = document.getElementById('newChat');
const MOODS = ['think', 'wow', 'sad', 'sleep', 'listen'];
let moodTimer = null, busy = false, available = true, listenAfter = false;

function setMood(m) {               // m: think | wow | sad | sleep | '' (neutral)
  MOODS.forEach(c => svgEl.classList.toggle(c, c === m));
}

function showEmotion(e) {
  clearTimeout(moodTimer);
  setMood('');
  if (e === 'radosc' || e === 'duma') {
    jumper.classList.remove('joy'); void jumper.getBBox(); jumper.classList.add('joy');
    setTimeout(() => jumper.classList.remove('joy'), 1400);
    if (e === 'duma') hearts();
  } else if (e === 'zdziwienie') setMood('wow');
  else if (e === 'smutek') setMood('sad');
  else if (e === 'zamyslenie') setMood('think');
  if (e !== 'radosc' && e !== 'duma' && e !== 'spokoj') moodTimer = setTimeout(() => setMood(''), 6000);
}

function setBones(n, bump) {
  bonesEl.style.display = ai.on ? '' : 'none';
  bonesEl.textContent = '🦴 ' + (n || 0);
  if (bump) { bonesEl.classList.remove('bump'); void bonesEl.offsetWidth; bonesEl.classList.add('bump'); }
}

// --- walk: during a break Ksenia leaves the screen, after it she comes back ---
const walker = document.getElementById('walker'), stageEl = document.querySelector('.stage');
let away = false, walkTimer = null;
const WALK_PHRASES = ['Idę na spacerek i siku! Zaraz wracam! 🐾', 'Hau! Muszę na chwilkę wyjść na trawkę. Pa pa! 🌳',
                'Czas na spacer! Rozprostuję łapki i wracam! 🐶'];

function goAway(s, instant) {
  away = true; clearTimeout(walkTimer);
  if (mic.on) micCancel();
  document.getElementById('backAt').textContent = s.back_at ? 'Wracam o ' + s.back_at + ' 🦴' : 'Ksenia jest na spacerze';
  walker.classList.remove('back', 'leave', 'gone');
  setMood('');
  if (instant) { walker.classList.add('gone'); stageEl.classList.add('away'); say(s.message || 'Jestem na spacerku!'); return; }
  const phrase = WALK_PHRASES[Math.floor(Math.random() * WALK_PHRASES.length)];
  speak(phrase);                                  // says goodbye aloud, then leaves
  setTimeout(() => {
    svgEl.classList.add('walking'); tail.classList.add('fast');
    void walker.getBBox(); walker.classList.add('leave');
    walkTimer = setTimeout(() => {
      walker.classList.remove('leave'); walker.classList.add('gone');
      svgEl.classList.remove('walking'); tail.classList.remove('fast');
      stageEl.classList.add('away');
      say(s.message || 'Jestem na spacerku!');
    }, 4300);
  }, 1800);
}

function comeBack() {
  away = false; clearTimeout(walkTimer);
  stageEl.classList.remove('away');
  walker.classList.remove('gone', 'leave');
  svgEl.classList.add('walking'); tail.classList.add('fast');
  void walker.getBBox(); walker.classList.add('back');
  say('Hau! Już wracam! 🐾');
  walkTimer = setTimeout(() => {
    walker.classList.remove('back'); svgEl.classList.remove('walking'); tail.classList.remove('fast');
    showEmotion('radosc'); hearts();
    speak('Hau! Wróciłam ze spaceru! Pobawimy się?');
  }, 3700);
}

function setAvailable(s) {
  available = !!s.available;
  document.querySelectorAll('.games button').forEach(b => b.disabled = !available || busy);
  shopBtn.disabled = !available;
  if (!available) shopModal.classList.remove('on');
  talkBtn.disabled = ai.on && !available;
  const onWalk = s.reason === 'przerwa' || s.reason === 'pauza';
  if (!available && onWalk) {
    if (!away) goAway(s, !ai.on || walkFirst);    // page opened during a break – already „on a walk”
    else document.getElementById('backAt').textContent = s.back_at ? 'Wracam o ' + s.back_at + ' 🦴' : 'Ksenia jest na spacerze';
  } else if (!available) {
    if (!talking && !busy) { say(s.message || 'Teraz odpoczywam. Hau!'); }
    setMood('sleep');
  } else if (away && 'reason' in s) {
    comeBack();
  } else if (svgEl.classList.contains('sleep')) {
    setMood(''); say('Hau! Już jestem! Pobawimy się? 🐶');
  }
  walkFirst = false;
}
let walkFirst = true;

// --- computer connection icon (top right corner) ---
const netEl = document.getElementById('net');
let online = null;
function setOnline(ok) {
  if (ok === online) return;
  online = ok;
  netEl.classList.toggle('off', !ok);
  netEl.querySelector('.ok').style.display = ok ? '' : 'none';
  const t = ok ? 'Połączono z komputerem' : 'Brak połączenia z komputerem';
  netEl.title = t; netEl.setAttribute('aria-label', t);
  if (!ok && !talking) say('Hau! Nie słyszę komputera. Sprawdź, czy jest włączony i czy działa Wi-Fi. 🐾');
}
async function pingServer() {
  if (!location.protocol.startsWith('http')) { setOnline(false); return; }
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 5000);
  try {
    const r = await fetch('/api/status', { cache: 'no-store', signal: ctl.signal });
    const wasOff = online === false;
    setOnline(r.ok);
    if (r.ok && wasOff) {                           // when the connection returns, refresh Ksenia's state
      if (!talking && !busy) say('Hau! Komputer znów odpowiada. Możemy się bawić! 🐶');
      loadStatus();
    }
  } catch { setOnline(false); }
  finally { clearTimeout(t); }
}
setInterval(() => { if (!document.hidden) pingServer(); }, 15000);
window.addEventListener('offline', () => setOnline(false));
window.addEventListener('online', pingServer);

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? { cache: 'no-store' }
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch { setOnline(false); throw new Error('Brak połączenia z komputerem.'); }
  setOnline(true);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || ('Błąd serwera ' + r.status));
  return d;
}

async function ask(text, mode, photo) {
  if (busy) return;
  text = (text || '').trim();
  if (!text && !mode && !photo) { say('Napisz albo powiedz, o co chcesz zapytać! 🐾'); txt.focus(); return; }
  unlockAudio();                                     // audio must be unlocked right after the touch
  if (synth) synth.cancel(); stopCloud();
  busy = true; setAvailable({ available: available });
  talkBtn.textContent = '💭 Myślę…'; talkBtn.disabled = true;
  bubble.innerHTML = '<span class="dots">Hmm, myślę</span>';
  setMood('think');
  txt.value = '';
  try {
    const body = { tekst: text, tryb: mode || askMode || 'rozmowa' };
    if (photo) body.zdjecie = photo;
    const d = await api('/api/chat', body);
    setMood('');
    if (d.unavailable) { setAvailable(d.availability); if (!away) speak(d.tekst); return; }
    showEmotion(d.emocja);
    if (d.kosteczka) setBones(d.bones_balance, true);
    listenAfter = !!d.czeka_na_odpowiedz;           // live conversation: after the reply listen to the child
    speak(d.tekst);
    if (d.availability) setAvailable(d.availability);
  } catch (e) {
    setMood('sad');
    say('Ojej, coś mi nie wyszło. Spróbuj jeszcze raz! 🐾');
    showStatus(e.message);
    setTimeout(() => setMood(''), 4000);
  } finally {
    busy = false; talkBtn.disabled = ai.on && !available;
    if (!talking) talkBtn.textContent = talkLabel();
    document.querySelectorAll('.games button').forEach(b => b.disabled = !available);
  }
}

function onTalk() {
  if (talking || cloudSrc) { listenAfter = false; speak(); return; }     // a second click stops the speaking
  if (ai.on) ask(txt.value); else speak();
}
talkBtn.onclick = onTalk;
txt.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); onTalk(); } });
const clearBtn = document.getElementById('clearTxt');
clearBtn.addEventListener('mousedown', e => e.preventDefault());   // keeps the focus, so the tablet keyboard stays as it was
clearBtn.onclick = () => {
  txt.value = '';
  if (mic.check && !busy && !talking) say('Wyczyszczone! Powiedz albo napisz to jeszcze raz. 🐾');
};
// --- "Ask AI": the child asks real questions; answers are factual (mode 'pytanie' on the server) ---
const ASK_MODE = 'pytanie';
const askChip = document.getElementById('askChip');
let askMode = null;
const defaultPlaceholder = txt.placeholder;
function setAskMode(on) {
  askMode = on ? ASK_MODE : null;
  askChip.style.display = on ? '' : 'none';
  txt.placeholder = on ? 'Zadaj pytanie, np. dlaczego liście żółkną?' : defaultPlaceholder;
}
function startQuestions() {
  if (busy || !available) return;
  unlockAudio();
  setAskMode(true);
  listenAfter = true; // after the prompt the microphone listens by itself
  speak('O co chcesz zapytać? Powiedz albo napisz.');
}
document.getElementById('askOff').onclick = () => {
  setAskMode(false);
  say('Dobrze. W co się pobawimy? 🐶');
};
document.querySelectorAll('.games button').forEach(
  b =>
    (b.onclick = () => {
      if (b.dataset.mode === ASK_MODE) {
        startQuestions();
        return;
      }
      setAskMode(false);
      ask('', b.dataset.mode);
    }),
);
newChat.onclick = async () => {
  setAskMode(false);
  try { await api('/api/new_conversation', {}); } catch {}
  say('Hau! Zaczynamy od nowa. O czym pogadamy? 🐶');
};

async function loadStatus() {
  if (!location.protocol.startsWith('http')) return;
  try {
    const s = await api('/api/status');
    const was = ai.on;
    ai.on = !!s.chat;
    gamesBox.style.display = newChat.style.display = ai.on ? '' : 'none';
    document.getElementById('bigRow').style.display = ai.on ? 'flex' : 'none';
    mic.mode = s.stt || 'przegladarka'; mic.azure = !!s.stt_azure; mic.live = !!s.zywa_rozmowa;
    mic.check = !!s.sprawdz_przed_wyslaniem;
    aiNudge = !!s.zagadywanie; serverHasPin = !!s.pin;
    applyServerVoice(s);
    document.getElementById('quickBox').style.display = ai.on ? 'none' : '';
    if (ai.on && !was) {
      txt.placeholder = defaultPlaceholder;
      document.getElementById('intro').textContent = 'Zapytaj mnie o coś albo wybierz zabawę. Dotknij mnie, żeby pogłaskać!';
      say('Hau! Cześć! O czym dziś pogadamy? 🐶');
    }
    if (!talking) talkBtn.textContent = talkLabel();
    setBones(s.bones_balance);
    if (s.wardrobe_worn) wearItems(s.wardrobe_worn);
    setAvailable(s);
  } catch { /* no server – only repeating works */ }
}

// ===== TALKING TO KSENIA: „Przytrzymaj i mów” and live conversation =====
const micBtn = document.getElementById('mic');
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const mic = { mode: 'przegladarka', azure: false, live: true, check: false, on: false, auto: false, text: '',
              rec: null, rc: null, stream: null, chunks: [], rate: 48000, started: 0, timer: null };
const MIC_LABEL = '🎤 Przytrzymaj i mów';
const BYE = /^\s*(pa+|pa pa|papa|do widzenia|dobranoc|koniec|na razie)(?=[\s,.!?]|$)|pa,?\s+ksenio/i;

function sttKind() {
  if (mic.mode === 'azure' && mic.azure) return 'azure';
  if (SR) return 'web';
  return mic.azure ? 'azure' : null;
}

function micProblem() {
  if (!window.isSecureContext) return 'Mikrofon działa tylko przez bezpieczne połączenie (https). Poproś rodzica o włączenie HTTPS.';
  if (!sttKind()) return 'Ten tablet nie rozpoznaje mowy. Rodzic może włączyć rozpoznawanie Azure w ustawieniach.';
  return '';
}

function micUi(on) {
  mic.on = on;
  micBtn.classList.toggle('on', on);
  micBtn.textContent = on ? (mic.auto ? '👂 Słucham… powiedz coś!' : '👂 Słucham… puść, gdy skończysz') : MIC_LABEL;
  if (on) { clearTimeout(moodTimer); setMood('listen'); }
  else if (svgEl.classList.contains('listen')) setMood('');
}

async function micStart(auto) {
  if (mic.on || busy || !available) return;
  const p = micProblem();
  if (p) { if (!auto) { say('Hau! Nie słyszę cię… 🙉'); showStatus(p); } return; }
  if (synth) synth.cancel(); stopCloud(); if (talking) stopTalking();
  mic.auto = auto; mic.text = ''; mic.started = Date.now();
  micUi(true);
  say(auto ? 'Słucham cię! 👂' : 'Słucham… 👂');
  try {
    if (sttKind() === 'web') webStart(); else await azureStart();
  } catch (e) {
    micUi(false);
    say('Hau! Nie słyszę cię… 🙉');
    showStatus(e.name === 'NotAllowedError' ? 'Zezwól Chrome na używanie mikrofonu (ikonka kłódki przy adresie).' : 'Mikrofon: ' + e.message);
  }
}

function micStop() {
  if (!mic.on) return;
  if (!mic.auto && Date.now() - mic.started < 400) {          // just a tap – give a hint
    micCancel(); say('Przytrzymaj przycisk i mów, a potem puść! 🎤'); return;
  }
  if (mic.rec) { try { mic.rec.stop(); } catch {} }        // the result arrives in onend
  else if (mic.rc) azureFinish();
}

function micCancel() {
  if (mic.rec) { const r = mic.rec; mic.rec = null; r.onend = null; try { r.abort(); } catch {} }
  azureClose();
  micUi(false);
}

function micDone(text) {
  micUi(false);
  text = (text || '').trim();
  if (!text) { if (!mic.auto) say('Nic nie usłyszałam. Spróbuj jeszcze raz! 🐾'); else say('Hau! Jak zechcesz pogadać, przytrzymaj mikrofon. 🐶'); return; }
  if (BYE.test(text)) { listenAfter = false; say(text); setTimeout(() => speak('Pa pa! Hau! Do zobaczenia! 🐾'), 300); return; }
  if (mic.check) {                      // the child reads the words, fixes mistakes and sends them
    txt.value = (txt.value.trim() + ' ' + text).trim();
    say('✏️ Sprawdź, co napisałam. Popraw błędy i naciśnij „Zapytaj!”.');
    txt.focus();
    return;
  }
  showStatus('');
  ask(text);
}

// --- recognition in Chrome (Web Speech API) ---
function webStart() {
  const r = new SR();
  r.lang = 'pl-PL'; r.interimResults = true; r.maxAlternatives = 1;
  r.continuous = !mic.auto;            // while held, listens until the button is released
  let finals = '';
  r.onresult = e => {
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) finals += e.results[i][0].transcript + ' ';
      else interim += e.results[i][0].transcript;
    }
    mic.text = finals;
    const shown = (finals + interim).trim();
    if (shown) say('👂 ' + shown);
  };
  r.onerror = e => {
    if (e.error === 'not-allowed') showStatus('Zezwól Chrome na używanie mikrofonu (ikonka kłódki przy adresie).');
    else if ((e.error === 'network' || e.error === 'service-not-allowed' || e.error === 'language-not-supported') && mic.azure) {
      mic.mode = 'azure';              // Google recognition does not work – next time through the server
      showStatus('Rozpoznawanie mowy w Chrome nie działa, przełączam na Azure. Przytrzymaj mikrofon jeszcze raz.');
    } else if (e.error !== 'no-speech' && e.error !== 'aborted') showStatus('Mikrofon: ' + e.error);
  };
  r.onend = () => { mic.rec = null; micDone(mic.text); };
  mic.rec = r;
  r.start();
  if (mic.auto) mic.timer = setTimeout(() => { if (mic.rec === r) { try { r.stop(); } catch {} } }, 9000);
}

// --- recording for Azure (through the server): PCM → WAV 16 kHz ---
async function azureStart() {
  mic.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  const AC = window.AudioContext || window.webkitAudioContext;
  const ctx = new AC(); mic.rc = ctx; mic.rate = ctx.sampleRate; mic.chunks = [];
  const src = ctx.createMediaStreamSource(mic.stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  let heard = false, quietSince = Date.now();
  proc.onaudioprocess = e => {
    const d = e.inputBuffer.getChannelData(0);
    mic.chunks.push(new Float32Array(d));
    let s = 0; for (let i = 0; i < d.length; i += 4) s += d[i] * d[i];
    const loud = Math.sqrt(s / (d.length / 4)) > 0.02;
    if (loud) { heard = true; quietSince = Date.now(); }
    const t = Date.now() - mic.started;
    if (t > 25000) azureFinish();                                  // at most 25 seconds
    else if (mic.auto && ((heard && Date.now() - quietSince > 1300) || (!heard && t > 8000))) azureFinish();
  };
  src.connect(proc); proc.connect(ctx.destination);
}

function azureClose() {
  if (mic.stream) { mic.stream.getTracks().forEach(t => t.stop()); mic.stream = null; }
  if (mic.rc) { const c = mic.rc; mic.rc = null; c.close().catch(() => {}); }
}

async function azureFinish() {
  if (!mic.rc) return;
  const chunks = mic.chunks, rate = mic.rate;
  mic.chunks = [];
  azureClose();
  micBtn.textContent = '💭 Rozpoznaję…';
  const total = chunks.reduce((a, c) => a + c.length, 0);
  if (total < rate * 0.3) { micDone(''); return; }
  try {
    const r = await fetch('/api/stt', { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: wav16k(chunks, rate) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || 'Błąd ' + r.status);
    micDone(d.tekst);
  } catch (e) { micUi(false); say('Hau! Nie zrozumiałam… 🙉'); showStatus(e.message); }
}

function wav16k(chunks, rate) {
  const len = chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(len);
  let o = 0; chunks.forEach(c => { all.set(c, o); o += c.length; });
  const ratio = rate / 16000, n = Math.floor(len / ratio);
  const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
  const w = (p, s) => { for (let i = 0; i < s.length; i++) v.setUint8(p + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, 'data'); v.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    const a = Math.floor(i * ratio), b = Math.min(len, Math.floor((i + 1) * ratio));
    let sum = 0; for (let j = a; j < b; j++) sum += all[j];
    const x = Math.max(-1, Math.min(1, sum / Math.max(1, b - a)));
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return new Blob([buf], { type: 'audio/wav' });
}

micBtn.addEventListener('pointerdown', e => { e.preventDefault(); unlockAudio(); listenAfter = false;
  if (mic.on && mic.auto) { clearTimeout(mic.timer); micCancel(); }
  micBtn.setPointerCapture?.(e.pointerId); micStart(false); });
['pointerup', 'pointercancel'].forEach(ev => micBtn.addEventListener(ev, () => { if (!mic.auto) micStop(); }));
micBtn.addEventListener('contextmenu', e => e.preventDefault());

// ===== PHOTO: tablet camera → shrinking → Claude =====
const photoBtn = document.getElementById('photo'), photoInput = document.getElementById('photoInput');
const photoPrev = document.getElementById('photoPrev');
photoBtn.onclick = () => {
  if (busy || !available) { say('Hau! Teraz nie mogę oglądać zdjęć. 🐾'); return; }
  unlockAudio(); listenAfter = false;
  if (mic.on) micCancel();
  photoInput.value = ''; photoInput.click();
};
photoInput.onchange = async () => {
  const f = photoInput.files?.[0];
  if (!f) return;
  try {
    say('Ojej, pokaż! 📷');
    const jpg = await shrinkPhoto(f, 1024, 0.8);
    photoPrev.src = jpg; photoPrev.style.display = '';
    const question = txt.value.trim();            // a question about the photo can also be typed first
    await ask(question || 'Co to jest?', 'zdjecie', jpg.split(',')[1]);
  } catch (e) { say('Hau! Nie udało się wczytać zdjęcia. 🙉'); showStatus(e.message); }
  setTimeout(() => { photoPrev.style.display = 'none'; }, 20000);
};

// shrinks the photo to at most `max` pixels on the longer side (JPEG), returns a data URL
async function shrinkPhoto(file, max, quality) {
  let img;
  try { img = await createImageBitmap(file, { imageOrientation: 'from-image' }); }
  catch {
    img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i);
      i.onerror = () => bad(new Error('To nie jest zdjęcie')); i.src = URL.createObjectURL(file); });
  }
  const w = img.width, h = img.height, scale = Math.min(1, max / Math.max(w, h));
  const c = document.createElement('canvas');
  c.width = Math.round(w * scale); c.height = Math.round(h * scale);
  const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height);
  g.drawImage(img, 0, 0, c.width, c.height);
  if (img.close) img.close();
  return c.toDataURL('image/jpeg', quality);
}

// after Ksenia finishes speaking: if she asked a question, she listens for the answer by herself
const stopTalkingBase = stopTalking;
stopTalking = () => {
  stopTalkingBase();
  if (listenAfter && mic.live && ai.on && available && !busy && !micProblem()) {
    listenAfter = false;
    setTimeout(() => { if (!talking && !cloudSrc) micStart(true); }, 450);
  }
};

// ===== BONES: KSENIA'S WARDROBE AND REWARDS FROM THE PARENT =====
// Bones are earned in games (the server keeps a daily limit); here the child spends them.
// The shop is closed during breaks, so it never adds playing time.
const shopModal = document.getElementById('shopModal'), shopBtn = document.getElementById('shopBtn');
const shopErr = document.getElementById('shopErr');
const COLLARS = { obroza_niebieska: 'url(#collarBlueG)', obroza_zielona: 'url(#collarGreenG)' };
const BOUGHT_PHRASES = ['Hau! Nowa rzecz w mojej szafie! Zapracowały na nią dobre odpowiedzi w grach. Jak wyglądam?',
                        'Hau hau! Dziękuję! Te kosteczki są za dobrze rozwiązane zadania. Pasuje mi?'];

function wearItems(ids) {
  document.querySelectorAll('#dogSvg .acc').forEach(el => el.classList.toggle('on', ids.includes(el.id.slice(4))));
  const collar = ids.find(id => COLLARS[id]);
  document.getElementById('collarBand').setAttribute('fill', COLLARS[collar] || 'url(#collarG)');
}

function bonesWord(n) {          // 1 kosteczka, 2–4 kosteczki, 5+ kosteczek (12–14 too)
  if (n === 1) return 'kosteczka';
  const last = n % 10, lastTwo = n % 100;
  return last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14) ? 'kosteczki' : 'kosteczek';
}

function renderShop(d) {
  const left = d.bones_balance || 0;
  setBones(left);
  wearItems(d.wardrobe.filter(i => i.worn).map(i => i.id));
  document.getElementById('shopBalance').textContent = 'Masz ' + left + ' ' + bonesWord(left);
  document.getElementById('shopToday').textContent = 'Dziś zebrane: ' + (d.bones_today || 0) +
    (d.bones_daily_limit ? ' z ' + d.bones_daily_limit : '');
  const wardrobe = document.getElementById('wardrobe');
  wardrobe.innerHTML = '';
  d.wardrobe.forEach(item => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = item.worn ? 'worn' : item.owned ? 'owned' : '';
    const emo = document.createElement('span'); emo.className = 'emo'; emo.textContent = item.emoji;
    const name = document.createElement('span'); name.textContent = item.name;
    const note = document.createElement('small');
    if (item.owned) note.textContent = item.worn ? '✔ Zdejmij' : 'Załóż';
    else if (left >= item.price) note.textContent = 'Kup za ' + item.price + ' 🦴';
    else { note.textContent = item.price + ' 🦴 · brakuje ' + (item.price - left); b.disabled = true; }
    b.append(emo, name, note);
    b.onclick = () => item.owned ? shopCall('/api/shop/wear', { item: item.id, on: !item.worn })
                                 : shopCall('/api/shop/buy', { item: item.id }, BOUGHT_PHRASES[Math.floor(Math.random() * BOUGHT_PHRASES.length)]);
    wardrobe.appendChild(b);
  });
  const tricks = document.getElementById('tricks');
  tricks.innerHTML = '';
  (d.tricks || []).forEach(t => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = t.emoji + ' ' + t.name;
    b.disabled = left < t.price || trickBusy;
    b.onclick = () => doTrick(t.id);
    tricks.appendChild(b);
  });
  const rewards = document.getElementById('rewards');
  rewards.innerHTML = '';
  if (!d.rewards.length) rewards.innerHTML = '<div class="empty">Tu pojawią się nagrody, które dopisze rodzic.</div>';
  d.rewards.forEach(r => {
    const row = document.createElement('div'); row.className = 'reward';
    const name = document.createElement('span'); name.textContent = r.name + ' · ' + r.price + ' 🦴';
    const b = document.createElement('button'); b.type = 'button';
    if (r.pending) { b.textContent = '⏳ Czeka na rodzica'; b.disabled = true; }
    else if (left >= r.price) b.textContent = 'Zamów';
    else { b.textContent = 'Brakuje ' + (r.price - left); b.disabled = true; }
    b.onclick = () => shopCall('/api/shop/order', { reward: r.id },
      'Zamówione! Mama albo tata zobaczą to w swoim panelu. Kosteczki z gier zamieniły się w prawdziwą nagrodę!');
    row.append(name, b);
    rewards.appendChild(row);
  });
}

async function shopCall(path, body, phrase) {
  shopErr.textContent = '';
  try {
    renderShop(await api(path, body));
    if (phrase) { closeModals(); showEmotion('duma'); speak(phrase); }   // let the child see Ksenia
  } catch (e) { shopErr.textContent = e.message; }
}

// tricks: the child gives a bone, Ksenia does the trick (the animation classes are in ksenia.css)
const TRICKS = {
  obrocik: { cls: 'spin', ms: 1600, say: ['Hau! Obrocik za kosteczkę!', 'Kręcę się jak bączek! Hau hau!'] },
  prosi: { cls: 'beg', ms: 2600, say: ['Ładnie proszę na tylnych łapkach! Mniam, kosteczka!', 'Patrz, jak pięknie proszę! Hau!'] },
  lapa: { cls: 'paw', ms: 2200, say: ['Proszę, oto moja łapa! Dziękuję za kosteczkę!', 'Przybij piątkę łapką! Hau!'] },
  taniec: { cls: 'dance', ms: 2600, say: ['Jo jo, Ksenia w rytmie hip-hopu! Hau!', 'Łapki w górę, tańczymy! Hau hau!'] },
};
let trickBusy = false;
async function doTrick(id) {
  const t = TRICKS[id];
  if (!t || trickBusy) return;
  shopErr.textContent = '';
  try {
    renderShop(await api('/api/shop/trick', { trick: id }));
  } catch (e) { shopErr.textContent = e.message; return; }
  closeModals();
  trickBusy = true;
  setMood('');
  svgEl.classList.add('trick', t.cls);
  speak(t.say[Math.floor(Math.random() * t.say.length)]);
  setTimeout(() => { svgEl.classList.remove('trick', t.cls); trickBusy = false; }, t.ms);
}

async function openShop() {
  if (!available) { say('Szafa otworzy się, kiedy wrócę ze spaceru. 🐾'); return; }
  shopErr.textContent = '';
  try { renderShop(await api('/api/shop')); openModal(shopModal); }
  catch (e) { showStatus(e.message); }
}
shopBtn.onclick = openShop;
bonesEl.onclick = openShop;

// ===== TABLET SETTINGS BEHIND THE PIN =====
const pinModal = document.getElementById('pinModal'), sheet = document.getElementById('sheet');
const pinIn = document.getElementById('pinIn'), pinErr = document.getElementById('pinErr');
let serverHasPin = true;
function openModal(m) { m.classList.add('on'); }
function closeModals() { [pinModal, sheet, shopModal].forEach(m => m.classList.remove('on')); }
document.querySelectorAll('.mclose').forEach(b => b.onclick = closeModals);
[pinModal, sheet, shopModal].forEach(m => m.addEventListener('click', e => { if (e.target === m) closeModals(); }));

document.getElementById('gear').onclick = () => {
  pinIn.value = ''; pinErr.textContent = '';
  if (!serverHasPin) {
    pinErr.textContent = 'Rodzic nie ustawił jeszcze PIN-u. Zrobi to w panelu rodzica na komputerze.';
  }
  openModal(pinModal); setTimeout(() => pinIn.focus(), 50);
};
async function checkPin() {
  pinErr.textContent = '';
  try {
    const r = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                           body: JSON.stringify({ pin: pinIn.value.trim() }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { pinErr.textContent = d.error || 'Zły PIN.'; pinIn.value = ''; return; }
    try { sessionStorage.setItem('ksenia-token', d.token); } catch {}   // the parent panel will not ask again
    pinModal.classList.remove('on'); openModal(sheet);
  } catch { pinErr.textContent = 'Brak połączenia z komputerem.'; }
}
document.getElementById('pinOk').onclick = checkPin;
pinIn.addEventListener('keydown', e => { if (e.key === 'Enter') checkPin(); });

// full screen
const fullBtn = document.getElementById('fullBtn');
function goFull() {
  const el = document.documentElement;
  if (!document.fullscreenElement && el.requestFullscreen) el.requestFullscreen({ navigationUI: 'hide' }).catch(() => {});
}
fullBtn.onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); else goFull();
  closeModals();
};
document.addEventListener('fullscreenchange', () => {
  fullBtn.textContent = document.fullscreenElement ? '🗗 Zamknij pełny ekran' : '⛶ Pełny ekran';
});
if (!document.documentElement.requestFullscreen) fullBtn.style.display = 'none';

// installing as an app (PWA)
let installEvt = null;
const installBtn = document.getElementById('installBtn');
window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); installEvt = e; installBtn.style.display = ''; });
installBtn.onclick = async () => { if (!installEvt) return; installEvt.prompt(); await installEvt.userChoice; installEvt = null; installBtn.style.display = 'none'; };
if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').then(() => console.log('Ksenia: service worker OK'), e => console.warn('Ksenia: service worker', e));

// ===== KSENIA STARTS TALKING BY HERSELF =====
// When the child was at the tablet recently and nothing has happened for 2 minutes – Ksenia suggests playing.
// At most once per silence and at most 3 times an hour.
let lastTouch = 0, nudgedAt = 0, nudges = [];
['pointerdown', 'keydown'].forEach(ev => document.addEventListener(ev, () => { lastTouch = Date.now(); }, true));
setInterval(() => {
  const now = Date.now();
  if (!ai.on || !aiNudge || !available || busy || talking || cloudSrc || mic.on || document.hidden) return;
  if (document.querySelector('.modal.on')) return;
  if (!lastTouch || now - lastTouch < 120000 || now - lastTouch > 600000) return;
  if (nudgedAt > lastTouch) return;                        // she has already spoken up in this silence
  nudges = nudges.filter(t => now - t < 3600000);
  if (nudges.length >= 3) return;
  nudges.push(now); nudgedAt = now;
  ask('', 'zagaduje');
}, 15000);
let aiNudge = true;

// every minute: if Ksenia's screen is visible, report presence (counts towards play time)
setInterval(async () => {
  if (!ai.on || document.hidden) return;
  try { setAvailable(await api('/api/presence', {})); } catch {}
}, 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) loadStatus(); });
loadStatus(); pingServer();

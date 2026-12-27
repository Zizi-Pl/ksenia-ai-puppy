const F = ['dostawca_ai','lmstudio_adres','lmstudio_model','openai_klucz','openai_model','anthropic_klucz','model','dodatkowe_instrukcje','kontekst_wiadomosci','nowa_rozmowa_po_min',
           'godzina_od','godzina_do','limit_dzienny','zabawa_max_min','przerwa_min','kosteczki_dziennie','stt',
           'azure_klucz','azure_region','azure_glosy','elevenlabs_klucz','elevenlabs_model','pin_rodzica','port','port_https',
           'glos_wysokosc','glos_szybkosc'];
let loadedVoice = '';
const CHECKS = ['zagadywanie', 'zywa_rozmowa', 'http_dla_tabletu'];
const $ = id => document.getElementById(id);
let token = sessionStorage.getItem('ksenia-token') || '';
// opened from Ksenia's tray icon: token in the # part of the URL (no PIN typing on the parent's computer)
if (location.hash.startsWith('#t=')) {
  token = decodeURIComponent(location.hash.slice(3));
  sessionStorage.setItem('ksenia-token', token);
  history.replaceState(null, '', location.pathname);
}
let firstPin = false;

function msg(t, ok) { const m = $('msg'); m.textContent = t; m.className = t ? (ok ? 'ok' : 'err') : ''; if (ok) setTimeout(() => msg(''), 3000); }
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, body, raw) {
  const opt = { headers: { 'X-Token': token }, cache: 'no-store' };
  if (body !== undefined) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (raw && r.ok) return r;
  const d = await r.json().catch(() => ({}));
  if (r.status === 403 && d.login) { showLogin(d.set_pin); throw new Error(''); }
  if (!r.ok) throw new Error(d.error || 'Błąd ' + r.status);
  return d;
}

// ---------- login ----------
function showLogin(setPin) {
  token = ''; sessionStorage.removeItem('ksenia-token');
  firstPin = !!setPin;
  $('panel').style.display = 'none'; $('logout').style.display = 'none';
  $('loginBox').style.display = 'block';
  $('loginTitle').textContent = firstPin ? 'Ustaw PIN rodzica' : 'PIN rodzica';
  $('loginInfo').textContent = firstPin
    ? 'Pierwsze uruchomienie: wymyśl PIN (4–8 cyfr). Bez niego dziecko nie zmieni ustawień ani nie zobaczy panelu.'
    : 'Wpisz PIN, aby zobaczyć rozmowy i ustawienia.';
  $('pin2').style.display = firstPin ? '' : 'none';
  $('pinGo').textContent = firstPin ? 'Ustaw PIN' : 'Odblokuj';
  $('pin').value = $('pin2').value = ''; $('pin').focus();
}

$('pinGo').onclick = async () => {
  const pin = $('pin').value.trim();
  try {
    if (firstPin) {
      if (pin !== $('pin2').value.trim()) { msg('PIN-y się różnią.'); return; }
      token = (await api('/api/set_pin', { pin })).token;
    } else {
      token = (await api('/api/login', { pin })).token;
    }
    sessionStorage.setItem('ksenia-token', token);
    msg(''); start();
  } catch (e) { if (e.message) msg(e.message); }
};
$('pin').onkeydown = $('pin2').onkeydown = e => { if (e.key === 'Enter') $('pinGo').click(); };
$('logout').onclick = async () => { try { await api('/api/logout', {}); } catch {} showLogin(false); };

// ---------- tabs ----------
document.querySelectorAll('.tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('.tabs button').forEach(x => x.classList.toggle('on', x === b));
  ['conversations', 'usage', 'bones', 'progress', 'settings'].forEach(t => $('tab-' + t).style.display = t === b.dataset.tab ? '' : 'none');
  ({ conversations: loadDays, usage: loadUsage, bones: loadBones, progress: loadProgress, settings: loadSettings })[b.dataset.tab]();
});

// ---------- conversations ----------
const DAY_NAMES = ['niedziela', 'poniedziałek', 'wtorek', 'środa', 'czwartek', 'piątek', 'sobota'];
const MODE_NAMES = { zagadka: 'Zagadka', quiz_ai: 'Quiz o AI', prawda_falsz: 'Prawda czy fałsz', historia: 'Historia',
                     matematyka: 'Matematyka', tabliczka: 'Tabliczka mnożenia', angielski: 'Angielski', rymy: 'Rymy hip-hop',
                     ciekawostki: 'Ciekawostki', zdjecie: 'Zdjęcie', zagaduje: 'Ksenia zagaduje',
                     pytanie: 'Pytanie do AI' };
const EMO = { radosc: '😄', zamyslenie: '🤔', zdziwienie: '😮', duma: '🏆', smutek: '😢', spokoj: '🙂' };

async function loadDays() {
  try {
    const days = await api('/api/days');
    const box = $('days'); box.innerHTML = '';
    if (!days.length) { box.innerHTML = '<div class="empty">Jeszcze nie było rozmów.</div>'; $('chat').innerHTML = ''; return; }
    days.forEach((d, i) => {
      const b = document.createElement('button'); b.className = 'day';
      const dt = new Date(d.dzien + 'T12:00');
      b.innerHTML = esc(d.dzien.slice(8) + '.' + d.dzien.slice(5, 7)) + ' · ' + esc(DAY_NAMES[dt.getDay()]) +
        '<small>' + d.messages + ' wiad.' + (d.photos ? ' · 📷 ' + d.photos : '') + ' · ' + esc(d.from) + '–' + esc(d.to) + '</small>';
      b.onclick = () => { box.querySelectorAll('.day').forEach(x => x.classList.remove('on')); b.classList.add('on'); loadDay(d.dzien); };
      box.appendChild(b);
      if (i === 0) b.click();
    });
  } catch (e) { if (e.message) msg(e.message); }
}

async function loadDay(day) {
  try {
    const messages = await api('/api/conversations?day=' + day);
    const chat = $('chat'); chat.innerHTML = '';
    let session = null;
    messages.forEach(m => {
      if (m.sesja !== session) {
        session = m.sesja;
        const s = document.createElement('div'); s.className = 'sess'; s.textContent = '— rozmowa od ' + m.czas.slice(11, 16) + ' —';
        chat.appendChild(s);
      }
      const cssClass = m.rola === 'dziecko' ? 'c' : m.rola === 'ksenia' ? 'k' : 'n';
      const who = m.rola === 'dziecko' ? 'Dziecko' : m.rola === 'ksenia' ? 'Ksenia' : 'Aplikacja';
      const el = document.createElement('div'); el.className = 'm ' + cssClass;
      const extra = [m.czas.slice(11, 16), MODE_NAMES[m.tryb], m.rola === 'ksenia' && EMO[m.emocja]].filter(Boolean).join(' · ');
      el.innerHTML = '<div class="t">' + esc(who + ' · ' + extra) + '</div>' + esc(m.tekst.replace('[Notatka] ', ''));
      if (m.zdjecie) {
        const img = document.createElement('img');
        img.src = '/api/photo?t=' + encodeURIComponent(token) + '&file=' + encodeURIComponent(m.zdjecie);
        img.alt = 'Zdjęcie pokazane Kseni'; img.loading = 'lazy';
        img.onclick = () => { $('big').querySelector('img').src = img.src; $('big').style.display = 'flex'; };
        el.appendChild(img);
      }
      chat.appendChild(el);
    });
  } catch (e) { if (e.message) msg(e.message); }
}
$('big').onclick = () => $('big').style.display = 'none';

$('export').onclick = async () => {
  try {
    const q = new URLSearchParams();
    if ($('expFrom').value) q.set('from', $('expFrom').value);
    if ($('expTo').value) q.set('to', $('expTo').value);
    const r = await api('/api/export?' + q, undefined, true);
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'ksenia-rozmowy-' + new Date().toISOString().slice(0, 10) + '.html';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    msg('Pobrano plik z rozmowami ✔', true);
  } catch (e) { if (e.message) msg(e.message); }
};

// ---------- usage ----------
const n = x => Number(x || 0).toLocaleString('pl-PL');
function bar(val, max) {
  const p = Math.min(100, max ? val / max * 100 : 0);
  return '<div class="bar"><div class="' + (p > 90 ? 'bad' : p > 70 ? 'warn' : '') + '" style="width:' + p.toFixed(1) + '%"></div></div>';
}
async function loadUsage() {
  try {
    const u = await api('/api/usage');
    const s = u.availability || {};
    const state = s.available ? '✅ dostępna' : s.reason === 'pauza' ? '⏸️ wstrzymana do ' + s.back_at
               : s.reason === 'przerwa' ? '☕ przerwa do ' + s.back_at
               : s.reason === 'godziny' ? '🌙 poza godzinami' : '🔒 limit na dziś';
    $('nowStats').innerHTML =
      '<div class="stat"><span>Ksenia</span><b style="font-size:17px">' + esc(state) + '</b></div>' +
      '<div class="stat"><span>Wiadomości dziś</span><b>' + n(u.messages_today) + (u.limit_dzienny ? ' / ' + n(u.limit_dzienny) : '') + '</b></div>' +
      '<div class="stat"><span>Kosteczki</span><b>🦴 ' + n(u.kosteczki) + '</b></div>' +
      (s.play_left_min != null ? '<div class="stat"><span>Do przerwy</span><b>' + n(s.play_left_min) + ' min</b></div>' : '');
    $('unlock').style.display = (s.reason === 'przerwa' || s.reason === 'pauza') ? '' : 'none';
    const lastError = u.last_error;
    $('lastErr').style.display = lastError ? '' : 'none';
    if (lastError) $('lastErr').textContent = '⚠️ Ostatni błąd rozmowy (' + lastError.time.slice(5, 16) + '): ' + lastError.text;
    $('usageTitle').textContent = 'Ten miesiąc (' + u.miesiac + ')';
    $('usage').innerHTML =
      '<label>Azure – czytanie na głos (darmowe ' + n(u.tts_azure_limit) + ' znaków)</label>' + bar(u.tts_azure_znaki, u.tts_azure_limit) +
      '<div class="hint">' + n(u.tts_azure_znaki) + ' znaków · zostało ' + n(Math.max(0, u.tts_azure_limit - u.tts_azure_znaki)) + '</div>' +
      '<label>Azure – rozpoznawanie mowy (darmowe 5 godzin)</label>' + bar(u.stt_azure_s, u.stt_azure_limit_s) +
      '<div class="hint">' + n(Math.round(u.stt_azure_s / 60)) + ' min</div>' +
      (u.tts_eleven_znaki ? '<label>ElevenLabs</label><div class="hint">' + n(u.tts_eleven_znaki) + ' znaków (limit zależy od Twojego planu)</div>' : '') +
      '<label>Claude</label><div class="stats" style="margin-top:6px">' +
      '<div class="stat"><span>Tokeny wejścia</span><b>' + n(u.claude_we) + '</b></div>' +
      '<div class="stat"><span>Tokeny wyjścia</span><b>' + n(u.claude_wy) + '</b></div>' +
      '<div class="stat"><span>Wejście z pamięci podręcznej (10× taniej)</span><b>' +
        (u.claude_we ? Math.round(100 * (u.claude_cache_odczyt || 0) / u.claude_we) : 0) + '%</b></div>' +
      '<div class="stat"><span>Szacowany koszt</span><b>$' + Number(u.claude_cost_usd).toFixed(u.claude_cost_usd < 1 ? 3 : 2) + '</b></div></div>' +
      '<div class="hint">Koszt wg cennika Anthropic (bez podatku). Dokładny rachunek: console.anthropic.com → Usage.</div>';
    const p = u.previous || [];
    $('prev').innerHTML = p.length ? '<tr><th>Miesiąc</th><th>Azure (znaki)</th><th>Claude (tokeny we / wy)</th></tr>' +
      p.map(r => '<tr><td>' + esc(r.miesiac) + '</td><td>' + n(r.tts_azure) + '</td><td>' + n(r.claude_we) + ' / ' + n(r.claude_wy) + '</td></tr>').join('')
      : '<tr><td class="empty">Brak danych.</td></tr>';
  } catch (e) { if (e.message) msg(e.message); }
}
async function pauseFor(m) {
  if (!m) { msg('Wpisz, na ile minut wstrzymać.'); return; }
  try { const d = await api('/api/pause', { minutes: m }); msg('Ksenia wstrzymana do ' + d.until + ' ✔', true); loadUsage(); }
  catch (e) { if (e.message) msg(e.message); }
}
async function addMinutes(m) {
  if (!m) { msg('Wpisz, ile minut dodać.'); return; }
  try {
    const d = await api('/api/add_minutes', { minutes: m });
    const s = d.availability || {};
    msg(s.available ? 'Dodano ' + m + ' min ✔' + (s.play_left_min != null ? ' Do przerwy: ' + s.play_left_min + ' min.' : '')
                   : 'Dodano minuty, ale Ksenia dalej niedostępna: ' + (s.message || s.reason), s.available);
    loadUsage();
  } catch (e) { if (e.message) msg(e.message); }
}
document.querySelectorAll('.pauseBtn').forEach(b => b.onclick = () => pauseFor(b.dataset.min));
document.querySelectorAll('.addBtn').forEach(b => b.onclick = () => addMinutes(+b.dataset.min));
$('pauseGo').onclick = () => pauseFor(+$('pauseMin').value || 0);
$('addGo').onclick = () => addMinutes(+$('addMin').value || 0);
$('unlock').onclick = async () => { try { await api('/api/unblock', {}); msg('Przerwa zakończona ✔', true); loadUsage(); } catch (e) { if (e.message) msg(e.message); } };

// ---------- settings ----------
async function loadSettings() {
  try {
    const settings = await api('/api/settings');
    const models = await api('/api/models');
    const ms = $('model'); ms.length = 0;
    models.forEach(m => ms.add(new Option(m.name, m.id)));
    if (settings.model && !models.some(m => m.id === settings.model)) ms.add(new Option(settings.model, settings.model));
    F.forEach(k => $(k).value = Array.isArray(settings[k]) ? settings[k].join(', ') : (settings[k] ?? ''));
    showProvider();
    CHECKS.forEach(k => $(k).checked = !!settings[k]);
    const voiceList = await api('/api/voices');
    const sel = $('glos_domyslny'); sel.length = 1;
    voiceList.voices.forEach(v => sel.add(new Option(v.name, v.id)));
    const tab = (settings.glos_tabletu || '').startsWith('cloud:') ? settings.glos_tabletu.slice(6) : '';
    sel.value = tab || settings.glos_domyslny || '';
    loadedVoice = sel.value;
  } catch (e) { if (e.message) msg(e.message); }
}

$('save').onclick = async () => {
  const body = {}; F.forEach(k => body[k] = $(k).value.trim());
  CHECKS.forEach(k => body[k] = $(k).checked);
  body.glos_domyslny = $('glos_domyslny').value;
  if (body.glos_domyslny !== loadedVoice) body.glos_tabletu = body.glos_domyslny ? 'cloud:' + body.glos_domyslny : '';
  try { await api('/api/settings', body); setDirty(false); msg('Zapisano ✔', true); loadSettings(); }
  catch (e) { if (e.message) msg(e.message); }
};
// --- unsaved changes: reminder before leaving ---
let dirty = false;
function setDirty(v) {
  dirty = v;
  $('save').textContent = v ? '💾 Zapisz zmiany (niezapisane!)' : '💾 Zapisz';
  $('save').style.boxShadow = v ? '0 0 0 4px rgba(240,122,32,.35)' : '';
}
$('tab-settings').addEventListener('input', () => setDirty(true));
$('tab-settings').addEventListener('change', () => setDirty(true));
window.addEventListener('beforeunload', e => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
document.querySelectorAll('.tabs button').forEach(b => b.addEventListener('click', e => {
  if (dirty && b.dataset.tab !== 'settings' && !confirm('Masz niezapisane zmiany w ustawieniach. Wyjść bez zapisywania?')) {
    e.stopImmediatePropagation();
  } else if (b.dataset.tab !== 'settings') setDirty(false);
}, true));
// key fields: a click clears the dots so a pasted key is not appended to the mask
document.querySelectorAll('input.secret').forEach(el => {
  el.addEventListener('focus', () => { if (/^•+$/.test(el.value)) { el.dataset.mask = el.value; el.value = ''; } });
  el.addEventListener('blur', () => { if (!el.value && el.dataset.mask) el.value = el.dataset.mask; });
});
function showProvider() {
  const p = $('dostawca_ai').value;
  $('localBox').style.display = p === 'lmstudio' ? '' : 'none';
  $('openaiBox').style.display = p === 'openai' ? '' : 'none';
  $('claudeBox').style.display = p === 'claude' ? '' : 'none';
}
$('checkOpenai').onclick = async () => {
  const om = $('openaiMsg'); om.style.color = ''; om.textContent = 'Sprawdzam…';
  try {
    const d = await api('/api/check_key', { provider: 'openai', key: $('openai_klucz').value.trim(),
                                            model: $('openai_model').value.trim() });
    om.style.color = '#166534'; om.textContent = '✅ ' + d.message;
  } catch (e) { om.style.color = '#be123c'; om.textContent = '❌ ' + (e.message || 'Nie udało się sprawdzić.'); }
};
$('dostawca_ai').addEventListener('change', showProvider);
$('checkLocal').onclick = async () => {
  const lm = $('localMsg'); lm.style.color = ''; lm.textContent = 'Sprawdzam…';
  try {
    const d = await api('/api/check_key', { provider: 'lmstudio', url: $('lmstudio_adres').value.trim(),
                                            model: $('lmstudio_model').value.trim() });
    lm.style.color = '#166534'; lm.textContent = '✅ ' + d.message;
  } catch (e) { lm.style.color = '#be123c'; lm.textContent = '❌ ' + (e.message || 'Nie udało się sprawdzić.'); }
};
$('showKey').onclick = () => $('anthropic_klucz').classList.toggle('show');
$('checkKey').onclick = async () => {
  const km = $('keyMsg'); km.style.color = ''; km.textContent = 'Sprawdzam…';
  try {
    const k = $('anthropic_klucz').value.trim();
    const d = await api('/api/check_key', { key: k, model: $('model').value });
    km.style.color = '#166534'; km.textContent = '✅ ' + d.message;
  } catch (e) { km.style.color = '#be123c'; km.textContent = '❌ ' + (e.message || 'Nie udało się sprawdzić.'); }
};
$('clear').onclick = async () => {
  try { const d = await api('/api/clear_cache', {}); msg('Usunięto nagrań: ' + d.removed, true); }
  catch (e) { if (e.message) msg(e.message); }
};

// ---------- bones: rewards and orders ----------
const PURCHASE_STATUS = { pokazana: '🐕 sztuczka', kupione: '👗 w szafie', czeka: '⏳ czeka', wydana: '✅ wydana', anulowana: '↩️ anulowana (zwrot)' };
function bonesActionButton(label, cls, onclick) {
  const b = document.createElement('button'); b.textContent = label; if (cls) b.className = cls; b.onclick = onclick;
  return b;
}
async function bonesAction(path, body, done) {
  try { await api(path, body); msg(done, true); loadBones(); } catch (e) { if (e.message) msg(e.message); }
}
async function loadBones() {
  try {
    const d = await api('/api/bones');
    $('boneStats').innerHTML =
      '<div class="stat"><span>Do wydania</span><b>🦴 ' + n(d.bones_balance) + '</b></div>' +
      '<div class="stat"><span>Zebrane dziś</span><b>' + n(d.bones_today) + (d.bones_daily_limit ? ' / ' + n(d.bones_daily_limit) : '') + '</b></div>' +
      '<div class="stat"><span>Zebrane razem</span><b>' + n(d.kosteczki) + '</b></div>';
    const pending = d.pending;
    const box = $('pendingOrders'); box.innerHTML = '';
    if (!pending.length) box.innerHTML = '<div class="empty">Nic nie czeka.</div>';
    pending.forEach(p => {
      const row = document.createElement('div'); row.className = 'rrow';
      const t = document.createElement('span'); t.textContent = p.name + ' · ' + p.price + ' 🦴 · ' + p.time.slice(5, 16);
      row.append(t,
        bonesActionButton('✅ Wydana', '', () => bonesAction('/api/orders/hand_over', { id: p.id }, 'Nagroda wydana ✔')),
        bonesActionButton('↩️ Anuluj i oddaj kosteczki', 'alt', () => bonesAction('/api/orders/cancel', { id: p.id }, 'Kosteczki wróciły do dziecka ✔')));
      box.appendChild(row);
    });
    const list = $('rewardList'); list.innerHTML = '';
    if (!d.rewards.length) list.innerHTML = '<div class="empty">Brak nagród. Dodaj pierwszą poniżej.</div>';
    d.rewards.forEach(r => {
      const row = document.createElement('div'); row.className = 'rrow';
      const t = document.createElement('span'); t.textContent = r.name + ' · ' + r.price + ' 🦴';
      row.append(t, bonesActionButton('🗑️ Usuń', 'alt', () => bonesAction('/api/rewards/remove', { id: r.id }, 'Usunięto nagrodę ✔')));
      list.appendChild(row);
    });
    $('purchaseList').innerHTML = d.purchases.length
      ? '<tr><th>Kiedy</th><th>Co</th><th>Cena</th><th>Stan</th></tr>' + d.purchases.map(p =>
          '<tr><td>' + esc(p.time.slice(5, 16)) + '</td><td>' + esc(p.name) + '</td><td>' + n(p.price) + ' 🦴</td><td>' +
          esc(PURCHASE_STATUS[p.status] || p.status) + '</td></tr>').join('')
      : '<tr><td class="empty">Jeszcze nic nie kupiono.</td></tr>';
  } catch (e) { if (e.message) msg(e.message); }
}
$('rewardAdd').onclick = async () => {
  const name = $('rewardName').value.trim(), price = +$('rewardPrice').value || 0;
  try {
    await api('/api/rewards/add', { name, price });
    $('rewardName').value = $('rewardPrice').value = '';
    msg('Dodano nagrodę ✔', true); loadBones();
  } catch (e) { if (e.message) msg(e.message); }
};

// ---------- progress ----------
const GRADES = { dobrze: '✅ dobrze', zle: '❌ źle', brak: '– bez odpowiedzi' };
const topicName = t => MODE_NAMES[t] || 'Inne';
async function loadProgress() {
  try {
    const d = await api('/api/progress');
    $('progressStats').innerHTML = d.topics.length
      ? d.topics.map(t => '<div class="stat"><span>' + esc(topicName(t.topic)) + '</span><b>✅ ' + n(t.good) + ' · ❌ ' + n(t.bad) +
          '</b><span>pytań: ' + n(t.asked) + '</span></div>').join('')
      : '<div class="empty">Jeszcze nic tu nie ma. Pojawi się po pierwszej grze.</div>';
    $('progressRepeat').innerHTML = d.to_repeat.length
      ? d.to_repeat.map(q => '<div class="rrow"><span>' + esc(topicName(q.topic) + ': ' + q.question) + '</span></div>').join('')
      : '<div class="empty">Nic do powtórki.</div>';
    $('progressList').innerHTML = d.entries.length
      ? '<tr><th>Kiedy</th><th>Temat</th><th>Pytanie</th><th>Odpowiedź</th></tr>' + d.entries.map(e =>
          '<tr><td>' + esc(e.time.slice(5, 16)) + '</td><td>' + esc(topicName(e.topic)) + '</td><td>' + esc(e.question) + '</td><td>' +
          esc(GRADES[e.grade] || e.grade) + '</td></tr>').join('')
      : '<tr><td class="empty">Brak pytań.</td></tr>';
    $('progressClear').disabled = !d.entries.length;
  } catch (e) { if (e.message) msg(e.message); }
}
$('progressClear').onclick = async () => {
  if (!confirm('Wyczyścić cały dziennik postępów? Tego nie da się cofnąć.')) return;
  try { await api('/api/progress/clear', {}); msg('Wyczyszczono postępy ✔', true); loadProgress(); }
  catch (e) { if (e.message) msg(e.message); }
};

// ---------- start ----------
function start() {
  $('loginBox').style.display = 'none'; $('panel').style.display = 'block'; $('logout').style.display = '';
  document.querySelector('.tabs button.on').click();
}
(async () => {
  if (token) { start(); return; }
  try { const s = await (await fetch('/api/status', { cache: 'no-store' })).json(); showLogin(!s.pin); }
  catch { showLogin(false); }
})();

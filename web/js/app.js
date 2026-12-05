/* Coin Checkup frontend. All verdicts, scores and thresholds come from the API. */
(() => {
'use strict';

/* ---------- constants & helpers ---------- */
const COLORS = { 'Healthy': '#3E7B5E', 'Declining': '#C87D28', 'At risk': '#A8384B' };
const LABELS = { 'Healthy': 'Healthy', 'Declining': 'Declining (Watching)', 'At risk': 'At risk' };
const ICONS = { 'Healthy': '●', 'Declining': '◐', 'At risk': '▲' };
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const statusColor = s => COLORS[s] || '#54374D';
const statusLabel = s => LABELS[s] || s || 'Unknown';
const badge = s => `<span class="badge s-${esc(String(s).replace(/\s/g, ''))}">${ICONS[s] || '●'} ${esc(statusLabel(s))}</span>`;
const prettyKey = k => String(k).replace(/_/g, ' ');

let currentCoinId = null;
let currentPrediction = null;
let investigateToken = 0;

/* ---------- API ---------- */
class ApiError extends Error {
  constructor(message, status, retry) { super(message); this.status = status; this.retry = retry || null; }
}
async function api(path, opts = {}) {
  let res;
  try {
    res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
  } catch (e) {
    throw new ApiError('Cannot reach the server. Check that the backend is running at this address and try again.', 0);
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status}).`;
    try {
      const j = await res.json();
      if (j && j.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail);
    } catch (_) { /* keep default */ }
    let retry = null;
    if (res.status === 429) {
      retry = parseInt(res.headers.get('Retry-After') || '0', 10) || null;
      if (retry) detail += ` Try again in ${retry} seconds.`;
    }
    throw new ApiError(detail, res.status, retry);
  }
  return res.json();
}

/* ---------- health (wakes the free host early) ---------- */
(async function health() {
  const dot = $('#api-dot'), txt = $('#api-text'), banner = $('#wake-banner');
  const timer = setTimeout(() => { banner.hidden = false; }, 4000);
  try {
    await api('/health');
    dot.classList.add('ok'); txt.textContent = 'API online';
  } catch (e) {
    dot.classList.add('bad'); txt.textContent = 'API offline';
  } finally {
    clearTimeout(timer); banner.hidden = true;
  }
})();

/* ---------- tabs ---------- */
const views = { overview: $('#tab-overview'), galaxy: $('#tab-galaxy'), lab: $('#tab-lab'), coroner: $('#tab-coroner') };
let activeTab = 'overview';
function moveUnderline(animate = true) {
  const a = $('.tab.active'), u = $('#tab-underline');
  if (!a || !u) return;
  const props = { x: a.offsetLeft, width: a.offsetWidth };
  if (animate && !reduce && window.gsap) gsap.to(u, { ...props, duration: .35, ease: 'power3.out' });
  else { u.style.transform = `translateX(${props.x}px)`; u.style.width = props.width + 'px'; }
}
function switchTab(name, opts = {}) {
  if (!views[name]) name = 'overview';
  activeTab = name;
  Object.entries(views).forEach(([k, el]) => el.classList.toggle('active', k === name));
  $$('.tab').forEach(t => {
    const on = t.dataset.tab === name;
    t.classList.toggle('active', on);
    t.setAttribute('aria-current', on ? 'page' : 'false');
  });
  moveUnderline();
  if (history.replaceState) history.replaceState(null, '', '#' + name);
  if (opts.scroll !== false) window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' });
  if (name === 'galaxy') showGalaxy();
  if (name === 'lab') loadLab();
  if (name === 'coroner') { updateCase(); initChat(); }
}
$$('.tab').forEach(t => t.addEventListener('click', () => switchTab(t.dataset.tab)));
$$('[data-go]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); switchTab(a.dataset.go); }));
window.addEventListener('resize', () => moveUnderline(false));

/* ---------- 3D coin ---------- */
function makeCoin(host, size, opts = {}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(size, size);
  host.appendChild(renderer.domElement);
  const fit = () => { const w = Math.min(host.clientWidth || size, host.clientHeight || size) || size; renderer.setSize(w, w); };
  fit();
  const ro = window.ResizeObserver ? new ResizeObserver(fit) : null;
  if (ro) ro.observe(host);
  const scene = new THREE.Scene();
  const cam = new THREE.PerspectiveCamera(35, 1, 0.1, 50);
  cam.position.set(0, 0, 6.4);
  scene.add(new THREE.AmbientLight(0xfff1d6, 0.75));
  const key = new THREE.DirectionalLight(0xffffff, 1.3); key.position.set(3, 4, 5); scene.add(key);
  const fill = new THREE.PointLight(0xD59A38, 1.5, 24); fill.position.set(-4, -2, 3); scene.add(fill);
  const rim = new THREE.PointLight(0xfbf7ee, 0.9, 24); rim.position.set(4, -3, -2); scene.add(rim);

  const group = new THREE.Group(); scene.add(group);
  const base = new THREE.Color(opts.color || '#D59A38');
  const bodyMat = new THREE.MeshStandardMaterial({ color: base, metalness: 0.85, roughness: 0.3 });
  const darkMat = new THREE.MeshStandardMaterial({ color: base.clone().multiplyScalar(0.55), metalness: 0.9, roughness: 0.4 });
  const body = new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.6, 0.28, 72), bodyMat);
  body.rotation.x = Math.PI / 2; group.add(body);
  [0.15, -0.15].forEach(z => {
    const r = new THREE.Mesh(new THREE.TorusGeometry(1.6, 0.07, 16, 96), bodyMat); r.position.z = z; group.add(r);
    [1.32, 1.08, 0.84].forEach(rad => {
      const g = new THREE.Mesh(new THREE.TorusGeometry(rad, 0.022, 8, 96), darkMat);
      g.position.z = z * 1.03; group.add(g);
    });
  });
  const cv = document.createElement('canvas'); cv.width = cv.height = 256;
  const c = cv.getContext('2d');
  c.fillStyle = '#E7C275'; c.beginPath(); c.arc(128, 128, 126, 0, 7); c.fill();
  c.fillStyle = '#3B2435'; c.font = '800 118px "Plus Jakarta Sans", Arial, sans-serif';
  c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText('CC', 128, 136);
  const tex = new THREE.CanvasTexture(cv);
  const embMat = new THREE.MeshStandardMaterial({ map: tex, metalness: 0.5, roughness: 0.4 });
  const front = new THREE.Mesh(new THREE.CircleGeometry(0.66, 48), embMat); front.position.z = 0.16; group.add(front);
  const back = new THREE.Mesh(new THREE.CircleGeometry(0.66, 48), embMat); back.position.z = -0.16; back.rotation.y = Math.PI; group.add(back);

  const st = { mx: 0, my: 0, scan: false, spin: 0, speed: opts.speed || 0.5, dead: false, t: 0 };
  const onMove = e => { st.mx = (e.clientX / window.innerWidth) * 2 - 1; st.my = (e.clientY / window.innerHeight) * 2 - 1; };
  window.addEventListener('pointermove', onMove);
  function loop() {
    if (st.dead) return;
    requestAnimationFrame(loop);
    if (!host.isConnected || host.offsetParent === null) return;
    st.t += 0.016;
    if (st.scan) { st.spin += 0.16; group.rotation.y = st.spin; group.rotation.x += (0.15 - group.rotation.x) * 0.1; }
    else if (reduce) { group.rotation.y += (st.mx * 0.7 - group.rotation.y) * 0.08; group.rotation.x += (st.my * 0.5 - group.rotation.x) * 0.08; }
    else {
      st.spin += 0.004 * st.speed;
      const ty = st.mx * 0.7 + Math.sin(st.t * st.speed) * 0.35;
      group.rotation.y += (ty - group.rotation.y) * 0.06;
      group.rotation.x += (st.my * 0.5 - group.rotation.x) * 0.06;
    }
    renderer.render(scene, cam);
  }
  loop();
  return {
    setColor(hex) { base.set(hex); bodyMat.color.copy(base); darkMat.color.copy(base).multiplyScalar(0.55); },
    setSpeed(v) { st.speed = v; },
    scan(on) { st.scan = on; },
    dispose() {
      st.dead = true; if (ro) ro.disconnect(); window.removeEventListener('pointermove', onMove);
      renderer.dispose(); if (renderer.domElement.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement);
    }
  };
}

const heroHost = $('#hero-coin');
const heroCoin = makeCoin(heroHost, 440, { speed: 0.6 });

/* hero entrance + evidence counters */
if (window.gsap && !reduce) {
  gsap.from('.hero-text > *', { y: 24, opacity: 0, duration: .7, stagger: .08, ease: 'power3.out' });
  gsap.from('.coin-frame', { scale: .92, opacity: 0, duration: .9, ease: 'power3.out' });
}
const evObs = new IntersectionObserver(entries => {
  entries.forEach(en => {
    if (!en.isIntersecting) return;
    evObs.unobserve(en.target);
    $$('[data-count]', en.target).forEach(el => {
      const end = +el.dataset.count, pre = el.dataset.prefix || '', suf = el.dataset.suffix || '';
      if (reduce || !window.gsap) return;
      const o = { v: 0 };
      gsap.to(o, { v: end, duration: 1.4, ease: 'power2.out', onUpdate: () => { el.textContent = pre + Math.round(o.v).toLocaleString() + suf; } });
    });
  });
}, { threshold: .3 });
evObs.observe($('#evidence'));

$('#btn-investigate').addEventListener('click', () => { $('#search-input').focus(); $('#search-form').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'center' }); });
$('#btn-explore').addEventListener('click', () => switchTab('galaxy'));

/* ---------- search ---------- */
const sInput = $('#search-input'), sResults = $('#search-results'), sLive = $('#live-toggle'), sForm = $('#search-form');
let searchSeq = 0, debounce = null;

function hideResults() { sResults.hidden = true; sResults.innerHTML = ''; }
function showNote(html) { sResults.hidden = false; sResults.innerHTML = `<div class="res-note">${html}</div>`; }

async function runSearch(q, live) {
  const seq = ++searchSeq;
  showNote(live ? 'Searching CoinGecko…' : 'Searching…');
  try {
    const url = live ? `/coins?query=${encodeURIComponent(q)}&live=true` : `/coins?query=${encodeURIComponent(q)}&limit=8`;
    const list = await api(url);
    if (seq !== searchSeq) return;
    if (!Array.isArray(list) || !list.length) {
      showNote(live ? 'No live coins matched. Try another name or ticker.'
        : 'No match in the dataset. <button type="button" id="try-live">Search live coins instead</button>');
      const b = $('#try-live'); if (b) b.addEventListener('click', () => { sLive.checked = true; runSearch(q, true); });
      return;
    }
    sResults.hidden = false;
    sResults.innerHTML = list.map(c => `
      <button type="button" class="res-item" data-id="${esc(c.id)}">
        <span>${esc(c.name || c.id)}${c.rank ? ` <span class="muted">#${esc(c.rank)}</span>` : ''}</span>
        ${c.status ? badge(c.status) : '<span class="badge exp">LIVE · EXPERIMENTAL</span>'}
      </button>`).join('');
    $$('.res-item', sResults).forEach(b => b.addEventListener('click', () => { hideResults(); investigate(b.dataset.id); }));
  } catch (e) {
    if (seq === searchSeq) showNote(esc(e.message));
  }
}
sInput.addEventListener('input', () => {
  clearTimeout(debounce);
  const q = sInput.value.trim();
  if (!q) { hideResults(); return; }
  if (sLive.checked) { showNote('Live search uses a shared quota. Press Enter to search CoinGecko.'); return; }
  debounce = setTimeout(() => runSearch(q, false), 250);
});
sLive.addEventListener('change', () => { const q = sInput.value.trim(); if (q) sInput.dispatchEvent(new Event('input')); });
sForm.addEventListener('submit', e => {
  e.preventDefault();
  const q = sInput.value.trim(); if (!q) return;
  clearTimeout(debounce);
  runSearch(q, sLive.checked);
});
document.addEventListener('click', e => { if (!sForm.contains(e.target)) hideResults(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideResults(); });

/* ---------- investigate ---------- */
async function investigate(id) {
  const token = ++investigateToken;
  currentCoinId = id;
  switchTab('overview', { scroll: false });
  const zone = $('#report-zone'), scan = $('#scan'), rep = $('#report'), err = $('#report-error');
  zone.hidden = false; rep.hidden = true; err.hidden = true; scan.hidden = false;
  if (rep._coin) { rep._coin.dispose(); rep._coin = null; }
  const sc = $('#scan-coin'); sc.innerHTML = '';
  const coin = makeCoin(sc, 260, { speed: 1 }); coin.scan(true);
  const steps = $$('#scan-steps p'); steps.forEach(p => p.classList.remove('on'));
  zone.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
  const timers = [0, 400, 800].map((ms, i) => setTimeout(() => steps.forEach((p, j) => p.classList.toggle('on', j === i)), ms));

  let data = null, failure = null;
  const call = api('/predict', { method: 'POST', body: JSON.stringify({ coin_id: id }) })
    .then(d => { data = d; }).catch(e => { failure = e; });
  await Promise.all([call, sleep(1200)]);
  timers.forEach(clearTimeout);
  coin.dispose(); scan.hidden = true;
  if (token !== investigateToken) return;

  if (failure) {
    err.hidden = false;
    err.innerHTML = `<b>Could not check this coin.</b><p>${esc(failure.message)}</p>` +
      (failure.status === 404 ? '<button class="pill pill-gold" id="err-live">SEARCH LIVE COINS</button>' : '');
    const b = $('#err-live');
    if (b) b.addEventListener('click', () => { sLive.checked = true; sInput.focus(); window.scrollTo({ top: 0, behavior: 'smooth' }); showNote('Type a name and press Enter to search live coins.'); });
    return;
  }
  currentPrediction = data;
  renderReport(data);
  updateCase();
  if (galaxy.ready) setHighlight(data.galaxy_xyz);
  rep.hidden = false;
  if (window.gsap && !reduce) gsap.from('#report .card, #report .rep-head', { y: 20, opacity: 0, duration: .6, stagger: .08, ease: 'power3.out' });
}

/* ---------- report ---------- */
function renderReport(d) {
  const rep = $('#report');
  const zombie = d.already_zombie === true;
  const live = d.source === 'live';
  const col = statusColor(d.status);
  const risk = Math.max(0, Math.min(100, Math.round(Number(d.risk_score) || 0)));
  const notes = Array.isArray(d.notes) ? d.notes : (d.notes ? [d.notes] : []);
  const why = Array.isArray(d.why) ? d.why : [];
  const C = 2 * Math.PI * 80;

  const probBlock = zombie
    ? `<div class="zombie-flag">ALREADY A ZOMBIE</div>`
    : `<div class="rep-prob"><b style="color:${col}">${(Number(d.zombie_probability) * 100).toFixed(1)}%</b>chance of becoming a zombie within 6 months</div>`;

  rep.innerHTML = `
    <div class="card rep-head">
      <div class="rep-coin" id="rep-coin"></div>
      <div class="rep-title">
        <p class="eyebrow">FORENSIC REPORT</p>
        <div class="rep-meta">${badge(d.status)}${live ? '<span class="badge exp">EXPERIMENTAL</span>' : ''}<span>Data as of <code>${esc(d.data_as_of)}</code></span></div>
        <h2>${esc(d.coin)}</h2>
        ${probBlock}
        ${live && notes.length ? `<div class="notes"><b>Read this first</b><ul>${notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul></div>` : ''}
      </div>
      <div class="gauge" role="img" aria-label="Exit risk ${risk} out of 100">
        <svg viewBox="0 0 200 200">
          <circle cx="100" cy="100" r="80" fill="none" stroke="rgba(59,36,53,.15)" stroke-width="16"/>
          <circle id="gauge-arc" cx="100" cy="100" r="80" fill="none" stroke="${col}" stroke-width="16" stroke-linecap="round"
            stroke-dasharray="${C}" stroke-dashoffset="${C}" transform="rotate(-90 100 100)"/>
        </svg>
        <div class="gauge-val"><b id="gauge-num">0</b><span>EXIT RISK / 100</span></div>
      </div>
    </div>

    <div class="rep-grid">
      <div class="card">
        <p class="lbl">DIAGNOSTIC EVIDENCE</p>
        <ol class="ev-list">${why.length ? why.map((w, i) => `<li><span class="n">${String(i + 1).padStart(2, '0')}</span><span>${esc(w)}</span></li>`).join('') : '<li><span class="n">--</span><span>No evidence notes were returned for this coin.</span></li>'}</ol>
      </div>
      <div class="card">
        <p class="lbl">DEATH PATTERN</p>
        ${patternCard(d.death_pattern)}
      </div>
    </div>

    <div class="card chart-card">
      <p class="lbl">THE DECLINE, VISUALIZED</p>
      <div class="chart-wrap" id="chart"></div>
      <div class="legend"><span><i></i>Average daily volume per month</span><span><i class="dash"></i>1% of peak volume (zombie line)</span></div>
    </div>

    <div class="neigh">
      <div class="neigh-head">
        <p class="lbl">HISTORICAL NEIGHBORS</p>
        <h3>Coins that followed a similar path</h3>
        <p>Five past coin-months that looked most like this one. A tarnished coin became a zombie; a bright coin stayed active. The ring shows how similar it was.</p>
      </div>
      <div class="neigh-stage" id="neigh-stage">${(d.neighbors || []).map(neighborCoin).join('')}</div>
      <details class="neigh-table"><summary>View as table</summary>
        <div class="table-scroll"><table>
          <thead><tr><th>Coin</th><th>Month</th><th>Outcome</th><th>Similarity</th></tr></thead>
          <tbody>${(d.neighbors || []).map(n => `
            <tr><td><b>${esc(n.coin)}</b></td><td style="font-family:var(--mono)">${esc(n.month)}</td><td>${esc(n.outcome)}</td>
            <td><div class="sim"><div class="sim-bar"><i style="width:${Math.round(n.similarity * 100)}%"></i></div><b>${Math.round(n.similarity * 100) + '%'}</b></div></td></tr>`).join('')}</tbody>
        </table></div>
      </details>
    </div>

    <div class="disclaimer"><span>${esc(d.disclaimer || 'Activity patterns only. Not investment advice.')}</span>
      <button type="button" id="ask-coroner">ASK THE CRYPTO CORONER</button></div>`;

  $('#ask-coroner').addEventListener('click', () => switchTab('coroner'));
  const host = $('#rep-coin');
  rep._coin = makeCoin(host, 220, { color: col, speed: 0.4 + risk / 100 });
  renderChart(d.volume_series || [], $('#chart'));
  initNeighbors();
  const arc = $('#gauge-arc'), num = $('#gauge-num');
  const target = C * (1 - risk / 100);
  if (window.gsap && !reduce) {
    gsap.to(arc, { attr: { 'stroke-dashoffset': target }, duration: 1.2, ease: 'power3.out' });
    const o = { v: 0 }; gsap.to(o, { v: risk, duration: 1.2, ease: 'power3.out', onUpdate: () => { num.textContent = Math.round(o.v); } });
  } else { arc.setAttribute('stroke-dashoffset', target); num.textContent = risk; }
}

function patternCard(active) {
  const P = [
    ['Steady fade', 'Volume slides down month after month.', '2,6 22,13 42,20 62,28 82,36 94,40'],
    ['Dead-cat bounce', 'A short revival, then the slide resumes.', '2,6 22,22 38,40 52,18 68,30 94,42'],
    ['Pump then crash', 'A sharp spike, then a collapse.', '2,38 28,34 44,4 56,36 74,41 94,42']
  ];
  const note = active ? '' : '<p class="muted" style="font-size:16px;margin:0 0 12px">No death pattern: this coin is currently Healthy.</p>';
  return note + `<div class="patterns">${P.map(([n, t, pts]) => `
    <div class="pat ${n === active ? 'on' : ''}">
      <svg viewBox="0 0 96 46" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${n === active ? '#D59A38' : '#54374D'}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>
      <div><b>${n}${n === active ? ' (this coin)' : ''}</b><span>${t}</span></div>
    </div>`).join('')}</div>`;
}

function compact(n) {
  const a = Math.abs(n);
  if (a >= 1e9) return (n / 1e9).toFixed(1) + 'B';
  if (a >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (a >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return n.toFixed(a < 10 ? 2 : 0);
}

function renderChart(series, host) {
  if (!series.length) { host.innerHTML = '<p class="muted">No volume history is available for this coin.</p>'; return; }
  const W = 900, H = 340, pl = 64, pr = 20, pt = 20, pb = 40;
  const vals = series.map(s => Number(s[1]) || 0);
  const max = Math.max(...vals, 1);
  const x = i => pl + (series.length === 1 ? (W - pl - pr) / 2 : i * (W - pl - pr) / (series.length - 1));
  const y = v => pt + (1 - v / max) * (H - pt - pb);
  const line = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const area = `${line} L${x(vals.length - 1).toFixed(1)},${H - pb} L${x(0).toFixed(1)},${H - pb} Z`;
  const zy = y(max * 0.01);
  const grid = [0, .25, .5, .75, 1].map(f => {
    const gy = y(max * f);
    return `<line x1="${pl}" x2="${W - pr}" y1="${gy}" y2="${gy}" stroke="rgba(59,36,53,.12)"/><text x="${pl - 10}" y="${gy + 5}" text-anchor="end" font-size="14" font-family="JetBrains Mono, monospace" fill="#54374D">${compact(max * f)}</text>`;
  }).join('');
  const tickEvery = Math.max(1, Math.ceil(series.length / 8));
  const ticks = series.map((s, i) => i % tickEvery === 0 ? `<text x="${x(i)}" y="${H - 14}" text-anchor="middle" font-size="14" font-family="JetBrains Mono, monospace" fill="#54374D">${esc(String(s[0]).slice(0, 7))}</text>` : '').join('');
  host.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Monthly average daily volume over time">
      <defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#D59A38" stop-opacity=".55"/><stop offset="1" stop-color="#D59A38" stop-opacity=".04"/></linearGradient></defs>
      ${grid}${ticks}
      <path d="${area}" fill="url(#ag)"/>
      <path d="${line}" fill="none" stroke="#C87D28" stroke-width="3" stroke-linejoin="round"/>
      <line x1="${pl}" x2="${W - pr}" y1="${zy}" y2="${zy}" stroke="#A8384B" stroke-width="2" stroke-dasharray="7 6"/>
      <g id="xh" style="display:none"><line id="xh-line" y1="${pt}" y2="${H - pb}" stroke="#3B2435" stroke-width="1.5"/><circle id="xh-dot" r="6" fill="#3B2435" stroke="#FBF7EE" stroke-width="2"/></g>
      <rect id="hit" x="${pl}" y="${pt}" width="${W - pl - pr}" height="${H - pt - pb}" fill="transparent"/>
    </svg><div class="chart-tip" id="chart-tip" hidden></div>`;
  const svg = $('svg', host), hit = $('#hit', host), xh = $('#xh', host), tip = $('#chart-tip', host);
  const move = ev => {
    const r = svg.getBoundingClientRect();
    const px = (ev.clientX - r.left) * (W / r.width);
    let idx = Math.round((px - pl) / ((W - pl - pr) / Math.max(series.length - 1, 1)));
    idx = Math.max(0, Math.min(series.length - 1, idx));
    $('#xh-line', host).setAttribute('x1', x(idx)); $('#xh-line', host).setAttribute('x2', x(idx));
    $('#xh-dot', host).setAttribute('cx', x(idx)); $('#xh-dot', host).setAttribute('cy', y(vals[idx]));
    xh.style.display = '';
    tip.hidden = false;
    tip.innerHTML = `${esc(String(series[idx][0]).slice(0, 7))}<br><b>${compact(vals[idx])}</b> avg daily volume`;
    tip.style.left = (x(idx) / W * r.width) + 'px';
    tip.style.top = (y(vals[idx]) / H * r.height) + 'px';
  };
  hit.addEventListener('pointermove', move);
  hit.addEventListener('pointerdown', move);
  hit.addEventListener('pointerleave', () => { xh.style.display = 'none'; tip.hidden = true; });
}

/* ---------- neighbor coins ---------- */
const RING = 2 * Math.PI * 46;
function neighborCoin(n) {
  const name = String(n.coin || '');
  const t = name.match(/\(([^)]+)\)\s*$/);
  const ticker = t ? t[1] : name.slice(0, 3).toUpperCase();
  const label = t ? name.replace(/\s*\([^)]+\)\s*$/, '') : name;
  const dead = /zombie/i.test(n.outcome || '');
  const sim = Math.max(0, Math.min(1, Number(n.similarity) || 0));
  return `<article class="ncoin ${dead ? 'dead' : 'alive'}" tabindex="0" aria-label="${esc(name)}, ${esc(n.month)}, ${esc(n.outcome)}, ${Math.round(sim * 100)}% similar">
    <div class="ndisc-wrap">
      <svg class="nring" viewBox="0 0 100 100" aria-hidden="true"><circle class="trk" cx="50" cy="50" r="46"/><circle class="arc" cx="50" cy="50" r="46" transform="rotate(-90 50 50)" stroke-dasharray="${RING.toFixed(2)}" stroke-dashoffset="${(RING * (1 - sim)).toFixed(2)}" data-off="${(RING * (1 - sim)).toFixed(2)}"/></svg>
      <div class="ndisc"><span>${esc(ticker)}</span></div>
    </div>
    <h4>${esc(label)}</h4>
    <p class="nm">${esc(n.month)}</p>
    <span class="nout">${dead ? '▲' : '●'} ${esc(n.outcome)}</span>
    <b class="nsim">${Math.round(sim * 100) + '%'}<small> similar</small></b>
  </article>`;
}
function initNeighbors() {
  const stage = $('#neigh-stage');
  if (!stage) return;
  const coins = $$('.ncoin', stage);
  coins.forEach(c => {
    const wrap = $('.ndisc-wrap', c);
    c.addEventListener('pointermove', e => {
      const r = wrap.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
      c.style.setProperty('--ry', ((px - 0.5) * 24).toFixed(1) + 'deg');
      c.style.setProperty('--rx', ((0.5 - py) * 24).toFixed(1) + 'deg');
      c.style.setProperty('--mx', (px * 100).toFixed(0) + '%');
      c.style.setProperty('--my', (py * 100).toFixed(0) + '%');
    });
    c.addEventListener('pointerleave', () => { ['--rx', '--ry', '--mx', '--my'].forEach(v => c.style.removeProperty(v)); });
  });
  const canFan = window.gsap && !reduce && window.innerWidth >= 900 && stage.scrollWidth <= stage.clientWidth + 1;
  if (!canFan) { stage.classList.add('ready'); return; }
  const obs = new IntersectionObserver(es => {
    if (!es[0].isIntersecting) return;
    obs.disconnect();
    const sr = stage.getBoundingClientRect(), mid = sr.left + sr.width / 2, k = (coins.length - 1) / 2;
    coins.forEach((c, i) => {
      const r = c.getBoundingClientRect();
      gsap.set(c, { x: mid - (r.left + r.width / 2), y: Math.abs(i - k) * 16, rotation: (i - k) * 14, scale: 0.88, zIndex: i });
      gsap.set($('.arc', c), { strokeDashoffset: RING });
    });
    gsap.to(coins, { x: 0, y: 0, rotation: 0, scale: 1, duration: 1, stagger: 0.09, delay: 0.25, ease: 'back.out(1.3)',
      onComplete: () => { gsap.set(coins, { clearProps: 'all' }); stage.classList.add('ready'); } });
    coins.forEach((c, i) => { const a = $('.arc', c); gsap.to(a, { strokeDashoffset: +a.dataset.off, duration: 1.1, delay: 0.9 + i * 0.09, ease: 'power2.out' }); });
  }, { threshold: 0.35 });
  obs.observe(stage);
}

/* ---------- galaxy ---------- */
const galaxy = { ready: false, loading: false, data: [], filter: 'ALL', items: [], selected: null };
const G = {};

async function showGalaxy() {
  if (galaxy.ready) { onGalaxyResize(); return; }
  if (galaxy.loading) return;
  galaxy.loading = true;
  const loading = $('#g-loading'); loading.hidden = false; loading.textContent = 'Loading the galaxy…';
  try {
    galaxy.data = await api('/galaxy');
    initGalaxy();
    loading.hidden = true;
    galaxy.ready = true;
    if (currentPrediction) setHighlight(currentPrediction.galaxy_xyz);
  } catch (e) {
    loading.textContent = e.message;
  } finally { galaxy.loading = false; }
}

function circleTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 64;
  const x = c.getContext('2d'); x.beginPath(); x.arc(32, 32, 30, 0, 7); x.fillStyle = '#fff'; x.fill();
  return new THREE.CanvasTexture(c);
}

function initGalaxy() {
  const host = $('#galaxy-canvas');
  G.host = host;
  G.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  G.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  G.renderer.setClearColor(0x000000, 0);
  host.appendChild(G.renderer.domElement);
  G.scene = new THREE.Scene();
  G.cam = new THREE.PerspectiveCamera(55, 1, 0.1, 200);
  G.target = new THREE.Vector3(0, 0, 0);
  G.sph = { theta: 0.6, phi: 1.2, radius: 12 };
  G.ray = new THREE.Raycaster();
  G.ray.params.Points.threshold = 0.14;
  // faint ambient dust for depth
  const dust = new Float32Array(600 * 3);
  for (let i = 0; i < dust.length; i++) dust[i] = (Math.random() - 0.5) * 40;
  const dg = new THREE.BufferGeometry(); dg.setAttribute('position', new THREE.BufferAttribute(dust, 3));
  G.scene.add(new THREE.Points(dg, new THREE.PointsMaterial({ color: 0xE7DEC5, size: 0.04, transparent: true, opacity: 0.35 })));
  // markers
  const mk = col => { const m = new THREE.Mesh(new THREE.TorusGeometry(0.28, 0.025, 8, 40), new THREE.MeshBasicMaterial({ color: col })); m.visible = false; G.scene.add(m); return m; };
  G.selMark = mk(0xFBF7EE); G.hiMark = mk(0xD59A38);

  buildPoints();
  onGalaxyResize();
  let drag = null, auto = true;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  G.vel = { t: 0, p: 0 }; G.zoom = G.sph.radius; G.ptr = null; G.hover = null;
  const el = G.renderer.domElement;
  el.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, moved: 0 }; auto = false; G.vel.t = G.vel.p = 0; el.setPointerCapture(e.pointerId); });
  el.addEventListener('pointermove', e => {
    G.ptr = { x: e.clientX, y: e.clientY };
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    drag.moved += Math.abs(dx) + Math.abs(dy); drag.x = e.clientX; drag.y = e.clientY;
    G.sph.theta -= dx * 0.006; G.sph.phi = clamp(G.sph.phi - dy * 0.006, 0.2, Math.PI - 0.2);
    G.vel.t = -dx * 0.006; G.vel.p = -dy * 0.006;
  });
  el.addEventListener('pointerup', e => { if (drag && drag.moved < 5) pickAt(e); drag = null; });
  el.addEventListener('pointerleave', () => { G.ptr = null; });
  el.addEventListener('wheel', e => { e.preventDefault(); G.zoom = clamp(G.zoom * (1 + e.deltaY * 0.0012), 2.5, 30); }, { passive: false });
  G.auto = () => auto && !galaxy.selected && !reduce;
  window.addEventListener('resize', onGalaxyResize);
  const clock = new THREE.Clock();
  const tip = $('#g-tip'), stageEl = $('.galaxy');
  (function loop() {
    requestAnimationFrame(loop);
    if (activeTab !== 'galaxy') return;
    if (G.points) G.points.material.uniforms.uTime.value = clock.getElapsedTime();
    if (!drag) {
      G.sph.theta += G.vel.t; G.sph.phi = clamp(G.sph.phi + G.vel.p, 0.2, Math.PI - 0.2);
      G.vel.t *= 0.94; G.vel.p *= 0.94;
    }
    if (G.auto()) G.sph.theta += 0.0012;
    G.sph.radius += (G.zoom - G.sph.radius) * 0.08;
    const s = G.sph, sp = Math.sin(s.phi);
    G.cam.position.set(G.target.x + s.radius * sp * Math.cos(s.theta), G.target.y + s.radius * Math.cos(s.phi), G.target.z + s.radius * sp * Math.sin(s.theta));
    G.cam.lookAt(G.target);
    stageEl.style.setProperty('--px', (Math.sin(s.theta) * 40).toFixed(1) + 'px');
    stageEl.style.setProperty('--py', ((s.phi - 1.2) * 60).toFixed(1) + 'px');
    // hover: grow nearby points and show a name tag
    let hit = null;
    if (G.ptr && !drag && G.points) {
      const r = el.getBoundingClientRect();
      G.ray.setFromCamera(new THREE.Vector2(((G.ptr.x - r.left) / r.width) * 2 - 1, -((G.ptr.y - r.top) / r.height) * 2 + 1), G.cam);
      const hs = G.ray.intersectObject(G.points);
      if (hs.length) { hs.sort((a, b) => a.distanceToRay - b.distanceToRay); hit = galaxy.items[hs[0].index]; }
    }
    G.hover = hit;
    if (G.points) {
      const u = G.points.material.uniforms;
      u.uHoverOn.value = hit ? 1 : 0;
      if (hit) u.uHover.value.set(hit.xyz[0], hit.xyz[1], hit.xyz[2]);
    }
    el.style.cursor = hit ? 'pointer' : '';
    if (hit) {
      const r = stageEl.getBoundingClientRect();
      tip.hidden = false; tip.textContent = `${hit.coin} · ${statusLabel(hit.status)}`;
      tip.style.left = (G.ptr.x - r.left + 14) + 'px'; tip.style.top = (G.ptr.y - r.top + 14) + 'px';
    } else tip.hidden = true;
    const p = 1 + Math.sin(performance.now() * 0.004) * 0.12;
    G.selMark.scale.setScalar(p); G.hiMark.scale.setScalar(p);
    G.selMark.quaternion.copy(G.cam.quaternion); G.hiMark.quaternion.copy(G.cam.quaternion);
    G.renderer.render(G.scene, G.cam);
  })();

  // filter panel
  const counts = { ALL: galaxy.data.length };
  galaxy.data.forEach(d => { counts[d.status] = (counts[d.status] || 0) + 1; });
  $$('.gf').forEach(b => {
    $('span', b).textContent = counts[b.dataset.f] ?? 0;
    b.addEventListener('click', () => {
      galaxy.filter = b.dataset.f;
      $$('.gf').forEach(x => x.classList.toggle('active', x === b));
      buildPoints();
    });
  });
  $('#g-search').addEventListener('input', e => {
    const q = e.target.value.trim().toLowerCase(), box = $('#g-matches');
    if (!q) { box.innerHTML = ''; return; }
    const hits = galaxy.data.filter(d => d.coin.toLowerCase().includes(q)).slice(0, 6);
    box.innerHTML = hits.length ? hits.map((h, i) => `<button type="button" data-i="${i}">${esc(h.coin)}</button>`).join('') : '<p class="g-hint">No coin matched.</p>';
    $$('button', box).forEach((b, i) => b.addEventListener('click', () => selectCoin(hits[i])));
  });
}

const G_VS = `
  attribute vec3 aColor; attribute float aPhase; attribute float aSize;
  uniform float uTime, uIn, uScale, uHoverOn; uniform vec3 uHover;
  varying vec3 vC; varying float vA;
  void main() {
    vC = aColor;
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float tw = 0.78 + 0.22 * sin(uTime * 1.6 + aPhase * 6.2831);
    float prog = clamp(uIn * 1.7 - length(position) * 0.09, 0.0, 1.0);
    float h = uHoverOn > 0.5 ? smoothstep(1.3, 0.0, distance(position, uHover)) : 0.0;
    vA = prog;
    gl_PointSize = aSize * uScale * prog * tw * (1.0 + h * 1.5) / -mv.z;
    gl_Position = projectionMatrix * mv;
  }`;
const G_FS = `
  varying vec3 vC; varying float vA;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    if (r > 0.5) discard;
    float core = smoothstep(0.5, 0.05, r);
    gl_FragColor = vec4(vC * (0.75 + 0.5 * core), vA * (0.3 + 0.7 * core));
  }`;

function buildPoints() {
  if (G.points) { G.scene.remove(G.points); G.points.geometry.dispose(); G.points.material.dispose(); }
  const items = galaxy.data.filter(d => galaxy.filter === 'ALL' || d.status === galaxy.filter);
  const pos = new Float32Array(items.length * 3), col = new Float32Array(items.length * 3);
  const ph = new Float32Array(items.length), sz = new Float32Array(items.length);
  items.forEach((d, i) => {
    pos.set(d.xyz, i * 3);
    const c = new THREE.Color(statusColor(d.status));
    col.set([c.r, c.g, c.b], i * 3);
    ph[i] = Math.random();
    sz[i] = 0.2 + (Math.max(0, Math.min(100, Number(d.risk_score) || 0)) / 100) * 0.16;
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('aColor', new THREE.BufferAttribute(col, 3));
  g.setAttribute('aPhase', new THREE.BufferAttribute(ph, 1));
  g.setAttribute('aSize', new THREE.BufferAttribute(sz, 1));
  const mat = new THREE.ShaderMaterial({
    vertexShader: G_VS, fragmentShader: G_FS, transparent: true, depthWrite: false,
    uniforms: { uTime: { value: 0 }, uIn: { value: reduce ? 2 : 0 }, uScale: { value: G.scale || 800 }, uHoverOn: { value: 0 }, uHover: { value: new THREE.Vector3() } }
  });
  G.points = new THREE.Points(g, mat);
  G.scene.add(G.points);
  galaxy.items = items;
  if (!reduce && window.gsap) gsap.to(mat.uniforms.uIn, { value: 2, duration: 2.6, ease: 'power2.out' });
  if (galaxy.selected && !items.includes(galaxy.selected)) clearSelection();
}

function onGalaxyResize() {
  if (!G.renderer) return;
  const w = G.host.clientWidth, h = G.host.clientHeight;
  if (!w || !h) return;
  G.renderer.setSize(w, h); G.cam.aspect = w / h; G.cam.updateProjectionMatrix();
  G.scale = h * G.renderer.getPixelRatio() / (2 * Math.tan(G.cam.fov * Math.PI / 360));
  if (G.points) G.points.material.uniforms.uScale.value = G.scale;
}

function pickAt(e) {
  const r = G.renderer.domElement.getBoundingClientRect();
  const m = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  G.ray.setFromCamera(m, G.cam);
  const hits = G.ray.intersectObject(G.points);
  if (hits.length) {
    hits.sort((a, b) => a.distanceToRay - b.distanceToRay);
    selectCoin(galaxy.items[hits[0].index]);
  }
}

function selectCoin(item) {
  if (!item) return;
  galaxy.selected = item;
  if (galaxy.filter !== 'ALL' && item.status !== galaxy.filter) { galaxy.filter = 'ALL'; $$('.gf').forEach(x => x.classList.toggle('active', x.dataset.f === 'ALL')); buildPoints(); galaxy.selected = item; }
  const [x, y, z] = item.xyz;
  G.selMark.position.set(x, y, z); G.selMark.visible = true;
  if (window.gsap && !reduce) {
    gsap.to(G.target, { x, y, z, duration: 1.1, ease: 'power3.inOut' });
    gsap.to(G, { zoom: 4, duration: 1.4, ease: 'power3.inOut' });
  } else { G.target.set(x, y, z); G.zoom = 4; }
  const card = $('#g-card');
  card.hidden = false;
  card.innerHTML = `
    <p class="lbl">SELECTED SUBJECT</p>
    <h3>${esc(item.coin)}</h3>
    ${badge(item.status)}
    <dl style="margin-top:16px"><dt>Risk score</dt><dd>${esc(item.risk_score)} / 100</dd><dt>Position</dt><dd>${item.xyz.map(n => Number(n).toFixed(2)).join(', ')}</dd></dl>
    <button class="pill pill-gold" id="g-investigate">INVESTIGATE COIN →</button>`;
  $('#g-investigate').addEventListener('click', () => investigate(item.coin));
  if (window.gsap && !reduce) gsap.fromTo(card, { x: 40, opacity: 0 }, { x: 0, opacity: 1, duration: .55, ease: 'power3.out' });
}
function clearSelection() { G.zoom = 12; galaxy.selected = null; G.selMark.visible = false; $('#g-card').hidden = true; }
function setHighlight(xyz) {
  if (!G.hiMark || !Array.isArray(xyz)) return;
  G.hiMark.position.set(xyz[0], xyz[1], xyz[2]); G.hiMark.visible = true;
}

/* ---------- model lab ---------- */
let labLoaded = false, labLoading = false;

function plain(v) {
  if (v === null || v === undefined) return '—';
  if (Array.isArray(v)) return v.map(plain).join(', ');
  if (typeof v === 'object') return Object.entries(v).map(([k, x]) => `${prettyKey(k)} ${plain(x)}`).join(', ');
  return typeof v === 'number' ? fmtMetric('', v) : String(v);
}
function fmtMetric(k, v) {
  if (typeof v !== 'number') return String(v);
  if (/auc/i.test(k)) return v.toFixed(3);
  if (Number.isInteger(v)) return Math.abs(v) >= 10000 ? v.toLocaleString() : String(v);
  if (v >= 0 && v <= 1) return (v * 100).toFixed(1) + '%';
  return v.toFixed(2);
}
function fmtValue(v, k = '') {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number') return esc(fmtMetric(k, v));
  return esc(v);
}
function chips(v, k = '') {
  if (Array.isArray(v)) {
    if (!v.length) return '<span class="tv">—</span>';
    return `<div class="chips">${v.map(x => (x && typeof x === 'object')
      ? `<span class="chip">${esc(plain(x))}</span>` : `<span class="chip">${fmtValue(x, k)}</span>`).join('')}</div>`;
  }
  if (v && typeof v === 'object') {
    return `<div class="chips">${Object.entries(v).map(([a, b]) => `<span class="chip"><b>${esc(prettyKey(a))}</b>${b && typeof b === 'object' ? esc(plain(b)) : fmtValue(b, a)}</span>`).join('')}</div>`;
  }
  return `<span class="tv">${fmtValue(v, k)}</span>`;
}
function findNum(o, re) {
  if (!o || typeof o !== 'object') return null;
  for (const [k, v] of Object.entries(o)) {
    if (re.test(k) && typeof v === 'number') return v;
    if (v && typeof v === 'object') { const r = findNum(v, re); if (r !== null) return r; }
  }
  return null;
}
function toRows(d, label = 'model') {
  if (Array.isArray(d)) return d.map(r => (r && typeof r === 'object' && !Array.isArray(r)) ? r : { value: r });
  if (d && typeof d === 'object') return Object.entries(d).map(([k, v]) => (v && typeof v === 'object' && !Array.isArray(v)) ? { [label]: k, ...v } : { name: k, value: v });
  return [];
}
function tableHtml(d, label) {
  const rows = toRows(d, label);
  if (!rows.length) return '<p class="muted">No data returned.</p>';
  const cols = [];
  rows.forEach(r => Object.keys(r).forEach(k => { if (!cols.includes(k)) cols.push(k); }));
  const cell = (v, k) => (v && typeof v === 'object') ? esc(plain(v)) : fmtValue(v, k);
  return `<div class="table-scroll"><table><thead><tr>${cols.map(c => `<th>${esc(prettyKey(c))}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${cols.map((c, i) => `<td${i === 0 ? ' style="font-weight:700"' : ''}>${cell(r[c], c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

const capFirst = t => String(t).charAt(0).toUpperCase() + String(t).slice(1);
function humanDate(v, dateOnly) {
  const t = new Date(v);
  if (isNaN(t)) return String(v);
  const o = dateOnly ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' };
  return t.toLocaleString('en-GB', { timeZone: 'UTC', ...o }) + (dateOnly ? '' : ' UTC');
}
const fact = (l, v) => `<div class="fact"><span class="lbl">${l}</span><p>${v}</p></div>`;
const tile = (l, v) => `<div class="tile"><b>${v}</b><span>${l}</span></div>`;
const trSec = (t, html, wide) => `<section class="tr-sec${wide ? ' wide' : ''}"><h4>${t}</h4>${html}</section>`;
function stackBar(counts) {
  const order = ['Healthy', 'Declining', 'At risk'];
  const keys = order.filter(k => typeof counts[k] === 'number').concat(Object.keys(counts).filter(k => !order.includes(k) && typeof counts[k] === 'number'));
  const total = keys.reduce((a, k) => a + counts[k], 0) || 1;
  return `<div class="stackbar" role="img" aria-label="Status counts">${keys.map(k => `<i style="width:${counts[k] / total * 100}%;background:${statusColor(k)}" title="${esc(k)} ${counts[k]}"></i>`).join('')}</div>
    <div class="stack-legend">${keys.map(k => `<span>${badge(k)} <b>${esc(counts[k])}</b></span>`).join('')}</div>`;
}
function simpleTable(obj, h1, h2) {
  return `<div class="table-scroll"><table><thead><tr><th>${h1}</th><th>${h2}</th></tr></thead><tbody>${Object.entries(obj).map(([k, v]) =>
    `<tr><td>${badge(capFirst(prettyKey(k)))}</td><td><b>${typeof v === 'number' ? esc(fmtMetric('cutoff', v)) : esc(v)}</b></td></tr>`).join('')}</tbody></table></div>`;
}
function guessTable(d) {
  const b = d.baseline;
  if (!b || typeof b !== 'object') return '';
  const row = (l, m, bv) => `<tr><td>${l}</td><td><b>${m != null ? esc(fmtMetric('', m)) : '—'}</b></td><td>${bv != null ? esc(fmtMetric('', bv)) : '—'}</td></tr>`;
  return `<div class="table-scroll"><table><thead><tr><th>Measure</th><th>This model</th><th>${esc(b.name || 'Baseline')}</th></tr></thead><tbody>
    ${row('Accuracy', d.accuracy, b.accuracy)}${row('Precision', d.precision, b.precision)}${row('Recall', d.recall, b.recall)}</tbody></table></div>
    ${d.base_rate != null ? `<p class="tr-note">${esc(fmtMetric('base_rate', d.base_rate))} of coin-months in the test year really became zombies, so a model that never flags anything already looks accurate. Recall is the number to watch.</p>` : ''}`;
}
function techRecord(d) {
  const hl = d.headline_2017 || {}, lr = d.live_refresh || {};
  const setup = [];
  if (d.model) setup.push(fact('Model', esc(d.model)));
  if (d.trained_through) setup.push(fact('Trained through', esc(humanDate(d.trained_through, true))));
  if (d.horizon_months != null) setup.push(fact('Looks ahead', esc(d.horizon_months) + ' months'));
  if (d.test_year != null) setup.push(fact('Tested on', esc(d.test_year)));
  if (d.zombie_rule) setup.push(fact('What counts as a zombie', esc(capFirst(d.zombie_rule)) + '.'));
  let out = trSec('Training setup', `<div class="facts">${setup.join('')}</div>`);

  const hlTiles = Object.entries(hl).filter(([k, v]) => typeof v === 'number').map(([k, v]) => tile(esc(prettyKey(k)), esc(/lift/i.test(k) ? v.toFixed(2) + '×' : fmtMetric(k, v))));
  const hlMeta = [hl.fold && 'Fold ' + hl.fold, hl.model].filter(Boolean).join(' · ');
  if (hlTiles.length) out += trSec('Headline results, 2017', `<div class="tiles">${hlTiles.join('')}</div>${hlMeta ? `<p class="tr-note">${esc(hlMeta)}</p>` : ''}`);

  if (d.cutoffs_tested_on_2017 || d.cutoffs_used_in_app) {
    let c = '';
    if (d.cutoffs_tested_on_2017) c += `<h5>Tested on 2017</h5>${tableHtml(d.cutoffs_tested_on_2017, 'Level')}`;
    if (d.cutoffs_used_in_app) c += `<h5>Used in the app</h5>${simpleTable(d.cutoffs_used_in_app, 'Level', 'Cut-off')}`;
    if (d.cutoffs_note) c += `<p class="tr-note">${esc(d.cutoffs_note)}</p>`;
    out += trSec('Cut-offs', c, true);
  }
  if (d.status_counts && typeof d.status_counts === 'object') out += trSec('Coins by status', stackBar(d.status_counts));

  if (Object.keys(lr).length) {
    const t = [];
    ['coins_requested', 'coins_scored', 'coins_skipped'].forEach(k => { if (lr[k] != null) t.push(tile(esc(prettyKey(k)), esc(lr[k]))); });
    let c = '';
    if (lr.refreshed_at) c += `<p class="tr-note" style="margin-top:0">Refreshed ${esc(humanDate(lr.refreshed_at))}. Live coins are scored but never used for training.</p>`;
    c += `<div class="tiles">${t.join('')}</div>`;
    if (lr.status_counts && typeof lr.status_counts === 'object') c += stackBar(lr.status_counts);
    if (Array.isArray(lr.skipped_examples) && lr.skipped_examples.length) c += `<p class="tr-note">Skipped: ${esc(lr.skipped_examples.map(plain).join('; '))}</p>`;
    out += trSec('Live refresh', c);
  }
  if (Array.isArray(d.job_log) && d.job_log.length) {
    out += trSec('Job log', `<ol class="timeline">${d.job_log.map(j => {
      const ok = j.ok !== false;
      const detail = String(j.detail ?? '').replace(/[{}']/g, '').replace(/:\s*/g, ' ');
      return `<li><span class="dot ${ok ? 'ok' : 'fail'}"></span><div><b>${esc(capFirst(prettyKey(j.job || j.name || 'job')))}</b> <span class="badge ${ok ? 's-Healthy' : 's-Atrisk'}">${ok ? '● OK' : '▲ Failed'}</span>
        <p>${esc(capFirst(detail))}</p><small>${esc(j.finished_at ? humanDate(j.finished_at) : '')}</small></div></li>`;
    }).join('')}</ol>`, true);
  }
  return out;
}

const ORBIT_NOTES = {
  precision: 'Of the riskiest 10% of coins, the share that really became zombies.',
  lift: 'How many times better than picking coins at random.',
  recall: 'Of all coins that became zombies, the share the model flagged.',
  auc: 'How well it ranks zombies above survivors. 0.5 is a coin flip.',
  pr: 'Ranking quality when zombies are rare.',
  acc: 'Share of all calls that were right. Flattered by how rare zombies are.',
  base: 'How often a coin becomes a zombie at all.',
  basel: 'What "never a zombie" would score while catching none.'
};
function orbitMetrics(d, auc) {
  const hl = d.headline_2017 || {}, b = d.baseline || {};
  const P = v => typeof v === 'number' ? fmtMetric('', v) : null;
  const L = [
    ['Precision top 10%', P(hl.precision_top10 ?? d.precision), ORBIT_NOTES.precision, hl.precision_top10 ?? d.precision],
    ['Lift top 10%', typeof hl.lift_top10 === 'number' ? hl.lift_top10.toFixed(2) + '×' : null, ORBIT_NOTES.lift],
    ['Recall', P(d.recall), ORBIT_NOTES.recall],
    ['ROC AUC', auc != null ? auc.toFixed(3) : null, ORBIT_NOTES.auc],
    ['PR AUC', typeof hl.pr_auc === 'number' ? hl.pr_auc.toFixed(3) : null, ORBIT_NOTES.pr],
    ['Accuracy', P(d.accuracy), ORBIT_NOTES.acc],
    ['Base rate', P(d.base_rate), ORBIT_NOTES.base],
    ['Baseline accuracy', P(b.accuracy), ORBIT_NOTES.basel]
  ];
  return L.filter(x => x[1] !== null);
}
function orbitHtml(list) {
  if (list.length < 4) return '';
  const tone = ['gold', 'cream', 'mid', 'cream', 'dark', 'gold', 'cream', 'mid'];
  const first = list[0], m = String(first[1]).match(/^(-?\d+(?:\.(\d+))?)(%?)/) || [];
  const drips = [[40, 70], [130, 36], [210, 92], [330, 50], [420, 28], [520, 80], [640, 44], [740, 100], [860, 56], [960, 34], [1060, 84], [1170, 48], [1280, 72], [1370, 40]];
  return `<section class="orbit" id="orbit" aria-label="Model scorecard">
    <div class="orbit-sticky">
      <svg class="drip" viewBox="0 0 1440 140" preserveAspectRatio="none" aria-hidden="true"><rect width="1440" height="36" fill="#E7DEC5"/>${drips.map(([x, h]) => `<rect x="${x}" width="28" height="${h}" rx="14" fill="#E7DEC5"/>`).join('')}</svg>
      <div class="orbit-center"><p class="lbl">MODEL SCORECARD</p><b id="orbit-num" data-val="${m[1] || 0}" data-dec="${m[2] ? m[2].length : 0}" data-suf="${m[3] || ''}">${esc(first[1])}</b><span>${esc(first[0])}</span></div>
      ${list.map((x, i) => `<article class="ocard ${tone[i % tone.length]}"><span class="lbl">${esc(x[0])}</span><b>${esc(x[1])}</b><p>${esc(x[2])}</p></article>`).join('')}
      <p class="orbit-hint">Scroll to open the scorecard</p>
    </div>
  </section>`;
}

async function loadLab() {
  if (labLoaded || labLoading) return;
  labLoading = true;
  const body = $('#lab-body');
  try {
    const d = await api('/model-lab');
    const hl = d.headline_2017 || {};
    const auc = findNum(hl, /auc/i) ?? findNum(d, /auc/i);
    const prec10 = hl.precision_top10 ?? d.precision;
    const cm = Array.isArray(d.confusion_matrix) ? d.confusion_matrix : null;
    const f = (r, c) => cm ? Math.round(cm[r][c] / Math.max(1, cm[r][0] + cm[r][1]) * 100) : 0;
    body.innerHTML = `
      <div class="kpis">
        <div class="kpi gold"><span class="lbl">Precision top 10%</span><b>${prec10 != null ? esc(fmtMetric('precision', prec10)) : '—'}</b><small>Share of the riskiest 10% that really became zombies</small></div>
        <div class="kpi dark"><span class="lbl">Recall</span><b>${d.recall != null ? esc(fmtMetric('recall', d.recall)) : '—'}</b><small>Share of real zombies it caught at the At risk cut-off</small></div>
        <div class="kpi mid"><span class="lbl">ROC-AUC</span><b>${auc != null ? auc.toFixed(3) : '—'}</b><small>0.5 is a coin flip, 1.0 is perfect</small></div>
        <div class="kpi light"><span class="lbl">Last Trained</span><b style="font-size:clamp(1.6rem,2.4vw,2.2rem)">${esc(d.last_trained ? humanDate(d.last_trained, true) : '—')}</b>${d.trained_through ? `<small>Data through ${esc(humanDate(d.trained_through, true))}</small>` : ''}</div>
      </div>

      <div class="two">
        <div class="card">
          <h3>Confusion Matrix</h3>
          <p class="muted" style="margin:0;font-size:16px">Per 1,000 coin-months in the ${esc(String(d.test_year ?? 'test').split(' ')[0])} test year.</p>
          ${cm ? `<div class="cm">
            <div></div><div class="ax">Predicted calm</div><div class="ax">Predicted zombie</div>
            <div class="ax">Actually fine</div><div class="cell good" style="--fill:${f(0, 0)}%"><b>${esc(cm[0][0])}</b>Correctly left alone<small>${f(0, 0)}% of row</small></div><div class="cell bad" style="--fill:${f(0, 1)}%"><b>${esc(cm[0][1])}</b>False alarms<small>${f(0, 1)}% of row</small></div>
            <div class="ax">Became zombie</div><div class="cell bad" style="--fill:${f(1, 0)}%"><b>${esc(cm[1][0])}</b>Missed<small>${f(1, 0)}% of row</small></div><div class="cell good" style="--fill:${f(1, 1)}%"><b>${esc(cm[1][1])}</b>Correctly flagged<small>${f(1, 1)}% of row</small></div>
          </div>` : '<p class="muted">Confusion matrix not available.</p>'}
          ${d.accuracy_warning ? `<div class="callout"><b>Read the accuracy carefully.</b> ${esc(d.accuracy_warning)}</div>` : ''}
          ${d.confusion_note ? `<div class="callout"><b>About this matrix.</b> ${esc(d.confusion_note)}</div>` : ''}
        </div>
        <div class="card">
          <h3>Better than guessing?</h3>
          <p class="muted" style="margin:0 0 14px;font-size:16px">The model against a lazy rule that never flags a coin.</p>
          ${guessTable(d) || '<p class="muted">No baseline was returned.</p>'}
        </div>
      </div>

      ${orbitHtml(orbitMetrics(d, auc))}

      <div class="card tr-card"><h3>Technical Record</h3><div class="tr-sections">${techRecord(d)}</div></div>
      <div class="card lab-card"><h3>Model comparison, tested on ${esc(String(d.test_year ?? '2017').split(' ')[0])}</h3>${tableHtml(d.models_2017)}</div>
      <div class="card lab-card"><h3>Rolling-window average</h3>${tableHtml(d.models_rolling_average)}</div>
      <div class="lab-imgs">
        <div class="card"><h3>Rolling comparison</h3><img src="/model-lab/chart/rolling_comparison" alt="Rolling comparison of models over time" loading="lazy"></div>
        <div class="card"><h3>Feature importance</h3><img src="/model-lab/chart/feature_importance" alt="Which signals the model relies on most" loading="lazy"></div>
      </div>`;
    initLabMotion(body);
    initOrbit(body);
    labLoaded = true;
  } catch (e) {
    body.innerHTML = `<div class="report-error"><b>Could not load the Model Lab.</b><p>${esc(e.message)}</p></div>`;
  } finally { labLoading = false; }
}

function initOrbit(body) {
  const sec = $('#orbit', body);
  if (!sec) return;
  const sticky = $('.orbit-sticky', sec), cards = $$('.ocard', sec), n = cards.length;
  const ctr = $('.orbit-center', sec), num = $('#orbit-num', sec), drip = $('.drip', sec);
  const hint = $('.orbit-hint', sec);
  const mq = window.matchMedia('(max-width:860px)');
  const cl = v => Math.max(0, Math.min(1, v)), lerp = (a, b, t) => a + (b - a) * t;
  const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  const end = parseFloat(num.dataset.val), dec = +num.dataset.dec, suf = num.dataset.suf, shown = num.textContent;
  let queued = false;
  function update() {
    queued = false;
    if (mq.matches || reduce) {
      sec.classList.add('static');
      cards.forEach(c => { c.style.transform = ''; c.style.zIndex = ''; });
      ctr.style.cssText = ''; num.textContent = shown;
      return;
    }
    sec.classList.remove('static');
    const r = sec.getBoundingClientRect(), top = parseFloat(getComputedStyle(sticky).top) || 0;
    const total = Math.max(1, r.height - sticky.offsetHeight);
    const p = cl((top - r.top) / total);
    const a = ease(cl(p / 0.3)), b = ease(cl((p - 0.3) / 0.5));
    const W = sticky.clientWidth, H = sticky.clientHeight;
    const rx = Math.min(W * 0.4, 560), ry = H * 0.35;
    cards.forEach((c, i) => {
      const m = i - (n - 1) / 2;
      let x = lerp(0, m * 30, a), y = lerp(H * 0.2 + i * 2, H * 0.2 + Math.abs(m) * 10, a);
      let rot = lerp(i % 2 ? 2 : -2, m * 9, a), sc = lerp(0.9, 1, a);
      const th = i / n * Math.PI * 2 - Math.PI / 2;
      x = lerp(x, Math.cos(th) * rx, b); y = lerp(y, Math.sin(th) * ry, b);
      rot = lerp(rot, Math.cos(th) * 10, b); sc = lerp(sc, 0.9, b);
      c.style.transform = `translate(-50%,-50%) translate(${x.toFixed(1)}px,${y.toFixed(1)}px) rotate(${rot.toFixed(1)}deg) scale(${sc.toFixed(3)})`;
      c.style.zIndex = n - i;
    });
    ctr.style.opacity = b.toFixed(3);
    ctr.style.transform = `translate(-50%,-50%) scale(${(0.85 + 0.15 * b).toFixed(3)})`;
    num.textContent = (end * b).toFixed(dec) + suf;
    hint.style.opacity = (1 - Math.min(1, p * 5)).toFixed(2);
    drip.style.transform = `translateY(${(-p * 160).toFixed(1)}%)`;
  }
  const queue = () => { if (!queued) { queued = true; requestAnimationFrame(update); } };
  window.addEventListener('scroll', queue, { passive: true });
  window.addEventListener('resize', queue);
  if (mq.addEventListener) mq.addEventListener('change', queue);
  update();
}

function initLabMotion(body) {
  // metric ribbon built from the cards already on screen
  const bits = $$('.kpi', body).map(k => `${$('.lbl', k).textContent.trim()}  ${$('b', k).textContent.trim()}`);
  const track = bits.concat(bits).concat(bits).concat(bits).map(t => `<span>${esc(t)}</span>`).join('');
  $('.kpis', body).insertAdjacentHTML('beforebegin', `<div class="marq" aria-hidden="true"><div class="marq-track">${track}</div></div>`);
  if (reduce) { $$('.cm', body).forEach(c => c.classList.add('in')); return; }
  // pointer glow on KPI cards
  $$('.kpi', body).forEach(k => k.addEventListener('pointermove', e => {
    const r = k.getBoundingClientRect();
    k.style.setProperty('--gx', ((e.clientX - r.left) / r.width * 100).toFixed(0) + '%');
    k.style.setProperty('--gy', ((e.clientY - r.top) / r.height * 100).toFixed(0) + '%');
  }));
  // FIX: chart images are no longer reveal targets (they stayed invisible); their parent cards still animate.
  const targets = $$('.kpi, .lab .card, .callout', body);
  const sib = new Map();
  targets.forEach(el => { const n = sib.get(el.parentElement) || 0; sib.set(el.parentElement, n + 1); el.style.setProperty('--d', (n * 90) + 'ms'); el.classList.add('rv'); });
  $$('.cm', body).forEach(c => c.classList.add('cm-anim'));
  document.body.classList.add('lab-motion');
  const io = new IntersectionObserver(es => es.forEach(en => {
    if (!en.isIntersecting) return;
    io.unobserve(en.target);
    en.target.classList.add('in');
    if (en.target.classList.contains('kpi')) countUp($('b', en.target));
    $$('.cm', en.target).forEach(c => c.classList.add('in'));
    $$('tbody tr, .chip', en.target).forEach((r, i) => { r.style.setProperty('--ri', Math.min(i, 14) * 40 + 'ms'); r.classList.add('rise'); });
  }), { threshold: 0.12 });
  targets.forEach(t => io.observe(t));
}
function countUp(el) {
  if (!el || !window.gsap || el.closest('.light')) return;
  const m = el.textContent.trim().match(/^(-?\d+(?:\.(\d+))?)(%?)$/);
  if (!m) return;
  const end = parseFloat(m[1]), dec = m[2] ? m[2].length : 0, suf = m[3], o = { v: 0 };
  gsap.to(o, { v: end, duration: 1.3, ease: 'power2.out', onUpdate: () => { el.textContent = o.v.toFixed(dec) + suf; }, onComplete: () => { el.textContent = end.toFixed(dec) + suf; } });
}

/* ---------- crypto coroner ---------- */
let chatReady = false, chatBusy = false;
function updateCase() {
  const c = $('#case-card'), d = currentPrediction;
  if (!d) {
    c.innerHTML = `<p class="eyebrow">CURRENT CASE</p><h3>No case open</h3><p>Investigate a coin from the Overview or the Galaxy and the Coroner will talk about it.</p>
      <button class="pill pill-gold" id="case-go">INVESTIGATE A COIN</button>`;
    $('#case-go').addEventListener('click', () => { switchTab('overview'); $('#search-input').focus(); });
    return;
  }
  const zombie = d.already_zombie === true;
  c.innerHTML = `<p class="eyebrow">CURRENT CASE</p><h3>${esc(d.coin)}</h3>${badge(d.status)}
    <dl>
      <div><dt>Exit risk</dt><dd>${esc(d.risk_score)} / 100</dd></div>
      <div><dt>6-month zombie chance</dt><dd>${zombie ? 'Already a zombie' : (Number(d.zombie_probability) * 100).toFixed(1) + '%'}</dd></div>
      <div><dt>Death pattern</dt><dd>${esc(d.death_pattern || 'None (Healthy)')}</dd></div>
      <div><dt>Data as of</dt><dd>${esc(d.data_as_of)}</dd></div>
      <div><dt>Source</dt><dd>${d.source === 'live' ? 'Live, experimental' : 'Dataset'}</dd></div>
    </dl>
    <button class="pill pill-dark" id="case-report" style="background:var(--cream);color:var(--ink)">VIEW FULL REPORT</button>`;
  $('#case-report').addEventListener('click', () => { switchTab('overview', { scroll: false }); $('#report-zone').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' }); });
}
function addBubble(text, who, cls = '') {
  const log = $('#chat-log'), b = document.createElement('div');
  b.className = `bub ${who} ${cls}`; b.textContent = text; log.appendChild(b);
  log.scrollTop = log.scrollHeight; return b;
}
function setSuggestions(list) {
  const box = $('#chat-suggestions');
  box.innerHTML = '';
  (list || []).slice(0, 6).forEach(s => {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = s;
    b.addEventListener('click', () => sendChat(s)); box.appendChild(b);
  });
}
function initChat() {
  if (chatReady) return;
  chatReady = true;
  addBubble("Hello, I'm the Crypto Coroner. Ask me what a zombie coin is, how to read a verdict, or about the coin you're investigating. I explain activity patterns and never give investment advice.", 'bot');
  setSuggestions(['What is a zombie coin?', 'How accurate is this?', 'What does liquidity mean?']);
  $('#chat-form').addEventListener('submit', e => { e.preventDefault(); const t = $('#chat-text'); const m = t.value.trim(); if (m) { t.value = ''; sendChat(m); } });
}
async function sendChat(message) {
  if (chatBusy) return;
  chatBusy = true; $('#chat-send').disabled = true;
  addBubble(message, 'me');
  const typing = addBubble('...', 'bot', 'typing');
  const payload = { message };
  if (currentCoinId) payload.coin_id = currentCoinId;
  try {
    const r = await api('/chat', { method: 'POST', body: JSON.stringify(payload) });
    typing.remove();
    addBubble(r.reply, 'bot');
    setSuggestions(r.suggestions);
  } catch (e) {
    typing.remove();
    addBubble(e.message, 'bot', 'err');
  } finally {
    chatBusy = false; $('#chat-send').disabled = false; $('#chat-text').focus();
  }
}

/* ---------- boot ---------- */
const start = (location.hash || '#overview').slice(1);
document.fonts && document.fonts.ready ? document.fonts.ready.then(() => moveUnderline(false)) : null;
moveUnderline(false);
switchTab(views[start] ? start : 'overview', { scroll: false });
})();
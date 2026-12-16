// Pestaña «Constelación DTC» del Analizador D2C Starlink: satélites Starlink Direct-to-Cell con los elementos orbitales
// oficiales (CelesTrak / Space-Track, SGP4 en el servidor: app/constelacion.py).
// El servidor manda la posición TEME de cada satélite en dos instantes (t y t+dt); aquí se interpola sobre la
// órbita (slerp) y se gira con la hora sidérea, para mover los satélites suavemente a cualquier velocidad.
// Mapa 2D (Mercator, fondo negro, continentes y fronteras de Natural Earth) y globo 3D (ortográfico) dibujados en
// canvas, sin internet. Trazas en blanco.
(function () {
  const $ = s => document.querySelector(s);
  const RAD = Math.PI / 180, DEG = 180 / Math.PI, WE = 7.2921158553e-5, RT = 6371.0, A_WGS = 6378.137, E2 = 0.00669437999014;
  const fmt = (v, d = 1) => v == null || !isFinite(v) ? '—' : Number(v).toFixed(d).replace('.', ',').replace('-', '−');
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const api = async (r, body) => { const x = await fetch(r, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    const d = await x.json().catch(() => ({ error: 'respuesta inválida' })); if (!x.ok) throw new Error(d.error || x.statusText); return d; };
  const LS = { get(k, d) { try { const v = localStorage.getItem('cons:' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('cons:' + k, JSON.stringify(v)); } catch (e) { /* */ } } };
  // En pantalla SIEMPRE hora de Perú (Lima = UTC−5, sin horario de verano), sea cual sea la zona de la PC. Los cálculos de
  // la órbita usan el tiempo Unix (UTC) por dentro. Ver js/hora.js.
  const { hora: horaPeru, fecha: fechaPeru, fechaHora: fechaHoraPeru, larga: fechaLarga, deTexto: peruATiempo } = window.HoraPeru;
  const deISO = e => e ? Date.parse(/Z$|[+-]\d\d:\d\d$/.test(e) ? e : e.slice(0, 23) + 'Z') / 1000 : NaN;

  // ---------------- estado ----------------
  const S = {
    activo: false, lista: null, ver: -1, info: null, obs: null, fc: 1965,
    pos: null, pidiendo: false, mundo: null, rutas2d: null,
    t: Date.now() / 1000, vel: 1, play: true, modo: 'vivo', tSesion: null, sesionCorre: false,
    vista: LS.get('vista', '2d'), filtro: LS.get('filtro', 'todos'), elevMin: LS.get('elev', 25),
    capas: Object.assign({ trazas: true, huella: true, noche: true, fronteras: true, etiquetas: true, alcance: true, reticula: true }, LS.get('capas', {})),
    sel: null, det: null, traza: null, pidTraza: false, ident: null, colEnb: () => '#c9a3ff',
    m2: { z: 3, c: [-16.4, -71.5] }, g3: { lon: -72, lat: -14, r: 0.235 },
    ultT: performance.now(), sucio: true, pts: [], cur: null,
  };
  let A = null;   // arrays calculados para S.t

  // ---------------- datos ----------------
  async function cargarMundo() {
    if (S.mundo) return; try { S.mundo = await (await fetch('/mundo.json')).json(); } catch (e) { S.mundo = { tierra50: [], tierra110: [], fronteras: [] }; }
    // rutas del 2D en coordenadas de mundo (Mercator, zoom 0 = 256 px)
    // longitudes «desenrolladas» (sin saltos de 360° en el antimeridiano: p. ej. Fiji), así no salen rayas que crucen el mapa
    // Cada anillo se recentra (su centro en −180…180): lo que pasa de 180° (Chukotka) se ve en el borde izquierdo con
    // la copia desplazada un mundo. Los que rodean el polo (Antártida: dan una vuelta entera) se dejan como vienen.
    const mk = (anillos, cerrar) => { const p = new Path2D(); for (const r of anillos) {
      const u = [r[0]]; for (let k = 2; k < r.length; k += 2) u.push(r[k] + 360 * Math.round((u[u.length - 1] - r[k]) / 360));
      let lon = u; if (Math.abs(u[u.length - 1] - u[0]) > 180) lon = r.filter((_, k) => k % 2 === 0);
      else { const c = (Math.min(...u) + Math.max(...u)) / 2, d = -360 * Math.round(c / 360); if (d) lon = u.map(v => v + d); }
      for (let k = 0; k < lon.length; k++) { const [x, y] = merc(r[2 * k + 1], lon[k], 0); k ? p.lineTo(x, y) : p.moveTo(x, y); } if (cerrar) p.closePath(); } return p; };
    S.rutas2d = { tierra: mk(S.mundo.tierra50, true), fronteras: mk(S.mundo.fronteras, false) };
    // globo: vectores unitarios de cada vértice (una vez); cada cuadro solo los gira con una matriz 3x3
    const vec = anillos => anillos.map(r => { const v = new Float32Array(r.length / 2 * 3);
      for (let k = 0, j = 0; k < r.length; k += 2, j += 3) { const f = r[k + 1] * RAD, l = r[k] * RAD; v[j] = Math.cos(f) * Math.cos(l); v[j + 1] = Math.cos(f) * Math.sin(l); v[j + 2] = Math.sin(f); } return v; });
    S.vec3d = { t50: vec(S.mundo.tierra50), t110: vec(S.mundo.tierra110), fr: vec(S.mundo.fronteras) };
    S.sucio = true;
  }
  async function cargarLista() {
    const d = await api('/api/cons/lista'); const n = d.sats.length;
    S.lista = { n, norad: d.sats.map(s => s[0]), nombre: d.sats.map(s => s[1]), inc: d.sats.map(s => s[3]), alt: d.sats.map(s => s[4]),
      epoca: d.sats.map(s => s[5]), cospar: d.sats.map(s => s[6]), idx: new Map(d.sats.map((s, i) => [s[0], i])) };
    S.ver = d.ver; S.pos = null; A = null; tablaCatalogo();
  }
  async function cargarInfo() {
    try { S.info = await api('/api/cons/info'); } catch (e) { return; }
    S.obs = S.info.observador; S.fc = S.info.fc_mhz || S.fc;
    if (S.info.ver !== S.ver) await cargarLista();
    pintarCatalogo();
  }
  async function pedirPos(t) {
    if (S.pidiendo || !S.lista) return; S.pidiendo = true;
    const dt = Math.max(2, Math.min(900, Math.abs(S.vel) * 1.5));
    const t0 = S.vel < 0 ? t - dt : t;
    try {
      const r = await fetch(`/api/cons/pos?t=${t0}&dt=${dt}`); if (!r.ok) throw new Error();
      const ver = +r.headers.get('X-Ver');
      if (ver !== S.ver) { S.pidiendo = false; await cargarLista(); return; }
      S.pos = { tA: +r.headers.get('X-T'), dt, gm: +r.headers.get('X-Gmst'), b: new Float32Array(await r.arrayBuffer()) };
      S.sucio = true;
    } catch (e) { /* reintenta en el siguiente cuadro */ }
    S.pidiendo = false;
  }

  // ---------------- geometría ----------------
  function obsECEF() { const o = S.obs; if (!o) return null; const la = o.lat * RAD, lo = o.lon * RAD, n = A_WGS / Math.sqrt(1 - E2 * Math.sin(la) ** 2), h = (o.alt || 0) / 1000;
    return { p: [(n + h) * Math.cos(la) * Math.cos(lo), (n + h) * Math.cos(la) * Math.sin(lo), (n * (1 - E2) + h) * Math.sin(la)],
      e: [-Math.sin(lo), Math.cos(lo), 0], n: [-Math.sin(la) * Math.cos(lo), -Math.sin(la) * Math.sin(lo), Math.cos(la)], u: [Math.cos(la) * Math.cos(lo), Math.cos(la) * Math.sin(lo), Math.sin(la)] }; }
  function calcular() {   // posiciones de todos en S.t
    const P = S.pos, L = S.lista; if (!P || !L || P.b.length !== L.n * 6) { A = null; return; }
    const n = L.n, f = (S.t - P.tA) / P.dt, th = P.gm + WE * (S.t - P.tA), c = Math.cos(th), s = Math.sin(th), b = P.b, O = obsECEF();
    if (!A || A.n !== n) A = { n, lat: new Float32Array(n), lon: new Float32Array(n), alt: new Float32Array(n), el: new Float32Array(n), az: new Float32Array(n), rng: new Float32Array(n), ok: new Uint8Array(n) };
    for (let i = 0; i < n; i++) {
      const ax = b[i * 6], ay = b[i * 6 + 1], az = b[i * 6 + 2], bx = b[i * 6 + 3], by = b[i * 6 + 4], bz = b[i * 6 + 5];
      if (!isFinite(ax) || !isFinite(bx)) { A.ok[i] = 0; continue; }
      const ra = Math.hypot(ax, ay, az), rb = Math.hypot(bx, by, bz), w = Math.acos(Math.max(-1, Math.min(1, (ax * bx + ay * by + az * bz) / (ra * rb))));
      let px, py, pz;
      if (w < 1e-6) { px = ax + (bx - ax) * f; py = ay + (by - ay) * f; pz = az + (bz - az) * f; }
      else { const sw = Math.sin(w), s1 = Math.sin((1 - f) * w) / sw, s2 = Math.sin(f * w) / sw, r = ra + (rb - ra) * f;
        px = (s1 * ax / ra + s2 * bx / rb) * r; py = (s1 * ay / ra + s2 * by / rb) * r; pz = (s1 * az / ra + s2 * bz / rb) * r; }
      const x = c * px + s * py, y = -s * px + c * py, z = pz;      // TEME -> ECEF
      const p = Math.hypot(x, y), la = Math.atan2(z, p * (1 - E2)), nn = A_WGS / Math.sqrt(1 - E2 * Math.sin(la) ** 2);
      A.lat[i] = la * DEG; A.lon[i] = Math.atan2(y, x) * DEG; A.alt[i] = p / Math.cos(la) - nn; A.ok[i] = 1;
      if (O) { const dx = x - O.p[0], dy = y - O.p[1], dz = z - O.p[2], rg = Math.hypot(dx, dy, dz);
        const de = dx * O.e[0] + dy * O.e[1], dn = dx * O.n[0] + dy * O.n[1] + dz * O.n[2], du = dx * O.u[0] + dy * O.u[1] + dz * O.u[2];
        A.el[i] = Math.asin(du / rg) * DEG; A.az[i] = (Math.atan2(de, dn) * DEG + 360) % 360; A.rng[i] = rg; }
      else { A.el[i] = -90; A.rng[i] = NaN; }
    }
  }
  function sol(t) {   // punto subsolar (baja precisión, ~0,1°)
    const d = t / 86400 + 2440587.5 - 2451545.0, g = (357.529 + 0.98560028 * d) * RAD, q = 280.459 + 0.98564736 * d;
    const L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * RAD, e = (23.439 - 3.6e-7 * d) * RAD;
    const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)), dec = Math.asin(Math.sin(e) * Math.sin(L));
    const gm = (280.46061837 + 360.98564736629 * d) * RAD; let lon = (ra - gm) * DEG; lon = ((lon + 540) % 360) - 180;
    return { lat: dec * DEG, lon };
  }
  function destino(lat, lon, brg, ang) {   // ang: ángulo central (rad)
    const f1 = lat * RAD, l1 = lon * RAD, b = brg * RAD; const f2 = Math.asin(Math.sin(f1) * Math.cos(ang) + Math.cos(f1) * Math.sin(ang) * Math.cos(b));
    return [f2 * DEG, (l1 + Math.atan2(Math.sin(b) * Math.sin(ang) * Math.cos(f1), Math.cos(ang) - Math.sin(f1) * Math.sin(f2))) * DEG]; }
  // ángulo central desde el subpunto hasta donde el satélite (altura h) se ve a elevación el
  const angHuella = (h, el) => Math.acos(RT / (RT + h) * Math.cos(el * RAD)) - el * RAD;
  function circulo(lat, lon, ang, n = 120) { const o = []; for (let k = 0; k <= n; k++) o.push(destino(lat, lon, k * 360 / n, ang)); return o; }

  // ---------------- proyecciones ----------------
  function merc(lat, lon, z) { const s = 256 * Math.pow(2, z), la = Math.max(-85.05, Math.min(85.05, lat)) * RAD;
    return [(lon + 180) / 360 * s, (0.5 - Math.log(Math.tan(Math.PI / 4 + la / 2)) / (2 * Math.PI)) * s]; }
  function mercInv(x, y, z) { const s = 256 * Math.pow(2, z); return [Math.atan(Math.sinh(Math.PI * (1 - 2 * y / s))) * DEG, x / s * 360 - 180]; }
  function orto(lat, lon, r) {  // r: radio relativo a la Tierra. Devuelve [x, y, z, visible]
    const g = S.g3, f = lat * RAD, l = (lon - g.lon) * RAD, f0 = g.lat * RAD;
    const x = Math.cos(f) * Math.sin(l) * r, y = (Math.cos(f0) * Math.sin(f) - Math.sin(f0) * Math.cos(f) * Math.cos(l)) * r,
      z = (Math.sin(f0) * Math.sin(f) + Math.cos(f0) * Math.cos(f) * Math.cos(l)) * r;
    return [x, y, z, z > 0 || x * x + y * y > 1]; }

  // ---------------- lienzo ----------------
  const cv = $('#c-lienzo'); let W = 0, H = 0, dpr = 1;
  function ajustar() { const r = cv.getBoundingClientRect(); dpr = window.devicePixelRatio || 1; W = r.width; H = r.height;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); } S.sucio = true; }
  function visibleFiltro(i) {
    if (!A || !A.ok[i]) return false;
    if (S.filtro === 'visibles') return A.el[i] >= 0;
    if (S.filtro === 'sesion') return candidatos().has(S.lista.norad[i]);
    return true; }
  function candidatos() { const m = new Map(); for (const e of ((S.ident || {}).enbs || [])) for (const c of e.candidatos) if (!m.has(c.norad)) m.set(c.norad, e); return m; }
  function mejores() { const m = new Map(); for (const e of ((S.ident || {}).enbs || [])) if (e.mejor != null) m.set(e.mejor, e); return m; }

  function dibujar() {
    if (!S.activo) return; if (!W) ajustar();
    const g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.fillStyle = '#020c14'; g.fillRect(0, 0, W, H);
    S.pts = [];
    if (S.vista === '3d') dibujar3d(g); else dibujar2d(g);
    hud();
  }
  // ---- 2D ----
  // 2D acotado como un mapa profesional: un solo mundo (sin copias a los lados), latitudes ±LAT_MAX, y nunca más
  // lejos de lo que llena el recuadro (sin franjas vacías). Se aplica tras cada zoom/arrastre y en cada cuadro.
  const LAT_MAX = 78;
  function zMin() { const fr = (merc(-LAT_MAX, 0, 0)[1] - merc(LAT_MAX, 0, 0)[1]) / 256; return Math.log2(Math.max(W, H / fr) / 256); }
  function limitar2d() {
    const m = S.m2; m.z = Math.max(zMin(), Math.min(12, m.z)); const mundo = 256 * Math.pow(2, m.z);
    let [cx, cy] = merc(m.c[0], m.c[1], m.z); const yA = merc(LAT_MAX, 0, m.z)[1], yB = merc(-LAT_MAX, 0, m.z)[1];
    cx = Math.max(W / 2, Math.min(mundo - W / 2, cx)); cy = Math.max(yA + H / 2, Math.min(yB - H / 2, cy)); m.c = mercInv(cx, cy, m.z); }
  function dibujar2d(g) {
    limitar2d();
    const m = S.m2, z = m.z, s = Math.pow(2, z), [cx, cy] = merc(m.c[0], m.c[1], z), mundo = 256 * s;
    const P = (lat, lon) => { const [x, y] = merc(lat, lon, z); return [x - cx + W / 2, y - cy + H / 2]; };
    const copias = [W / 2 - cx];
    if (S.rutas2d) {
      for (const ox of [copias[0] - mundo, copias[0], copias[0] + mundo]) {
        g.save(); g.setTransform(dpr * s, 0, 0, dpr * s, dpr * ox, dpr * (H / 2 - cy));
        g.fillStyle = '#0e2a3a'; g.fill(S.rutas2d.tierra); g.lineWidth = 1 / s; g.strokeStyle = '#2c6580'; g.stroke(S.rutas2d.tierra);
        if (S.capas.fronteras) { g.strokeStyle = '#1d4a5e'; g.lineWidth = 0.8 / s; g.setLineDash([3 / s, 3 / s]); g.stroke(S.rutas2d.fronteras); g.setLineDash([]); }
        g.restore(); }
    }
    // noche
    if (S.capas.noche) { const so = sol(S.t), polo = so.lat > 0 ? -85 : 85, tdec = Math.tan(so.lat * RAD) || 1e-6;
      for (const ox of copias) { g.beginPath(); for (let lo = -180; lo <= 180; lo += 2) { const la = Math.atan(-Math.cos((lo - so.lon) * RAD) / tdec) * DEG; const [x, y] = merc(la, lo, z); g.lineTo(x + ox, y + H / 2 - cy); }
        const [x1, y1] = merc(polo, 180, z), [x0, y0] = merc(polo, -180, z); g.lineTo(x1 + ox, y1 + H / 2 - cy); g.lineTo(x0 + ox, y0 + H / 2 - cy); g.closePath();
        g.fillStyle = 'rgba(0,0,0,0.5)'; g.fill();
        // línea del terminador (día/noche): sobre el océano negro la sombra no se ve, la línea sí
        g.beginPath(); for (let lo = -180; lo <= 180; lo += 2) { const la = Math.atan(-Math.cos((lo - so.lon) * RAD) / tdec) * DEG; const [x, y] = merc(la, lo, z); lo > -180 ? g.lineTo(x + ox, y + H / 2 - cy) : g.moveTo(x + ox, y + H / 2 - cy); }
        g.strokeStyle = 'rgba(245,185,74,.35)'; g.lineWidth = 1; g.setLineDash([2, 4]); g.stroke(); g.setLineDash([]); }
      const [sx, sy] = P(so.lat, so.lon); g.fillStyle = '#f5b94a'; g.beginPath(); g.arc(sx, sy, 4, 0, 7); g.fill(); }
    // retícula
    if (S.capas.reticula) { const [la1, lo1] = mercInv(cx - W / 2, cy + H / 2, z), [la2, lo2] = mercInv(cx + W / 2, cy - H / 2, z);
      const paso = [0.5, 1, 2, 5, 10, 15, 30].find(p => (lo2 - lo1) / p <= 12) || 30; g.strokeStyle = '#0a2433'; g.lineWidth = 1; g.font = '10.5px system-ui'; g.fillStyle = '#5f8799';
      for (let lo = Math.ceil(lo1 / paso) * paso; lo <= lo2; lo += paso) { const x = merc(0, lo, z)[0] - cx + W / 2; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); g.fillText(fmt(((lo + 540) % 360) - 180, paso < 1 ? 1 : 0) + '°', x + 3, H - 5); }
      for (let la = Math.ceil(Math.max(-80, la1) / paso) * paso; la <= Math.min(80, la2); la += paso) { const y = merc(la, 0, z)[1] - cy + H / 2; g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); g.fillText(fmt(la, paso < 1 ? 1 : 0) + '°', 5, y - 3); } }
    const linea = (pts, cerrar) => { g.beginPath(); let prev = null; for (const [la, lo] of pts) { const [x, y] = P(la, lo); if (prev && Math.abs(x - prev[0]) > mundo / 2) g.moveTo(x, y); else if (prev) g.lineTo(x, y); else g.moveTo(x, y); prev = [x, y]; } if (cerrar) g.closePath(); };
    // alcance del observador: donde un satélite DTC (~360 km) se ve por encima de la elevación mínima
    if (S.obs && S.capas.alcance) { linea(circulo(S.obs.lat, S.obs.lon, angHuella(360, S.elevMin))); g.strokeStyle = 'rgba(47,208,240,.6)'; g.setLineDash([6, 5]); g.lineWidth = 1.2; g.stroke(); g.setLineDash([]); }
    // traza del seleccionado (blanca): pasada tenue, futura intensa, marcas cada 5 min
    dibujarTraza(g, P, mundo);
    // huella del seleccionado
    const i = selIdx();
    if (i != null && A && A.ok[i] && S.capas.huella) { linea(circulo(A.lat[i], A.lon[i], angHuella(A.alt[i], S.elevMin))); g.fillStyle = 'rgba(255,255,255,.06)'; g.fill(); g.strokeStyle = 'rgba(255,255,255,.7)'; g.lineWidth = 1.2; g.setLineDash([4, 4]); g.stroke(); g.setLineDash([]); }
    satelites(g, (la, lo) => [...P(la, lo), true], z >= 5.5);
    observador(g, P);
  }
  function dibujarTraza(g, P, mundo) {
    const T = S.traza; if (!T || !S.capas.trazas || T.norad !== S.sel) return;
    const dtNow = S.t - T.t; let prev = null;
    const seg = (pasado) => { g.beginPath(); prev = null; for (const p of T.puntos) { const fut = p[0] >= dtNow; if (fut === pasado) { prev = null; continue; }
      const [x, y, v] = P(p[1], p[2], (p[3] + RT) / RT); if (v === false || (prev && mundo && Math.abs(x - prev[0]) > mundo / 2)) { prev = v === false ? null : [x, y]; if (v !== false) g.moveTo(x, y); continue; }
      prev ? g.lineTo(x, y) : g.moveTo(x, y); prev = [x, y]; } };
    seg(true); g.strokeStyle = 'rgba(255,255,255,.38)'; g.lineWidth = 1.4; g.setLineDash([5, 4]); g.stroke(); g.setLineDash([]);
    seg(false); g.strokeStyle = '#ffffff'; g.lineWidth = 1.8; g.stroke();
    // marcas cada 5 min (rel. a la hora actual)
    g.font = '10.5px system-ui'; g.fillStyle = '#ffffff';
    for (const p of T.puntos) { const rel = p[0] - dtNow; if (Math.abs(rel) < 1 || Math.abs((Math.round(rel / 300) * 300) - rel) > T.paso_s / 2 || Math.abs(rel) < 60) continue;
      const [x, y, v] = P(p[1], p[2], (p[3] + RT) / RT); if (v === false) continue; g.beginPath(); g.arc(x, y, 2.6, 0, 7); g.fill();
      g.fillText((rel > 0 ? '+' : '−') + Math.round(Math.abs(rel) / 60) + ' min', x + 5, y - 4); }
  }
  function satelites(g, P, etiquetasTodas) {
    if (!A) return; const L = S.lista, best = mejores(), cand = candidatos(), si = selIdx();
    for (let i = 0; i < L.n; i++) {
      if (!visibleFiltro(i)) continue; const [x, y, v] = P(A.lat[i], A.lon[i], (A.alt[i] + RT) / RT);
      if (v === false || x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const el = A.el[i], serv = el >= S.elevMin, sobre = el >= 0;
      g.fillStyle = serv ? '#2fd0f0' : (sobre ? '#a9d3e3' : '#4d6b7b'); const r = serv ? 3.6 : (sobre ? 3 : 2.2);
      g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
      const e = best.get(L.norad[i]) || (cand.has(L.norad[i]) ? null : null);
      if (e) { g.strokeStyle = S.colEnb(String(e.enb)); g.lineWidth = 2.2; g.beginPath(); g.arc(x, y, 8, 0, 7); g.stroke();
        g.fillStyle = S.colEnb(String(e.enb)); g.font = '600 11.5px system-ui'; g.fillText(`eNB ${e.enb}${e.confianza === 'alta' ? '' : ' ?'}`, x + 10, y + 14); }
      else if (cand.has(L.norad[i]) && S.filtro === 'sesion') { g.strokeStyle = 'rgba(201,163,255,.6)'; g.lineWidth = 1; g.beginPath(); g.arc(x, y, 6, 0, 7); g.stroke(); }
      if (S.capas.etiquetas && (serv || etiquetasTodas) && i !== si) { g.fillStyle = serv ? '#bdf1ff' : '#8fb4c4'; g.font = '10.5px system-ui'; g.fillText(L.nombre[i].replace('STARLINK-', 'SL-').replace(' [DTC]', ''), x + 6, y - 5); }
      S.pts.push([x, y, i]);
    }
    if (si != null && A.ok[si]) { const [x, y, v] = P(A.lat[si], A.lon[si], (A.alt[si] + RT) / RT);
      if (v !== false) { g.strokeStyle = '#fff'; g.lineWidth = 2; g.beginPath(); g.arc(x, y, 9, 0, 7); g.stroke(); g.fillStyle = '#fff'; g.beginPath(); g.arc(x, y, 4, 0, 7); g.fill();
        g.font = '600 12.5px system-ui'; g.fillText(L.nombre[si], x + 13, y - 9); g.font = '11px system-ui'; g.fillStyle = '#d6eef6';
        g.fillText(`${fmt(A.alt[si], 0)} km · elev ${fmt(A.el[si], 1)}°`, x + 13, y + 6); } }
  }
  function observador(g, P) { if (!S.obs) return; const [x, y, v] = P(S.obs.lat, S.obs.lon, 1.0005); if (v === false) return;
    g.save(); g.translate(x, y); g.rotate(Math.PI / 4); g.fillStyle = '#2fd0f0'; g.strokeStyle = '#020c14'; g.lineWidth = 2; g.fillRect(-6, -6, 12, 12); g.strokeRect(-6, -6, 12, 12); g.restore();
    g.fillStyle = '#c8f4ff'; g.font = '600 11.5px system-ui'; g.fillText(S.obs.fuente && S.obs.fuente.startsWith('UNSA') ? 'UNSA (observador)' : 'Observador', x + 10, y + 4); }

  // ---- 3D ----
  function dibujar3d(g) {
    const R = Math.min(W, H) * S.g3.r * 2, cx = W / 2, cy = H / 2;
    const P = (la, lo, r = 1) => { const [x, y, z, v] = orto(la, lo, r); return [cx + x * R, cy - y * R, v, z]; };
    // atmósfera y disco
    const at = g.createRadialGradient(cx, cy, R * 0.98, cx, cy, R * 1.12); at.addColorStop(0, 'rgba(47,208,240,.30)'); at.addColorStop(1, 'rgba(47,208,240,0)');
    g.fillStyle = at; g.beginPath(); g.arc(cx, cy, R * 1.12, 0, 7); g.fill();
        capaTierra3d(cx, cy, R); g.drawImage(S.cache3d.cv, 0, 0, W, H);
    if (S.capas.noche) { const so = sol(S.t), [sx, sy, sz] = orto(so.lat, so.lon, 1); if (sz > 0) { g.fillStyle = '#f5b94a'; g.beginPath(); g.arc(cx + sx * R, cy - sy * R, 4, 0, 7); g.fill(); } }
    if (S.obs && S.capas.alcance) { g.beginPath(); let pr = false; for (const [la, lo] of circulo(S.obs.lat, S.obs.lon, angHuella(360, S.elevMin))) { const [X, Y, v, z] = P(la, lo); if (z <= 0) { pr = false; continue; } pr ? g.lineTo(X, Y) : g.moveTo(X, Y); pr = true; }
      g.strokeStyle = 'rgba(47,208,240,.6)'; g.setLineDash([6, 5]); g.lineWidth = 1.2; g.stroke(); g.setLineDash([]); }
    dibujarTraza(g, (la, lo, r) => { const [X, Y, v] = P(la, lo, r); return [X, Y, v]; }, 0);
    const i = selIdx();
    if (i != null && A && A.ok[i] && S.capas.huella) { g.beginPath(); let pr = false; for (const [la, lo] of circulo(A.lat[i], A.lon[i], angHuella(A.alt[i], S.elevMin))) { const [X, Y, v, z] = P(la, lo); if (z <= 0) { pr = false; continue; } pr ? g.lineTo(X, Y) : g.moveTo(X, Y); pr = true; }
      g.strokeStyle = 'rgba(255,255,255,.7)'; g.lineWidth = 1.2; g.setLineDash([4, 4]); g.stroke(); g.setLineDash([]); }
    satelites(g, (la, lo, r) => { const [X, Y, v] = P(la, lo, r); return [X, Y, v]; }, S.g3.r > 1.2);
    observador(g, (la, lo, r) => { const [X, Y, v, z] = P(la, lo, r); return [X, Y, z > 0]; });
  }
  // capa de la Tierra en un lienzo aparte: solo se rehace al girar, acercar, cambiar capas o cada minuto (la noche).
  // La Tierra se pinta PÍXEL A PÍXEL (proyección ortográfica inversa sobre una máscara equirectangular de los
  // continentes): sin polígonos recortados contra el borde, que con «evenodd» invertían tierra y mar al girar.
  function mascaraTierra() {
    if (S.mask || !S.mundo) return S.mask;
    const MW = 2048, MH = 1024, cv = document.createElement('canvas'); cv.width = MW; cv.height = MH; const g = cv.getContext('2d');
    const X = lo => (lo + 180) / 360 * MW, Y = la => (90 - la) / 180 * MH;
    g.beginPath();
    for (const r of S.mundo.tierra50) {
      const u = [r[0]]; for (let k = 2; k < r.length; k += 2) u.push(r[k] + 360 * Math.round((u[u.length - 1] - r[k]) / 360));
      // anillo que rodea un polo (Antártida): se cierra por el polo, así el casquete queda relleno
      const polar = Math.abs(u[u.length - 1] - u[0]) > 180, polo = polar ? (r.reduce((a, v, k) => k % 2 ? a + v : a, 0) < 0 ? -90 : 90) : 0;
      for (const d of [-360, 0, 360]) { for (let k = 0; k < u.length; k++) { const x = X(u[k] + d), y = Y(r[2 * k + 1]); k ? g.lineTo(x, y) : g.moveTo(x, y); }
        if (polar) { g.lineTo(X(u[u.length - 1] + d), Y(polo)); g.lineTo(X(u[0] + d), Y(polo)); } g.closePath(); }
    }
    g.fillStyle = '#fff'; g.fill('evenodd');
    const d = g.getImageData(0, 0, MW, MH).data, m = new Uint8Array(MW * MH);
    for (let i = 0; i < m.length; i++) m[i] = d[4 * i + 3] > 127 ? 1 : 0;
    S.mask = { m, MW, MH }; return S.mask;
  }
  const COL3D = { mar: [8, 27, 46], tierra: [58, 116, 138], noche: 0.4 };
  function capaTierra3d(cx, cy, R) {
    const g3 = S.g3, clave = [g3.lon.toFixed(3), g3.lat.toFixed(3), R.toFixed(1), W, H, dpr, !!S.arrastrando, S.capas.fronteras, S.capas.reticula, S.capas.noche, Math.round(S.t / 60), !!S.mundo].join('|');
    if (!S.cache3d) S.cache3d = { cv: document.createElement('canvas'), disco: document.createElement('canvas') };
    const C = S.cache3d; if (C.clave === clave) return; C.clave = clave;
    C.cv.width = Math.round(W * dpr); C.cv.height = Math.round(H * dpr); const g = C.cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const l0 = g3.lon * RAD, f0 = g3.lat * RAD, sl = Math.sin(l0), cl = Math.cos(l0), sf = Math.sin(f0), cf = Math.cos(f0);
    const m00 = -sl, m01 = cl, m10 = -sf * cl, m11 = -sf * sl, m12 = cf, m20 = cf * cl, m21 = cf * sl, m22 = sf;
    // --- disco ráster (resolución menor mientras se arrastra) ---
    const M = mascaraTierra();
    const N = Math.max(64, Math.min(Math.round(2 * R * dpr), S.arrastrando ? 360 : 900));
    const D = C.disco; if (D.width !== N) { D.width = N; D.height = N; }
    const dg = D.getContext('2d'), im = dg.createImageData(N, N), px = im.data;
    let sx = 0, sy = 0, sz = 0; const noche = S.capas.noche;
    if (noche) { const so = sol(S.t), a = so.lat * RAD, b = so.lon * RAD; sx = Math.cos(a) * Math.cos(b); sy = Math.cos(a) * Math.sin(b); sz = Math.sin(a); }
    const h = N / 2, MW = M ? M.MW : 1, MH = M ? M.MH : 1, mk = M ? M.m : null;
    for (let j = 0; j < N; j++) { const y = (h - j - 0.5) / h;
      for (let i = 0; i < N; i++) { const x = (i + 0.5 - h) / h, q = x * x + y * y; if (q > 1) continue;
        const z = Math.sqrt(1 - q);
        const vx = x * m00 + y * m10 + z * m20, vy = x * m01 + y * m11 + z * m21, vz = y * m12 + z * m22;
        const la = Math.asin(Math.max(-1, Math.min(1, vz))), lo = Math.atan2(vy, vx);
        let tierra = 0; if (mk) { const u = Math.min(MW - 1, ((lo / Math.PI + 1) / 2 * MW) | 0), v = Math.min(MH - 1, ((0.5 - la / Math.PI) * MH) | 0); tierra = mk[v * MW + u]; }
        const c = tierra ? COL3D.tierra : COL3D.mar;
        let f = 0.72 + 0.28 * z;                                       // oscurecimiento hacia el borde
        if (noche) { const d = vx * sx + vy * sy + vz * sz; f *= d > 0.06 ? 1 : (d < -0.06 ? COL3D.noche : COL3D.noche + (1 - COL3D.noche) * (d + 0.06) / 0.12); }
        const o = (j * N + i) * 4; px[o] = c[0] * f; px[o + 1] = c[1] * f; px[o + 2] = c[2] * f; px[o + 3] = 255; } }
    dg.putImageData(im, 0, 0);
    g.save(); g.beginPath(); g.arc(cx, cy, R, 0, 7); g.clip(); g.imageSmoothingEnabled = true; g.drawImage(D, cx - R, cy - R, 2 * R, 2 * R); g.restore();
    // --- costas, fronteras y retícula: solo la cara visible ---
    if (S.vec3d) {
      const lineas = (vs, color, ancho, raya) => { g.beginPath(); for (const v of vs) { let pr = false; for (let j = 0; j < v.length; j += 3) { const a = v[j], b = v[j + 1], c = v[j + 2];
          const z = m20 * a + m21 * b + m22 * c; if (z < 0) { pr = false; continue; } const X = cx + (m00 * a + m01 * b) * R, Y = cy - (m10 * a + m11 * b + m12 * c) * R; pr ? g.lineTo(X, Y) : g.moveTo(X, Y); pr = true; } }
        g.strokeStyle = color; g.lineWidth = ancho; g.setLineDash(raya || []); g.stroke(); g.setLineDash([]); };
      lineas(S.arrastrando ? S.vec3d.t110 : S.vec3d.t50, 'rgba(120,200,225,.75)', 0.8);
      if (S.capas.fronteras && !S.arrastrando) lineas(S.vec3d.fr, 'rgba(120,200,225,.35)', 0.6, [2, 2]);
    }
    if (S.capas.reticula) { g.strokeStyle = 'rgba(160,210,235,.13)'; g.lineWidth = 0.7; g.beginPath();
      const P = (la, lo) => { const [x, y, z] = orto(la, lo, 1); return [cx + x * R, cy - y * R, z]; };
      for (let lo = -180; lo < 180; lo += 15) { let pr = false; for (let la = -90; la <= 90; la += 3) { const [X, Y, z] = P(la, lo); if (z <= 0) { pr = false; continue; } pr ? g.lineTo(X, Y) : g.moveTo(X, Y); pr = true; } }
      for (let la = -75; la <= 75; la += 15) { let pr = false; for (let lo = -180; lo <= 180; lo += 3) { const [X, Y, z] = P(la, lo); if (z <= 0) { pr = false; continue; } pr ? g.lineTo(X, Y) : g.moveTo(X, Y); pr = true; } }
      g.stroke(); }
  }

  // ---------------- HUD, leyenda, tiempo ----------------
  function hud() {
    if (!A) { $('#c-hud').innerHTML = S.lista && !S.lista.n ? 'Sin catálogo DTC: actualízalo o impórtalo (panel derecho).' : 'Cargando posiciones…'; return; }
    let n = 0, sobre = 0, serv = 0; for (let i = 0; i < A.n; i++) { if (!A.ok[i]) continue; n++; if (A.el[i] >= 0) sobre++; if (A.el[i] >= S.elevMin) serv++; }
    $('#c-hud').innerHTML = `<b>${n}</b> satélites DTC · <b>${sobre}</b> sobre el horizonte · <b style="color:var(--accent)">${serv}</b> a ≥ ${S.elevMin}° de elevación`;
    $('#c-ley').innerHTML = `<div><i style="background:#2fd0f0"></i>DTC a ≥ ${S.elevMin}° (puede servir al observador)</div><div><i style="background:#a9d3e3"></i>DTC sobre el horizonte</div><div><i style="background:#4d6b7b"></i>DTC bajo el horizonte</div>`
      + `<div><i style="background:#fff"></i>Seleccionado · traza blanca (discontinua = pasada)</div>`
      + ((S.ident && S.ident.enbs && S.ident.enbs.length) ? `<div><i style="background:transparent;border:2px solid var(--sat)"></i>eNB de la sesión (satélite probable)</div>` : '')
      + (S.capas.alcance ? `<div><i style="background:transparent;border:1px dashed #2fd0f0;border-radius:50%"></i>Alcance: satélite a 360 km visto a ≥ ${S.elevMin}°</div>` : '')
      + (S.capas.noche ? `<div><i style="background:#f5b94a"></i>Sol (punto subsolar) · línea punteada = terminador · tierra oscura = noche</div>` : '');
  }
  function pintarReloj() {
    $('#c-reloj').textContent = horaPeru(S.t); $('#c-reloj2').textContent = fechaLarga(S.t) + ' · hora de Perú';
    const vivo = S.modo === 'vivo'; $('#c-tiempo').classList.toggle('otra', !vivo); $('#c-ahora').hidden = vivo;
    // las casillas siguen al reloj salvo mientras se escribe en ellas
    const F = $('#c-fecha'), H_ = $('#c-hora'); if (!S.editando) { F.value = fechaPeru(S.t); H_.value = horaPeru(S.t); }
    document.querySelectorAll('#c-modo button').forEach(b => b.classList.toggle('act', b.dataset.v === S.modo));
    document.querySelectorAll('#c-vel button').forEach(b => b.classList.toggle('act', +b.dataset.v === S.vel));
    $('#c-play').textContent = S.play ? '❚❚' : '▶';
    const man = S.modo === 'manual'; document.querySelectorAll('#c-vel button, #c-play').forEach(b => b.disabled = !man);
    $('#c-modo-nota').textContent = S.modo === 'vivo' ? 'Hora actual de Perú, en tiempo real.' : (S.modo === 'sesion' ? (S.tSesion ? (S.sesionCorre ? 'Es la hora en que se grabó la señal que se está procesando, no la hora actual.' : 'Es la hora del último segundo de la sesión, no la hora actual.') : 'No hay sesión: inicia un seguimiento.') : 'Estás viendo otra hora, no la actual. Pulsa «Volver a ahora» para regresar a la hora de Perú.');
  }

  // ---------------- bucle ----------------
  function cuadro(now) {
    const dtw = Math.min(0.5, (now - S.ultT) / 1000); S.ultT = now;
    if (S.activo) {
      if (S.modo === 'vivo') { S.t = Date.now() / 1000; S.vel = 1; }
      else if (S.modo === 'sesion') { if (S.tSesion) S.t = S.tSesion + (S.sesionCorre ? Math.min(1.5, (Date.now() - S.tSesionRecibida) / 1000) : 0); }
      else if (S.play) S.t += dtw * S.vel;
      const P = S.pos;
      if (!P || S.t < P.tA - 0.5 || S.t > P.tA + P.dt || (S.t - P.tA) / P.dt > 0.55 && S.vel > 0) pedirPos(S.t);
      // ritmo de dibujo según lo que pasa: 25 cuadros/s al arrastrar/acercar o a velocidad alta; 4/s en tiempo real
      // (a ×1 un satélite se mueve menos de un píxel por cuadro). Antes eran siempre 25/s: mucha CPU en WebKitGTK.
      const inter = S.arrastrando || now - (S.tInter || 0) < 500;
      const intervalo = inter ? 38 : (S.modo === 'manual' && S.play && Math.abs(S.vel) > 1 ? 66 : 250);
      if (!document.hidden && (S.sucio || now - (S.ultDib || 0) > intervalo)) { S.ultDib = now; S.sucio = false; calcular(); dibujar(); pintarReloj(); }
      actualizarSel(); actualizarTablas();
    }
    requestAnimationFrame(cuadro);
  }
  const selIdx = () => S.sel != null && S.lista ? S.lista.idx.get(S.sel) ?? null : null;

  // ---------------- selección ----------------
  let tDet = 0;
  async function actualizarSel() {
    if (S.sel == null) return; const ahora = performance.now();
    if (ahora - tDet > 1000) { tDet = ahora; try { S.det = await api(`/api/cons/sat?norad=${S.sel}&t=${S.t}`); pintarSel(); } catch (e) { /* */ } }
    const T = S.traza, ant = +$('#c-antes').value * 60, des = +$('#c-despues').value * 60;
    if (!S.pidTraza && S.capas.trazas && (!T || T.norad !== S.sel || Math.abs(S.t - T.t) > Math.min(ant, des) / 3 || T.ant !== ant || T.des !== des || T.pp !== +$('#c-paso').value)) {
      S.pidTraza = true; const pp = +$('#c-paso').value || 20;
      try { const d = await api(`/api/cons/traza?norad=${S.sel}&t=${S.t}&antes=${ant}&despues=${des}&paso=${pp}`); d.ant = ant; d.des = des; d.pp = pp; S.traza = d; } catch (e) { /* */ }
      S.pidTraza = false; }
  }
  function seleccionar(norad, centrar) {
    S.sel = norad; S.det = null; S.traza = null; tDet = 0; $('#c-sel-vacio').hidden = norad != null; $('#c-sel').hidden = norad == null;
    if (norad != null && centrar) centrarEn(norad);
    if (T.vis) T.vis.seleccionar(norad); if (T.cat) T.cat.seleccionar(norad);
    pintarSel(); }
  function centrarEn(norad) { const i = S.lista?.idx.get(norad); if (i == null || !A || !A.ok[i]) return;
    if (S.vista === '3d') { S.g3.lon = A.lon[i]; S.g3.lat = Math.max(-80, Math.min(80, A.lat[i])); } else { S.m2.c = [A.lat[i], A.lon[i]]; S.m2.z = Math.max(S.m2.z, 4); } }
  function pintarSel() {
    const d = S.det; if (S.sel == null) return; const i = selIdx(), L = S.lista;
    $('#c-sel-nombre').textContent = d ? d.nombre : (i != null ? L.nombre[i] : S.sel);
    $('#c-sel-sub').textContent = `NORAD ${S.sel}` + (i != null ? ` · COSPAR ${L.cospar[i] || '—'} · inclinación ${fmt(L.inc[i], 1)}°` : '');
    if (!d) return;
    if (!d.valido) { $('#c-sel-datos').innerHTML = `<div class="aviso">${esc(d.aviso)}</div>`; return; }
    const sobre = d.elevacion != null && d.elevacion >= 0;
    const ed = Math.abs(d.edad_elementos_dias), cEd = ed < 1 ? 'ok' : (ed < 3 ? 'w' : 'mal');
    $('#c-sel-datos').innerHTML = `
      <div class="big"><div><span>elevación</span><b style="color:${d.elevacion >= S.elevMin ? 'var(--accent)' : (sobre ? 'var(--text)' : 'var(--muted)')}">${fmt(d.elevacion, 1)}°</b></div>
        <div><span>azimut</span><b>${fmt(d.azimut, 1)}°</b></div><div><span>distancia</span><b>${fmt(d.distancia_km, 0)} km</b></div>
        <div><span>altura</span><b>${fmt(d.altura_km, 1)} km</b></div><div title="Doppler SIN compensar a ${fmt(d.fc_mhz, 1)} MHz, calculado con la órbita. Clic: cómo se obtiene" data-info="doppler" style="cursor:help"><span>Doppler ⓘ</span><b>${fmt(d.doppler_hz / 1000, 2)} kHz</b></div>
        <div><span>retardo (1 vía)</span><b>${fmt(d.retardo_ms, 3)} ms</b></div>
        ${queda(d.norad)}</div>
      <div class="kv"><span>Estado</span><b>${sobre ? (d.elevacion >= S.elevMin ? 'en servicio posible · ' : 'sobre el horizonte · ') : 'bajo el horizonte · '}${esc(d.estado || '')}</b>
        <span>Frecuencia del cálculo</span><b>${fmt(d.fc_mhz, 1)} MHz</b>
        <span>Subpunto (lat, lon)</span><b>${fmt(d.lat, 3)}, ${fmt(d.lon, 3)}</b>
        <span>Velocidad radial</span><b>${fmt(d.velocidad_radial_kms, 3)} km/s</b>
        <span>Ida y vuelta (RTT)</span><b>${fmt(d.rtt_ms, 2)} ms</b>
        <span>Velocidad orbital</span><b>${fmt(d.velocidad_kms, 2)} km/s</b>
        <span>Período · excentricidad</span><b>${fmt(d.periodo_min, 1)} min · ${fmt(d.excentricidad, 5)}</b>
        <span>Época de los elementos</span><b>${d.epoca ? fechaHoraPeru(deISO(d.epoca)).slice(0, 16) : '—'}</b>
        <span>Edad de los elementos</span><b><span class="etq ${cEd}">${fmt(d.edad_elementos_dias, 1)} días</span></b>
        <span>Fuente de los elementos</span><b>${esc(d.fuente_datos || '—')}</b></div>
      ${ed >= 3 ? '<div class="aviso">Elementos de hace más de 3 días: la posición puede tener decenas de km de error (sobre todo a lo largo de la órbita). Actualiza el catálogo.</div>' : ''}`;
  }

  // ---------------- tablas ----------------
  const T = {};
  // cuenta atrás: «4 min 05 s», «45 s»
  const mmss = s => { if (s == null || !isFinite(s)) return '—'; const n = Math.max(0, Math.round(s)); const h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), x = n % 60;
    return h ? `${h} h ${String(m).padStart(2, '0')} min` : (m ? `${m} min ${String(x).padStart(2, '0')} s` : `${x} s`); };
  let filasVis = [];
  function queda(norad) { const f = filasVis.find(f => f[0] === norad); if (!f || f[13] == null) return '';
    return `<div title="Hasta que baje del horizonte (0°) visto desde el observador, a las ${horaPeru(f[13])} (hora de Perú)"><span>le queda sobre el horizonte</span><b style="color:var(--accent)">${mmss(f[13] - S.t)}</b></div>`; }
  function montarTablas() {
    T.vis = new Tabla('#c-t-vis', { id: 'cons_visibles2', clave: f => f[0], orden: { k: 'queda', dir: 1 }, altoMax: 380, vacio: 'Ningún satélite DTC sobre el horizonte en este instante.',
      alClic: f => seleccionar(f ? f[0] : null, true),
      columnas: [
        { k: 'nom', t: 'Satélite', izq: true, fija: true, valor: f => f[1], html: f => `${esc(f[1].replace(' [DTC]', ''))}${mejores().has(f[0]) ? ` <span class="etq" style="border-color:${S.colEnb(String(mejores().get(f[0]).enb))};color:${S.colEnb(String(mejores().get(f[0]).enb))}">eNB ${mejores().get(f[0]).enb}</span>` : ''}` },
        { k: 'queda', t: 'Le queda', izq: true, valor: f => f[13] == null ? 1e12 : f[13] - S.t, html: f => f[13] == null ? '<span class="nd">más de 20 min</span>' : `<b>${mmss(f[13] - S.t)}</b>`, d: 'Tiempo hasta que baja del horizonte (0°) visto desde el observador. Orden por defecto: el que se va antes, arriba' },
        { k: 'sepone', t: 'Se pone', u: 'Perú', izq: true, valor: f => f[13], html: f => f[13] == null ? '—' : horaPeru(f[13]), d: 'Hora (Perú, UTC−5) en que baja del horizonte' },
        { k: 'serv', t: 'Sobre la elev. mín.', izq: true, valor: f => f[3] < S.elevMin ? -1 : (f[14] == null ? 1e12 : f[14] - S.t),
          html: f => f[3] < S.elevMin ? '<span class="nd">debajo</span>' : (f[14] == null ? '<span class="nd">+20 min</span>' : mmss(f[14] - S.t)), d: 'Cuánto le queda por encima de la elevación mínima elegida arriba (donde puede servir al observador)' },
        { k: 'elmax', t: 'Elev. máx. que alcanzará', u: '°', tipo: 'num', dec: 0, valor: f => f[16], oculta: true },
        { k: 'norad', t: 'NORAD', tipo: 'num', valor: f => f[0], oculta: true },
        { k: 'el', t: 'Elevación', u: '°', tipo: 'num', dec: 1, valor: f => f[3], d: 'Ángulo sobre el horizonte del observador' },
        { k: 'az', t: 'Azimut', u: '°', tipo: 'num', dec: 0, valor: f => f[4], d: '0° = norte, 90° = este' },
        { k: 'dist', t: 'Distancia', u: 'km', tipo: 'num', dec: 0, valor: f => f[5] },
        { k: 'alt', t: 'Altura', u: 'km', tipo: 'num', dec: 1, valor: f => f[6], oculta: true },
        { k: 'dop', t: 'Doppler', u: 'kHz', tipo: 'num', dec: 2, valor: f => f[7] / 1000, d: 'Doppler SIN compensar a la frecuencia seguida, calculado con la órbita (el satélite lo precompensa hacia el centro de cada haz). Menú ⋮ → Doppler' },
        { k: 'ret', t: 'Retardo', u: 'ms', tipo: 'num', dec: 3, valor: f => f[9], d: 'Retardo de propagación de una vía', oculta: true },
        { k: 'lat', t: 'Lat', u: '°', tipo: 'num', dec: 2, valor: f => f[10], oculta: true },
        { k: 'lon', t: 'Lon', u: '°', tipo: 'num', dec: 2, valor: f => f[11], oculta: true },
        { k: 'edad', t: 'Edad elem.', u: 'días', tipo: 'num', dec: 1, valor: f => f[12], d: 'Días entre la época de los elementos orbitales y el instante calculado' },
      ] });
    T.pases = new Tabla('#c-t-pases', { id: 'cons_pases3', clave: f => f.norad + '_' + Math.round(f.subida), orden: { k: 'sub', dir: 1 }, altoMax: 380, vacio: 'Pulsa «Calcular pases».', claseFila: f => f.bajada < S.t ? 'esp' : '',
      alClic: f => { if (!f) return; seleccionar(f.norad, false); ponerModo('manual'); S.t = f.culminacion - 60; S.pos = null; centrarEn(f.norad); },
      columnas: [
        { k: 'nom', t: 'Satélite', izq: true, fija: true, valor: f => f.nombre, html: f => esc(f.nombre.replace(' [DTC]', '')) },
        { k: 'falta', t: 'Empieza en', izq: true, valor: f => f.subida - S.t,
          html: f => f.bajada < S.t ? '<span class="nd">terminó</span>' : (f.subida <= S.t ? `<span class="etq ok">en curso</span> <span class="nd">queda ${mmss(f.bajada - S.t)}</span>` : `<b>${mmss(f.subida - S.t)}</b>`),
          d: 'Cuánto falta para que el satélite aparezca por el horizonte (cuenta atrás respecto a la hora del mapa)' },
        { k: 'sub', t: 'Sube (AOS)', u: 'Perú', izq: true, valor: f => f.subida, html: f => horaPeru(f.subida) + (fechaPeru(f.subida) !== fechaPeru(S.t) ? ` <span class="nd">${fechaPeru(f.subida).slice(0, 5)}</span>` : ''), d: 'AOS: aparece por el horizonte (0°), igual que en Look4Sat' },
        { k: 'cul', t: 'Culmina (TCA)', u: 'Perú', izq: true, valor: f => f.culminacion, html: f => horaPeru(f.culminacion), d: 'Momento de máxima elevación' },
        { k: 'baj', t: 'Se pone (LOS)', u: 'Perú', izq: true, valor: f => f.bajada, html: f => horaPeru(f.bajada), d: 'LOS: desaparece por el horizonte (0°), igual que en Look4Sat' },
        { k: 'dur', t: 'Duración', izq: true, valor: f => f.duracion_s, html: f => mmss(f.duracion_s), d: 'De AOS a LOS, de horizonte a horizonte' },
        { k: 'elmax', t: 'Elev. máx.', u: '°', tipo: 'num', dec: 1, valor: f => f.elev_max },
        { k: 'azs', t: 'Azimut', izq: true, valor: f => f.az_subida, html: f => `${f.az_subida}° → ${f.az_culm}° → ${f.az_bajada}°`, d: 'Por dónde aparece, culmina y desaparece (0° = norte)' },
        { k: 'dmin', t: 'Dist. mín.', u: 'km', tipo: 'num', dec: 0, valor: f => f.dist_min_km },
        { k: 'norad', t: 'NORAD', tipo: 'num', valor: f => f.norad, oculta: true },
      ] });
    T.cat = new Tabla('#c-t-cat', { id: 'cons_catalogo', clave: f => f.norad, orden: { k: 'nom', dir: 1 }, altoMax: 360, vacio: 'Sin catálogo.',
      alClic: f => seleccionar(f ? f.norad : null, true),
      columnas: [
        { k: 'nom', t: 'Satélite', izq: true, fija: true, valor: f => f.nombre },
        { k: 'norad', t: 'NORAD', tipo: 'num', valor: f => f.norad },
        { k: 'cospar', t: 'COSPAR', izq: true, valor: f => f.cospar, d: 'Designador internacional: año-lanzamiento y pieza' },
        { k: 'inc', t: 'Inclinación', u: '°', tipo: 'num', dec: 1, valor: f => f.inc },
        { k: 'altm', t: 'Altura media', u: 'km', tipo: 'num', dec: 0, valor: f => f.altm },
        { k: 'alt', t: 'Altura ahora', u: 'km', tipo: 'num', dec: 1, valor: f => A && A.ok[f.i] ? A.alt[f.i] : null },
        { k: 'el', t: 'Elevación ahora', u: '°', tipo: 'num', dec: 1, valor: f => A && A.ok[f.i] ? A.el[f.i] : null },
        { k: 'epoca', t: 'Fecha de los datos', u: 'Perú', izq: true, valor: f => f.epoca, html: f => fechaHoraPeru(deISO(f.epoca)).slice(0, 16) },
        { k: 'ok', t: 'SGP4', izq: true, valor: f => A ? (A.ok[f.i] ? 'ok' : 'no calcula') : '', html: f => !A ? '' : (A.ok[f.i] ? '<span class="etq ok">ok</span>' : '<span class="etq w" title="SGP4 no puede propagarlo a esta fecha: reentró o los elementos son muy viejos">no calcula</span>') },
      ] });
  }
  function tablaCatalogo() { if (!T.cat || !S.lista) return; const L = S.lista;
    T.cat.datos(L.norad.map((n, i) => ({ i, norad: n, nombre: L.nombre[i], cospar: L.cospar[i], inc: L.inc[i], altm: L.alt[i], epoca: L.epoca[i] }))); }
  let tVis = 0, tCat = 0, tRe = 0, pasesUlt = null, tFilas = 0, pasesT = 0, pasesH = 6;
  async function actualizarTablas() {
    const ahora = performance.now();
    // Las filas se calcularon para una hora (tFilas). Si el reloj del mapa salta (p. ej. al pasar solo a «Hora de la
    // sesión» de una grabación de hace 14 días), las cuentas atrás saldrían como «344 h»: se descartan y se piden ya.
    if (filasVis.length && Math.abs(S.t - tFilas) > 30) { filasVis = []; T.vis.datos([]); tVis = 0; }
    if (pasesUlt && (S.t < pasesT - 60 || S.t > pasesT + pasesH * 3600)) { pasesUlt = null; T.pases.datos([]); $('#c-n-pases').textContent = 0;
      $('#c-pases-nota').textContent = 'La hora del mapa cambió: vuelve a calcular los pases.'; if (!$('#c-sub-pases').hidden) calcularPases(); }
    if (ahora - tVis > 2000 && S.obs) { tVis = ahora; const tq = S.t; try { const d = await api(`/api/cons/visibles?t=${tq}&elev=0&serv=${S.elevMin}`); filasVis = d.sats; tFilas = tq;
        if (!$('#c-sub-vis').hidden) T.vis.datos(d.sats); $('#c-n-vis').textContent = d.sats.length; } catch (e) { /* */ } }
    else if (ahora - tRe > 1000) { tRe = ahora;   // cuentas atrás cada segundo, solo en la tabla que se ve
      if (filasVis.length && !$('#c-sub-vis').hidden) T.vis.datos(filasVis); if (T.pases && pasesUlt && !$('#c-sub-pases').hidden) T.pases.datos(pasesUlt); }
    if (ahora - tCat > 3000 && !$('#c-sub-cat').hidden) { tCat = ahora; tablaCatalogo(); }
  }
  async function calcularPases() {
    const b = $('#c-pases-b'); b.disabled = true; b.textContent = 'Calculando…'; $('#c-pases-err').hidden = true;
    try { const norad = $('#c-pases-solo').checked && S.sel != null ? `&norad=${S.sel}` : '';
      const d = await api(`/api/cons/pases?t=${S.t}&horas=${$('#c-pases-h').value}&elev=0&max=${$('#c-pases-el').value}${norad}`);
      pasesUlt = d.pases; pasesT = d.t; pasesH = +$('#c-pases-h').value; T.pases.datos(d.pases); $('#c-n-pases').textContent = d.pases.length;
      const dur = d.pases.filter(p => !p.en_curso).map(p => p.duracion_s); const med = dur.length ? dur.reduce((a, b) => a + b, 0) / dur.length : null;
      $('#c-pases-nota').innerHTML = `Desde las ${horaPeru(d.t)} del ${fechaPeru(d.t)} (hora de Perú), ${$('#c-pases-h').value} h. Pases que suben a más de ${$('#c-pases-el').value}°, medidos desde que el satélite aparece en el horizonte hasta que se esconde, como en Look4Sat.`
        + (med ? ` Duración media de un pase: <b>${mmss(med)}</b>, el más largo <b>${mmss(Math.max(...dur))}</b>.` : '')
        + ` Clic en un pase: el mapa salta a ese momento. <a href="#" data-info="pases">¿Cuánto dura un pase y por qué?</a>`;
    } catch (e) { const x = $('#c-pases-err'); x.hidden = false; x.textContent = e.message; }
    b.disabled = false; b.textContent = 'Calcular pases'; }

  // ---------------- catálogo (panel) ----------------
  function pintarCatalogo() {
    const d = S.info; if (!d) return;
    const eh = d.edad_h, cl = eh == null ? 'mal' : (eh < 24 ? 'ok' : (eh < 72 ? 'w' : 'mal'));
    const desc = d.descargado_unix ? fechaHoraPeru(d.descargado_unix).slice(0, 16) : '—';
    const edad = eh == null ? 'sin datos' : (eh < 48 ? `hace ${fmt(eh, 1)} h` : `hace ${fmt(eh / 24, 1)} días`);
    $('#c-cat').innerHTML = `
      <div class="big" style="grid-template-columns:repeat(2,1fr)"><div><span>satélites DTC</span><b>${d.n}</b></div><div title="Starlink de todo tipo en la última descarga (la TLE API solo da los DTC)"><span>Starlink en total</span><b>${d.starlink_total ?? '—'}</b></div></div>
      <div class="kv apilada"><span>Actualizado</span><b>${desc} · <span class="etq ${cl}">${edad}</span></b>
        <span>Fuente</span><b style="white-space:normal">${esc(d.fuente || '—')}</b>
        <span>Fecha de los datos (la mayoría)</span><b>${d.epoca_mediana ? fechaHoraPeru(deISO(d.epoca_mediana)).slice(0, 16) : '—'}</b>
        <span>Historial DTC (para grabaciones antiguas)</span><b>${d.historial_dtc.elementos} juegos de elementos</b>
        <span>Fuentes, en orden</span><b style="white-space:normal">CelesTrak, la misma base que Look4Sat → TLE API (copia de CelesTrak, sin cuenta) → Space-Track ${d.spacetrack ? '(configurado)' : '(sin cuenta)'}</b></div>
      ${eh != null && eh >= 72 ? `<div class="aviso">El catálogo tiene ${fmt(eh / 24, 0)} días. Con elementos tan viejos las posiciones pueden tener decenas a cientos de km de error y los DTC lanzados después no aparecen. Actualízalo.</div>` : ''}
      ${d.descargando ? '<div class="nota">Descargando el catálogo…</div>' : ''}
      ${d.error ? `<div class="error">${esc(d.error)}</div>` : ''}
      ${(d.nuevos || []).length || (d.retirados || []).length ? `<details style="margin-top:8px"><summary>Cambios en la última actualización: +${d.nuevos.length} nuevos, −${d.retirados.length} retirados</summary>
        <div class="nota">${d.nuevos.length ? '<b>Nuevos:</b> ' + d.nuevos.map(x => esc((x[1] || '').replace(' [DTC]', '')) + ' (' + x[0] + ')').join(', ') : ''}${d.retirados.length ? '<br><b>Ya no están</b> (reentraron o sin elementos recientes): ' + d.retirados.map(x => esc((x[1] || '').replace(' [DTC]', '')) + ' (' + x[0] + ')').join(', ') : ''}</div></details>` : ''}`;
    $('#c-act').disabled = d.descargando || d.puede_actualizar_en_min > 0;
    $('#c-act').title = d.puede_actualizar_en_min > 0 ? `CelesTrak limita las descargas: podrás actualizar en ${d.puede_actualizar_en_min} min` : 'Descargar ahora los elementos de CelesTrak (o Space-Track si CelesTrak no responde)';
    if (d.spacetrack && !$('#c-st-u').value) $('#c-st-u').value = d.spacetrack;
  }

  // ---------------- controles ----------------
  function ponerModo(m) { S.modo = m; S.editando = false; for (const i of ['#c-fecha', '#c-hora']) delete $(i).dataset.tocado; $('#c-fh-err').hidden = true; if (m !== 'manual') S.play = true; S.pos = null; pintarReloj(); }
  function montar() {
    montarTablas();
    document.querySelectorAll('#c-vista button').forEach(b => { b.classList.toggle('act', b.dataset.v === S.vista); b.onclick = () => { S.vista = b.dataset.v; LS.set('vista', S.vista); document.querySelectorAll('#c-vista button').forEach(x => x.classList.toggle('act', x === b)); if (S.sel != null) centrarEn(S.sel); }; });
    $('#c-filtro').value = S.filtro; $('#c-filtro').onchange = e => { S.filtro = e.target.value; LS.set('filtro', S.filtro); };
    $('#c-elev').value = String(S.elevMin); $('#c-elev').onchange = e => { S.elevMin = +e.target.value; LS.set('elev', S.elevMin); tVis = 0; };
    const cm = $('#c-capas-m'); const nombres = { trazas: 'Traza del seleccionado (blanca)', huella: 'Huella del seleccionado', alcance: 'Alcance del observador', noche: 'Día y noche', fronteras: 'Fronteras', etiquetas: 'Nombres', reticula: 'Retícula' };
    cm.innerHTML = Object.entries(nombres).map(([k, t]) => `<label><input type="checkbox" data-k="${k}" ${S.capas[k] ? 'checked' : ''}> ${t}</label>`).join('');
    cm.querySelectorAll('input').forEach(i => i.onchange = () => { S.capas[i.dataset.k] = i.checked; LS.set('capas', S.capas); });
    $('#c-capas').onclick = e => { e.stopPropagation(); cm.hidden = !cm.hidden; }; document.addEventListener('click', e => { if (!cm.contains(e.target)) cm.hidden = true; });
    $('#c-encuadrar').onclick = encuadrar;
    document.querySelectorAll('#c-modo button').forEach(b => b.onclick = () => ponerModo(b.dataset.v));
    document.querySelectorAll('#c-vel button').forEach(b => b.onclick = () => { S.vel = +b.dataset.v; S.pos = null; });
    $('#c-play').onclick = () => { S.play = !S.play; };
    // atrás / adelante: funciona siempre; desde «Ahora» se parte de la hora que se ve
    document.querySelectorAll('#c-saltos button').forEach(b => b.onclick = () => { if (S.modo !== 'manual') { ponerModo('manual'); S.vel = 1; } limpiar(); S.editando = false; S.t += +b.dataset.s; S.pos = null; S.sucio = true; pintarReloj(); });
    $('#c-ahora').onclick = () => ponerModo('vivo');
    // Fecha y hora: casillas de texto normales. Al entrar se selecciona todo: se escribe encima al primer clic. Enter = Ir.
    const F = $('#c-fecha'), H_ = $('#c-hora'), er = $('#c-fh-err');
    const ir = () => { const t = peruATiempo(F.value, H_.value, S.t); if (t == null) { er.hidden = false; clearTimeout(S.tErr); S.tErr = setTimeout(() => { er.hidden = true; }, 6000); return; }
      er.hidden = true; S.editando = false; document.activeElement?.blur?.(); ponerModo('manual'); S.vel = 1; S.t = t; S.sucio = true; pintarReloj(); };
    for (const x of [F, H_]) {
      x.onfocus = () => { S.editando = true; };
      x.onclick = () => { if (!x.dataset.sel) { x.dataset.sel = '1'; x.select(); } };
      x.onblur = () => { delete x.dataset.sel; setTimeout(() => { const a = document.activeElement; if (a !== F && a !== H_ && !x.dataset.tocado) S.editando = false; }, 150); };
      x.oninput = () => { x.dataset.tocado = F.dataset.tocado = '1'; er.hidden = true; };
      x.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); limpiar(); ir(); } if (e.key === 'Escape') { limpiar(); er.hidden = true; S.editando = false; x.blur(); } };
    }
    const limpiar = () => { delete F.dataset.tocado; delete H_.dataset.tocado; };
    $('#c-ir').onclick = () => { limpiar(); ir(); };
    // búsqueda
    const bu = $('#c-buscar'), sug = $('#c-sug');
    bu.oninput = () => { const q = bu.value.trim().toLowerCase(); if (!q || !S.lista) { sug.hidden = true; return; } const L = S.lista, r = [];
      for (let i = 0; i < L.n && r.length < 12; i++) if (L.nombre[i].toLowerCase().includes(q) || String(L.norad[i]).includes(q) || (L.cospar[i] || '').toLowerCase().includes(q)) r.push(i);
      sug.innerHTML = r.length ? r.map(i => `<div data-n="${L.norad[i]}">${esc(L.nombre[i])} <span class="nd">NORAD ${L.norad[i]} · ${esc(L.cospar[i])}</span>${A && A.ok[i] ? ` <span class="nd">· elev ${fmt(A.el[i], 0)}°</span>` : ''}</div>`).join('') : '<div class="nd">Sin coincidencias entre los satélites DTC.</div>';
      sug.hidden = false; sug.querySelectorAll('[data-n]').forEach(x => x.onclick = () => { seleccionar(+x.dataset.n, true); sug.hidden = true; bu.value = ''; }); };
    bu.onkeydown = e => { if (e.key === 'Enter') { const x = sug.querySelector('[data-n]'); if (x) x.click(); } if (e.key === 'Escape') { sug.hidden = true; } };
    document.addEventListener('click', e => { if (!sug.contains(e.target) && e.target !== bu) sug.hidden = true; });
    $('#c-quitar').onclick = () => seleccionar(null);
    $('#c-centrar').onclick = () => centrarEn(S.sel);
    $('#c-pases-sel').onclick = () => { $('#c-pases-solo').checked = true; mostrarSub('pases'); calcularPases(); };
    ['#c-antes', '#c-despues', '#c-paso'].forEach(s => $(s).onchange = () => { S.traza = null; });
    // catálogo
    $('#c-act').onclick = async () => { $('#c-act-err').hidden = true; try { await api('/api/cons/actualizar', {}); setTimeout(cargarInfo, 500); } catch (e) { $('#c-act-err').hidden = false; $('#c-act-err').textContent = e.message; } };
    $('#c-imp').onclick = () => $('#c-imp-f').click();
    $('#c-imp-f').onchange = async e => { const f = e.target.files[0]; if (!f) return; $('#c-act-err').hidden = true;
      try { const r = await fetch('/api/cons/importar', { method: 'POST', headers: { 'X-Nombre': f.name }, body: await f.arrayBuffer() }); const d = await r.json(); if (!r.ok) throw new Error(d.error);
        await cargarInfo(); } catch (er) { $('#c-act-err').hidden = false; $('#c-act-err').textContent = er.message; } e.target.value = ''; };
    $('#c-st-g').onclick = async () => { try { await api('/api/cons/spacetrack', { usuario: $('#c-st-u').value, clave: $('#c-st-c').value }); $('#c-st-c').value = ''; $('#c-st-nota').textContent = 'Guardado. Se usará si CelesTrak no responde.'; cargarInfo(); } catch (e) { $('#c-st-nota').textContent = e.message; } };
    // sub-pestañas de abajo
    document.querySelectorAll('#c-sub button').forEach(b => b.onclick = () => mostrarSub(b.dataset.v));
    mostrarSub(LS.get('sub', 'vis'));
    // enlace directo: ?sat=NORAD (seleccionar) y ?vista=2d|3d
    const q = new URLSearchParams(location.search);
    if (q.get('vista')) S.vista = q.get('vista') === '3d' ? '3d' : '2d';
    if (q.get('capas')) for (const par of q.get('capas').split(',')) { const [k, v] = par.split(':'); if (k in S.capas) S.capas[k] = v !== '0'; }   // p. ej. capas=noche:0
    if (q.get('z') != null) { S.zEnlace = +q.get('z'); const f = () => { if (W > 0) { S.m2.z = S.zEnlace; if (q.get('c')) S.m2.c = q.get('c').split(',').map(Number); limitar2d(); } else setTimeout(f, 200); }; setTimeout(f, 1500); }
    document.querySelectorAll('#c-vista button').forEach(x => x.classList.toggle('act', x.dataset.v === S.vista));
    if (q.get('sat')) { const n = +q.get('sat'); const f = () => { if (S.lista && A) { seleccionar(n, true); } else setTimeout(f, 300); }; setTimeout(f, 300); }
    $('#c-pases-b').onclick = calcularPases; $('#c-pases-h').onchange = $('#c-pases-el').onchange = $('#c-pases-solo').onchange = calcularPases;
    interaccion();
    window.addEventListener('resize', ajustar);
    requestAnimationFrame(cuadro);
  }
  function mostrarSub(v) { LS.set('sub', v); document.querySelectorAll('#c-sub button').forEach(b => b.classList.toggle('act', b.dataset.v === v));
    document.querySelectorAll('.c-subp').forEach(p => p.hidden = p.id !== 'c-sub-' + v); if (v === 'pases' && !T.pases.filas.length) calcularPases(); }
  function encuadrar() {
    if (S.vista === '3d') { const o = S.obs || { lat: -16, lon: -72 }; S.g3 = { lon: o.lon, lat: o.lat, r: 0.235 }; return; }
    const o = S.obs || { lat: -16.4, lon: -71.5 }; S.m2.c = [o.lat, o.lon]; const ang = angHuella(360, Math.min(10, S.elevMin)) * DEG * 2.4;
    for (let z = 8; z > 1; z -= 0.25) { const [x1, y1] = merc(o.lat + ang, o.lon - ang, z), [x2, y2] = merc(o.lat - ang, o.lon + ang, z); if (x2 - x1 < W * 0.95 && y2 - y1 < H * 0.95) { S.m2.z = z; break; } }
    limitar2d();
  }

  // ---------------- ratón, rueda y pellizco ----------------
  function zoom(f, px, py) {
    S.tInter = performance.now(); S.sucio = true;
    if (S.vista === '3d') { S.g3.r = Math.max(0.2, Math.min(12, S.g3.r * f)); return; }
    const m = S.m2, nz = Math.max(zMin(), Math.min(12, m.z + Math.log2(f))); const [cx, cy] = merc(m.c[0], m.c[1], m.z);
    const dx = px - W / 2, dy = py - H / 2, geo = mercInv(cx + dx, cy + dy, m.z), [gx, gy] = merc(geo[0], geo[1], nz); m.c = mercInv(gx - dx, gy - dy, nz); m.z = nz; limitar2d(); }
  function mover(dx, dy) {
    S.tInter = performance.now(); S.sucio = true;
    if (S.vista === '3d') { const R = Math.min(W, H) * S.g3.r * 2, k = 90 / R; S.g3.lon = ((S.g3.lon - dx * k + 540) % 360) - 180; S.g3.lat = Math.max(-89, Math.min(89, S.g3.lat + dy * k)); return; }
    const m = S.m2, [cx, cy] = merc(m.c[0], m.c[1], m.z); m.c = mercInv(cx - dx, cy - dy, m.z); limitar2d(); }
  function interaccion() {
    const ptr = {}; let pinch = null, ult = null, movido = 0;
    cv.addEventListener('pointerdown', e => { cv.setPointerCapture(e.pointerId); ptr[e.pointerId] = [e.clientX, e.clientY]; movido = 0; cv.style.cursor = 'grabbing';
      const ps = Object.values(ptr); if (ps.length === 2) pinch = { d: Math.hypot(ps[0][0] - ps[1][0], ps[0][1] - ps[1][1]) }; });
    cv.addEventListener('pointermove', e => { const r = cv.getBoundingClientRect(); ult = [e.clientX - r.left, e.clientY - r.top];
      if (!(e.pointerId in ptr)) { tip(ult); return; }
      const a = ptr[e.pointerId]; ptr[e.pointerId] = [e.clientX, e.clientY]; const ps = Object.values(ptr);
      if (ps.length === 2 && pinch) { const d = Math.hypot(ps[0][0] - ps[1][0], ps[0][1] - ps[1][1]); zoom(d / pinch.d, (ps[0][0] + ps[1][0]) / 2 - r.left, (ps[0][1] + ps[1][1]) / 2 - r.top); pinch.d = d; }
      else if (ps.length === 1) { movido += Math.abs(e.clientX - a[0]) + Math.abs(e.clientY - a[1]); S.arrastrando = true; mover(e.clientX - a[0], e.clientY - a[1]); } });
    const soltar = e => { const click = movido < 5 && Object.keys(ptr).length === 1; delete ptr[e.pointerId]; if (Object.keys(ptr).length < 2) pinch = null;
      if (!Object.keys(ptr).length) { cv.style.cursor = 'grab'; S.arrastrando = false; }
      if (click && e.type === 'pointerup') { const r = cv.getBoundingClientRect(), p = cerca([e.clientX - r.left, e.clientY - r.top]); if (p) seleccionar(S.lista.norad[p[2]], false); } };
    cv.addEventListener('pointerup', soltar); cv.addEventListener('pointercancel', soltar);
    cv.addEventListener('pointerleave', () => { $('#c-tip').hidden = true; });
    cv.addEventListener('dblclick', e => { const r = cv.getBoundingClientRect(); zoom(2, e.clientX - r.left, e.clientY - r.top); });
    // Gestos «cooperativos» (como Google Maps/Mapbox incrustados): dos dedos o la rueda SIN Ctrl desplazan la página y
    // nunca el mapa; acercar = pellizco del panel táctil, Ctrl + rueda, doble clic o los botones + / −; mover = arrastrar.
    cv.addEventListener('wheel', e => { if (!e.ctrlKey) return; e.preventDefault(); const r = cv.getBoundingClientRect();
      const dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY; zoom(Math.pow(2, -Math.max(-100, Math.min(100, dy)) * 0.01), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    let sobre = false; cv.addEventListener('pointerenter', () => sobre = true); cv.addEventListener('pointerleave', () => sobre = false);
    $('#c-zmas').onclick = () => zoom(1.6, W / 2, H / 2); $('#c-zmenos').onclick = () => zoom(1 / 1.6, W / 2, H / 2);
    let z0 = null; const gz = window.gestoZoom;
    window.gestoZoom = (esc_, fase) => { if (!S.activo || (!sobre && z0 == null && fase !== 'fin')) { if (gz) gz(esc_, fase); return; } const p = ult || [W / 2, H / 2];
      if (fase === 'inicio') { z0 = 1; return; } if (fase === 'fin') { z0 = null; return; } if (z0 == null) z0 = 1; zoom(esc_ / z0, p[0], p[1]); z0 = esc_; };
  }
  function cerca(p) { let m = null, d0 = 12; for (const q of S.pts) { const d = Math.hypot(q[0] - p[0], q[1] - p[1]); if (d < d0) { d0 = d; m = q; } } return m; }
  function tip(p) { const t = $('#c-tip'), q = cerca(p); if (!q || !A) { t.hidden = true; cv.style.cursor = 'grab'; return; } cv.style.cursor = 'pointer'; const i = q[2], L = S.lista;
    const e = mejores().get(L.norad[i]);
    t.innerHTML = `<div class="h">${esc(L.nombre[i])} · NORAD ${L.norad[i]}</div>elevación <b>${fmt(A.el[i], 1)}°</b> · azimut ${fmt(A.az[i], 0)}°<br>altura ${fmt(A.alt[i], 1)} km · distancia ${fmt(A.rng[i], 0)} km<br>${fmt(A.lat[i], 2)}, ${fmt(A.lon[i], 2)}`
      + (e ? `<br><b style="color:${S.colEnb(String(e.enb))}">Satélite probable del eNB ${e.enb}</b> (confianza ${e.confianza})` : '') + '<div class="nd">clic: seleccionar</div>';
    t.hidden = false; t.style.left = Math.min(p[0] + 14, W - 260) + 'px'; t.style.top = Math.min(p[1] + 12, H - 110) + 'px'; }

  // ---------------- API pública ----------------
  window.Cons = {
    montar,
    activar(si) { S.activo = si; if (si) { ajustar(); cargarMundo(); cargarInfo(); if (!S.encuadrado) { S.encuadrado = true; setTimeout(encuadrar, 50); } } },
    sesion(tUtc, corre) { if (!tUtc) return; const t = Date.parse(tUtc) / 1000; if (t !== S.tSesion) { S.tSesion = t; S.tSesionRecibida = Date.now(); } S.sesionCorre = corre;
      if (corre && !S.modoAuto && S.modo === 'vivo' && Math.abs(t - Date.now() / 1000) > 120) { S.modoAuto = true; ponerModo('sesion'); } },
    identificacion(d) { S.ident = d; },
    colores(f) { S.colEnb = f; },
    info() { cargarInfo(); },
    irA(norad, t) { ponerModo('manual'); S.play = false; S.t = t; S.pos = null; seleccionar(norad, false); setTimeout(() => centrarEn(norad), 400); },
    obs(o) { S.obs = o; },
  };
})();

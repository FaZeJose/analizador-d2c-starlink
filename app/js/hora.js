// Hora de Perú (Lima, UTC−5, sin horario de verano) para todo el programa. Los datos se guardan en UTC; solo al mostrarlos
// o al escribir una fecha se pasa a hora de Perú. No depende de la zona horaria configurada en la PC.
(function () {
  const D = 5 * 3600, dos = n => String(n).padStart(2, '0');
  // acepta segundos Unix o un texto ISO (sin zona = UTC)
  const seg = x => typeof x === 'number' ? x : (x ? Date.parse(/Z$|[+-]\d\d:\d\d$/.test(x) ? x : x + 'Z') / 1000 : NaN);
  const d = x => new Date((seg(x) - D) * 1000);
  const si = (x, f) => isFinite(seg(x)) ? f(d(x)) : '—';
  const DIAS = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
  const MES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  const hora = x => si(x, v => v.toISOString().slice(11, 19));
  const fecha = x => si(x, v => `${dos(v.getUTCDate())}/${dos(v.getUTCMonth() + 1)}/${v.getUTCFullYear()}`);
  const fechaHora = x => si(x, () => fecha(x) + ' ' + hora(x));
  const larga = x => si(x, v => `${DIAS[v.getUTCDay()]} ${v.getUTCDate()} de ${MES[v.getUTCMonth()]} de ${v.getUTCFullYear()}`);
  // «16/12/2026» (o 16/12, o 16-12-26) y «14:30» (o 14:30:15, 1430, 14) en hora de Perú -> segundos Unix; null si no vale.
  // Lo que falte se toma de la hora base (t0).
  function deTexto(f, h, t0) {
    const b = d(t0); let dd = b.getUTCDate(), mm = b.getUTCMonth() + 1, aa = b.getUTCFullYear();
    const pf = String(f).trim(); if (pf) { const p = pf.split(/[^0-9]+/).filter(Boolean).map(Number); if (!p.length || p.length > 3) return null;
      if (p[0] > 1000) [aa, mm, dd] = [p[0], p[1] ?? mm, p[2] ?? dd]; else { dd = p[0]; mm = p[1] ?? mm; if (p[2] != null) aa = p[2] < 100 ? 2000 + p[2] : p[2]; } }
    let ph = String(h).trim(); let q = [0, 0, 0];
    const pm = /p\.?\s*m/i.test(ph), am = /a\.?\s*m/i.test(ph);
    if (ph) { ph = ph.replace(/[^0-9]+/g, ' ').trim(); if (/^\d{3,6}$/.test(ph)) ph = (ph.length % 2 ? '0' + ph : ph).match(/../g).join(' ');
      q = ph.split(' ').map(Number); if (!q.length || q.length > 3 || q.some(v => !isFinite(v))) return null; while (q.length < 3) q.push(0); }
    if (pm && q[0] < 12) q[0] += 12; if (am && q[0] === 12) q[0] = 0;
    if (q[0] > 23 || q[1] > 59 || q[2] > 59 || mm < 1 || mm > 12 || dd < 1 || aa < 1990 || aa > 2100) return null;
    const ms = Date.UTC(aa, mm - 1, dd, q[0], q[1], q[2]); if (new Date(ms).getUTCDate() !== dd) return null;   // 31/02
    return ms / 1000 + D;
  }
  window.HoraPeru = { hora, fecha, fechaHora, larga, deTexto };
})();

// Estructura de la trama LTE FDD de cada haz satelital (D2C), con lo que de verdad se decodificó.
// Lo fijo de LTE (36.211) se dibuja; los parámetros (ancho, CFI, PHICH, puertos, CP, SFN, programación de los SI,
// PCI → desplazamiento de las CRS) salen del MIB y del SIB1 de cada PCI (motor: res.trama).
(function () {
  'use strict';
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const COL = { pdcch: '#f2b84b', pss: '#d6336c', sss: '#7048e8', pbch: '#0a76d8', sib1: '#2f9e44', si: '#0c8599', crs: '#0c2b40',
    datos: '#e8f1f7', borde: '#c3d4df', texto: '#0c2b40', suave: '#5d7889' };
  const BW = { 6: 1.4, 15: 3, 25: 5, 50: 10, 75: 15, 100: 20 };

  // «SI-1:rf32[] SI-2:rf32[sibType3]» → [{n:1, rf:32, sibs:['SIB2']}, {n:2, rf:32, sibs:['SIB3']}]
  function sched(s) {
    const out = [];
    for (const m of String(s || '').matchAll(/SI-(\d+):rf(\d+)\[([^\]]*)\]/g)) {
      const sibs = m[3].split(/[ ,]+/).filter(Boolean).map(x => x.replace(/^sibType/i, 'SIB'));
      if (+m[1] === 1) sibs.unshift('SIB2');            // el SIB2 va siempre en el primer SI (36.331)
      out.push({ n: +m[1], rf: +m[2], sibs });
    }
    return out;
  }

  function rect(x, y, w, h, c, extra = '') { return `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${c}" ${extra}/>`; }
  function txt(x, y, t, o = {}) {
    return `<text x="${x}" y="${y}" font-size="${o.s || 12}" fill="${o.c || COL.texto}" text-anchor="${o.a || 'start'}" font-weight="${o.w || 400}" font-family="Outfit,system-ui,sans-serif">${t}</text>`; }

  // --- 1. trama de radio de 10 ms: qué va en cada subtrama ---
  function svgTrama(t) {
    const cfi = t.cfi || 2, W = 900, x0 = 60, sw = 82, y0 = 46, h = 120;
    let g = txt(x0, 22, `Trama de radio · 10 ms · 10 subtramas de 1 ms (2 ranuras de 0,5 ms, ${t.cp === 'ext' ? '6' : '7'} símbolos OFDM cada una)`, { s: 13, w: 600 });
    for (let k = 0; k < 10; k++) {
      const x = x0 + k * sw;
      g += rect(x, y0, sw - 2, h, COL.datos, `stroke="${COL.borde}"`);
      g += rect(x, y0, (sw - 2) * cfi / 14, h, COL.pdcch);                                     // región de control
      if (k === 0 || k === 5) {
        const cy = y0 + h / 2 - 14;
        g += rect(x + (sw - 2) * 5 / 14, cy, (sw - 2) / 14, 28, COL.sss) + rect(x + (sw - 2) * 6 / 14, cy, (sw - 2) / 14, 28, COL.pss);
      }
      if (k === 0) g += rect(x + (sw - 2) * 7 / 14, y0 + h / 2 - 14, (sw - 2) * 4 / 14, 28, COL.pbch);
      if (k === 5) g += rect(x + (sw - 2) * 9 / 14, y0 + 20, (sw - 2) * 4 / 14, 18, COL.sib1);
      g += txt(x + (sw - 2) / 2, y0 + h + 16, `sf ${k}`, { a: 'middle', s: 12, c: COL.suave });
    }
    g += txt(x0 - 8, y0 + 12, 'frec.', { a: 'end', s: 11, c: COL.suave }) + txt(x0 - 8, y0 + h, 'tiempo →', { a: 'end', s: 11, c: COL.suave });
    const ley = [[COL.pdcch, `PDCCH/PCFICH/PHICH (CFI = ${t.cfi ?? '?'} símb.)`], [COL.pss, 'PSS'], [COL.sss, 'SSS'], [COL.pbch, 'PBCH (MIB)'],
      [COL.sib1, 'SIB1 (sf 5, tramas pares)'], [COL.datos, 'PDSCH (datos)']];
    let lx = x0; ley.forEach(([c, l]) => { g += rect(lx, y0 + h + 30, 14, 14, c, `stroke="${COL.borde}"`) + txt(lx + 19, y0 + h + 42, l, { s: 12 }); lx += 19 + l.length * 6.3 + 18; });
    return `<svg viewBox="0 0 ${W} ${y0 + h + 54}" class="trama-svg" role="img" aria-label="Trama de radio LTE">${g}</svg>`;
  }

  // --- 2. 32 tramas (320 ms): SIB1 cada 80 ms (repetido en tramas pares) y ventanas SI ---
  function svgTiempo(t) {
    const si = sched(t.sched), win = t.si_win_ms || 20, N = 32, W = 900, x0 = 60, fw = (W - x0 - 10) / N, y0 = 34;
    let g = txt(x0, 18, `Programación en el tiempo · ${N} tramas = 320 ms (SFN ${t.sfn != null ? 'decodificado: ' + t.sfn : '—'})`, { s: 13, w: 600 });
    for (let f = 0; f < N; f++) {
      const x = x0 + f * fw;
      g += rect(x, y0, fw - 1, 26, COL.datos, `stroke="${COL.borde}"`);
      if (f % 2 === 0) g += rect(x + fw * 0.5, y0 + 3, fw * 0.1 + 1, 20, COL.sib1);                       // sf5 de tramas pares
      if (f % 8 === 0) { g += `<line x1="${x}" x2="${x}" y1="${y0 - 4}" y2="${y0 + 30}" stroke="${COL.sib1}" stroke-width="2"/>`; g += txt(x + 2, y0 + 42, `SFN ${f}`, { s: 10.5, c: COL.suave }); }
    }
    g += txt(x0 - 8, y0 + 18, 'SIB1', { a: 'end', s: 11.5, c: COL.sib1, w: 600 });
    let y = y0 + 54;
    si.forEach((s, i) => {
      // ventana del SI n: empieza en (n-1)·w ms dentro del periodo (x = (n-1)·w; SFN mod T = floor(x/10), sf = x mod 10)
      const ini = (s.n - 1) * win, per = s.rf;
      g += txt(x0 - 8, y + 16, `SI-${s.n}`, { a: 'end', s: 11.5, c: COL.si, w: 600 });
      g += rect(x0, y, N * fw - 1, 22, '#f5f9fc', `stroke="${COL.borde}"`);
      for (let p = 0; p * per < N; p++) {
        const xi = x0 + (p * per + ini / 10) * fw, ww = Math.max(3, win / 10 * fw);
        g += rect(xi, y + 2, ww, 18, COL.si, 'opacity=".85"');
      }
      g += txt(x0 + N * fw + 0, y + 36, `${s.sibs.join(' + ') || '—'} · periodo ${s.rf} tramas (${s.rf * 10} ms) · ventana ${win} ms desde ${ini} ms`, { a: 'end', s: 11.5, c: COL.suave });
      y += 46;
    });
    if (!si.length) { g += txt(x0, y + 12, 'Programación de los SI: sin dato (hace falta el SIB1 de este haz).', { s: 12, c: COL.suave }); y += 24; }
    return `<svg viewBox="0 0 ${W} ${y + 4}" class="trama-svg" role="img" aria-label="SIB1 y ventanas SI">${g}</svg>`;
  }

  // --- 3. rejilla de recursos: un bloque de recursos (12 subportadoras × 14 símbolos) con las CRS del PCI ---
  function svgRejilla(t, pci) {
    const cfi = t.cfi || 2, nsym = t.cp === 'ext' ? 12 : 14, c = 26, x0 = 70, y0 = 30, vs = (pci ?? 0) % 6, puertos = t.puertos || 1;
    let g = txt(x0, 18, `Un bloque de recursos (PRB) de la subtrama 0 · 12 subportadoras × ${nsym} símbolos · 180 kHz × 1 ms`, { s: 13, w: 600 });
    const crsSym = nsym === 14 ? { 0: 0, 4: 3, 7: 0, 11: 3 } : { 0: 0, 3: 3, 6: 0, 9: 3 };
    for (let l = 0; l < nsym; l++) for (let k = 0; k < 12; k++) {
      const x = x0 + l * c, y = y0 + (11 - k) * c;
      let col = l < cfi ? COL.pdcch : COL.datos;
      if (l in crsSym && ((k - (crsSym[l] + vs)) % 6 + 6) % 6 === 0) col = COL.crs;
      if (puertos > 1 && l in crsSym && ((k - (crsSym[l] + 3 + vs)) % 6 + 6) % 6 === 0) col = '#5d7889';
      g += rect(x + 1, y + 1, c - 2, c - 2, col, 'rx="3"');
    }
    for (let l = 0; l < nsym; l++) g += txt(x0 + l * c + c / 2, y0 + 12 * c + 16, l, { a: 'middle', s: 11, c: COL.suave });
    for (let k = 0; k < 12; k += 3) g += txt(x0 - 8, y0 + (11 - k) * c + c / 2 + 4, k, { a: 'end', s: 11, c: COL.suave });
    g += txt(x0 + nsym * c / 2, y0 + 12 * c + 34, 'símbolo OFDM (ranura 0 | ranura 1)', { a: 'middle', s: 11.5, c: COL.suave });
    g += `<line x1="${x0 + (nsym / 2) * c}" x2="${x0 + (nsym / 2) * c}" y1="${y0 - 4}" y2="${y0 + 12 * c + 4}" stroke="${COL.texto}" stroke-dasharray="4 3"/>`;
    const xt = x0 + nsym * c + 28;
    g += rect(xt, y0 + 4, 14, 14, COL.crs) + txt(xt + 20, y0 + 16, `CRS puerto 0 (señal de referencia: el RSRP oficial se mide aquí)`, { s: 12 });
    if (puertos > 1) g += rect(xt, y0 + 26, 14, 14, '#5d7889') + txt(xt + 20, y0 + 38, 'CRS puerto 1', { s: 12 });
    g += rect(xt, y0 + 48, 14, 14, COL.pdcch) + txt(xt + 20, y0 + 60, `región de control: ${cfi} símbolo(s) (CFI)`, { s: 12 });
    g += rect(xt, y0 + 70, 14, 14, COL.datos, `stroke="${COL.borde}"`) + txt(xt + 20, y0 + 82, 'PDSCH (datos, SIB, paging)', { s: 12 });
    g += txt(xt, y0 + 116, `Desplazamiento de las CRS: v_shift = PCI mod 6 = ${pci ?? '?'} mod 6 = ${vs}`, { s: 12.5, w: 600 });
    g += txt(xt, y0 + 136, 'Cada haz (PCI) pone sus CRS en otras subportadoras: así', { s: 12, c: COL.suave });
    g += txt(xt, y0 + 152, 'dos haces vecinos interfieren menos entre sí.', { s: 12, c: COL.suave });
    g += txt(xt, y0 + 184, `En los 6 PRB centrales de la subtrama 0 van además la SSS`, { s: 12, c: COL.suave });
    g += txt(xt, y0 + 200, `(símb. 5), la PSS (símb. 6) y el PBCH (símb. 7–10).`, { s: 12, c: COL.suave });
    return `<svg viewBox="0 0 ${xt + 400} ${y0 + 12 * c + 44}" class="trama-svg" role="img" aria-label="Rejilla de recursos">${g}</svg>`;
  }

  function parametros(h, pci) {
    const t = h.trama || {}, si = sched(t.sched), prb = t.prb || h.mib_prb;
    const plmn = (h.plmn || []).map(p => p.mcc + '-' + p.mnc).join(', ');
    const f = [
      ['Tecnología', 'LTE FDD (4G), satélite Direct-to-Cell', 'banda 2 = FDD; no hay SIB19 (no es NR-NTN Rel-17)'],
      ['Numerología', 'Δf = 15 kHz · Ts = 1/30,72 MHz', 'fija en LTE (36.211)'],
      ['Prefijo cíclico', t.cp === 'ext' ? 'extendido (6 símb./ranura)' : (t.cp ? 'normal (7 símb./ranura)' : 'normal'), 'detección PSS/SSS'],
      ['Ancho de banda', prb ? `${BW[prb] ?? '?'} MHz = ${prb} PRB = ${prb * 12} subportadoras` : null, 'MIB'],
      ['Puertos de antena (CRS)', t.puertos ?? h.puertos, 'máscara del CRC del PBCH (MIB)'],
      ['PHICH', (t.phich_len || t.phich_ng) ? `duración ${t.phich_len === 'ext' ? 'extendida' : 'normal'} · Ng = ${t.phich_ng ?? '?'}` : null, 'MIB'],
      ['SFN (número de trama)', t.sfn, 'MIB (8 bits) + posición en las 4 repeticiones del PBCH'],
      ['CFI (símbolos de control)', t.cfi, 'búsqueda a ciegas del SIB1 (el PCFICH no se lee con SINR < 0)'],
      ['DCI del SIB1', t.dci_L ? 'formato 1A (asignación localizada)' : null, 'deducido en la búsqueda a ciegas del SIB1'],
      ['SIB1 (PDSCH)', t.sib1_mcs != null ? `MCS ${t.sib1_mcs}${t.dci_L ? ` · ${t.dci_L} PRB` : ''} · sf 5 de tramas pares, periodo 80 ms` : 'sf 5 de tramas pares, periodo 80 ms', 'DCI + 36.331'],
      ['Ventana SI', t.si_win_ms ? `${t.si_win_ms} ms` : null, 'SIB1'],
      ['Mensajes SI', si.length ? si.map(s => `SI-${s.n}: ${s.sibs.join('+')} cada ${s.rf * 10} ms`).join(' · ') : null, 'SIB1 (schedulingInfoList)'],
      ['systemInfoValueTag', t.si_tag, 'SIB1'],
      ['PLMN', plmn || null, 'SIB1'],
      ['TAC', h.tac, 'SIB1 (cambia con el haz/satélite)'],
      ['Cell ID (ECI)', h.eci != null ? `${h.eci} = eNB ${h.enb} × 256 + celda ${h.celda}` : null, 'SIB1'],
      ['PCI', pci != null ? `${pci} = 3 × ${Math.floor(pci / 3)} (SSS) + ${pci % 3} (PSS)` : null, 'PSS + SSS'],
      ['Banda (SIB1)', t.freq_band, 'SIB1'],
      ['q-RxLevMin', t.q_rx_lev_min_dbm != null ? `${t.q_rx_lev_min_dbm} dBm` : null, 'SIB1: RSRP mínimo para acampar'],
      ['P-max', t.p_max != null ? `${t.p_max} dBm` : null, 'SIB1: potencia máx. del teléfono'],
      ['Celda bloqueada', t.cell_barred === 'notBarred' ? 'no' : t.cell_barred, 'SIB1'],
      ['Reselección intra-frecuencia', t.intra_freq_resel === 'allowed' ? 'permitida' : t.intra_freq_resel, 'SIB1'],
    ];
    return `<table class="tbl-trama"><thead><tr><th>Parámetro</th><th>Valor de este haz</th><th>De dónde sale</th></tr></thead><tbody>${
      f.map(([a, b, c]) => `<tr><td>${a}</td><td><b>${b == null || b === '' ? '<span class="nd">—</span>' : esc(b)}</b></td><td class="nd">${c}</td></tr>`).join('')}</tbody></table>`;
  }

  let sel = null;
  function pintar(el, haces) {
    if (!el) return;
    const lista = Object.entries(haces || {}).filter(([, h]) => h && (h.sib1_ok || h.mib_ok || h.mib_prb))
      .sort((a, b) => (b[1].sib1_ok - a[1].sib1_ok) || (+a[0] - +b[0]));
    if (!lista.length) { el.innerHTML = '<p class="nota">Todavía no hay haces con MIB decodificado en esta sesión. Inicia un seguimiento: cada haz (PCI) con MIB/SIB1 aparece aquí con su estructura de trama.</p>'; sel = null; return; }
    if (sel == null || !lista.some(([p]) => p === sel)) sel = lista[0][0];
    const clave = JSON.stringify([sel, lista.map(([p, h]) => [p, h.t_utc, h.sib1_ok])]);
    if (el.dataset.clave === clave) return;                  // nada nuevo: no se redibuja
    el.dataset.clave = clave;
    const h = haces[sel], t = h.trama || {};
    el.innerHTML = `<div class="trama-sel">${lista.map(([p, x]) => `<button class="tbl-b${p === sel ? ' act' : ''}" data-pci="${p}">PCI ${p}${x.enb != null ? ' · eNB ' + x.enb : ''}${x.sib1_ok ? '' : ' (solo MIB)'}</button>`).join('')}</div>
      ${!h.trama ? '<p class="nota">Este haz se decodificó antes de que el motor guardara la estructura de trama: reinicia el seguimiento para verla completa.</p>' : ''}
      <div class="trama-grid"><div>${svgTrama(t)}${svgTiempo(t)}${svgRejilla(t, +sel)}</div><div>${parametros(h, +sel)}</div></div>`;
    el.querySelectorAll('.trama-sel button').forEach(b => b.onclick = () => { sel = b.dataset.pci; el.dataset.clave = ''; pintar(el, haces); });
  }
  window.Trama = { pintar, sched };
})();

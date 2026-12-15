// Tabla de datos reutilizable (Analizador D2C Starlink). Pautas de tablas de datos profesionales (Carbon, Primer, Supabase,
// Wix): cabecera fija, orden por columna con indicador, columnas redimensionables y elegibles (con conjuntos
// predefinidos), primera columna fija al desplazar en horizontal, densidad, filtro rápido, pausa, exportar CSV y
// filas ESTABLES: al llegar datos nuevos cada segundo las filas no se recrean ni saltan (se actualizan celda a celda
// y se conserva la fila seleccionada). Preferencias por tabla en localStorage.
(function () {
  const LS = {
    get(k, d) { try { const v = localStorage.getItem('tabla:' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('tabla:' + k, JSON.stringify(v)); } catch (e) { /* sin almacenamiento */ } },
  };
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const num = v => (typeof v === 'number' && isFinite(v)) ? v : null;

  class Tabla {
    /* op: {id, columnas:[{k, t (título), u (unidad), d (descripción), tipo:'num'|'txt'|'hora', dec, html:(fila)=>html,
            valor:(fila)=>valor para ordenar/CSV, izq, min, ancho, oculta}], clave:(fila)=>id, conjuntos:{nombre:[k...]},
            orden:{k, dir:1|-1}, vacio, alClic:(fila)=>..., altoMax, titulo, sinBarra, pausable(def. true), densidad} */
    constructor(cont, op) {
      this.op = op; this.cont = typeof cont === 'string' ? document.querySelector(cont) : cont;
      this.cols = op.columnas; this.id = op.id;
      const pref = LS.get(this.id, {});
      this.visibles = new Set(pref.visibles || this.cols.filter(c => !c.oculta).map(c => c.k));
      this.anchos = pref.anchos || {};
      this.orden = pref.orden !== undefined ? pref.orden : (op.orden || null);
      this.densa = pref.densa ?? (op.densidad === 'compacta');
      this.filtro = ''; this.pausada = false; this.pendiente = null; this.filas = []; this.sel = null; this.nuevas = 0;
      this.filasDom = new Map();
      this._montar();
    }
    _guardar() { LS.set(this.id, { visibles: [...this.visibles], anchos: this.anchos, orden: this.orden, densa: this.densa }); }
    _montar() {
      const op = this.op;
      this.cont.classList.add('tbl');
      this.cont.innerHTML = `${op.sinBarra ? '' : `<div class="tbl-barra">
          <input class="tbl-buscar" type="search" placeholder="Filtrar filas…" aria-label="Filtrar filas">
          <span class="tbl-info"></span><span class="esp"></span>
          ${op.pausable === false ? '' : '<button class="tbl-b tbl-pausa" title="Congela la tabla para leerla con calma; los datos siguen llegando">❚❚ Pausar</button>'}
          <button class="tbl-b tbl-dens" title="Filas más juntas o más separadas">≡</button>
          <div class="tbl-menu-w"><button class="tbl-b tbl-cols" title="Elegir columnas">Columnas ▾</button><div class="tbl-menu" hidden></div></div>
          <button class="tbl-b tbl-csv" title="Descargar lo que se ve (con el filtro y el orden actuales)">CSV</button></div>`}
        <div class="tbl-scroll"${op.altoMax ? ` style="max-height:${op.altoMax}px"` : ''}><table><thead><tr></tr></thead><tbody></tbody></table></div>`;
      this.scroll = this.cont.querySelector('.tbl-scroll'); this.thead = this.cont.querySelector('thead tr'); this.tbody = this.cont.querySelector('tbody');
      this.cont.classList.toggle('densa', this.densa);
      const q = s => this.cont.querySelector(s);
      if (!op.sinBarra) {
        q('.tbl-buscar').oninput = e => { this.filtro = e.target.value.trim().toLowerCase(); this._pintar(true); };
        const bp = q('.tbl-pausa'); if (bp) bp.onclick = () => this.pausar(!this.pausada);
        q('.tbl-dens').onclick = () => { this.densa = !this.densa; this.cont.classList.toggle('densa', this.densa); this._guardar(); };
        q('.tbl-csv').onclick = () => this.csv();
        const menu = q('.tbl-menu');
        q('.tbl-cols').onclick = e => { e.stopPropagation(); menu.hidden = !menu.hidden; if (!menu.hidden) this._menu(); };
        document.addEventListener('click', e => { if (!menu.contains(e.target)) menu.hidden = true; });
      }
      this.scroll.addEventListener('scroll', () => this.cont.classList.toggle('desplazada', this.scroll.scrollLeft > 2));
      this.tbody.addEventListener('click', e => {
        const tr = e.target.closest('tr[data-k]'); if (!tr) return;
        const k = tr.dataset.k; this.sel = this.sel === k ? null : k; this._marcarSel();
        const f = this.filas.find(f => String(this.op.clave(f)) === k);
        if (this.op.alClic) this.op.alClic(this.sel ? f : null);
      });
      this._cabecera();
    }
    _menu() {
      const m = this.cont.querySelector('.tbl-menu'), cj = this.op.conjuntos || {};
      m.innerHTML = (Object.keys(cj).length ? `<div class="tbl-cj">${Object.keys(cj).map(n => `<button class="tbl-b" data-cj="${esc(n)}">${esc(n)}</button>`).join('')}<button class="tbl-b" data-cj="*">Todas</button></div>` : '')
        + this.cols.map(c => `<label><input type="checkbox" data-k="${c.k}" ${this.visibles.has(c.k) ? 'checked' : ''} ${c.fija ? 'disabled' : ''}> ${esc(c.t)}${c.u ? ` <span class="u">${esc(c.u)}</span>` : ''}</label>`).join('')
        + `<button class="tbl-b tbl-reset">Restablecer anchos</button>`;
      m.querySelectorAll('input').forEach(i => i.onchange = () => { i.checked ? this.visibles.add(i.dataset.k) : this.visibles.delete(i.dataset.k); this._guardar(); this._cabecera(); this._pintar(true); });
      m.querySelectorAll('[data-cj]').forEach(b => b.onclick = () => {
        const v = b.dataset.cj === '*' ? this.cols.map(c => c.k) : cj[b.dataset.cj];
        this.visibles = new Set([...this.cols.filter(c => c.fija).map(c => c.k), ...v]); this._guardar(); this._cabecera(); this._pintar(true); this._menu(); });
      m.querySelector('.tbl-reset').onclick = () => { this.anchos = {}; this._guardar(); this._cabecera(); };
    }
    colsVis() { return this.cols.filter(c => this.visibles.has(c.k) || c.fija); }
    _cabecera() {
      const cs = this.colsVis();
      this.thead.innerHTML = cs.map((c, i) => {
        const o = this.orden && this.orden.k === c.k ? (this.orden.dir > 0 ? ' ▲' : ' ▼') : '';
        const w = this.anchos[c.k] || c.ancho;
        return `<th data-k="${c.k}" class="${c.izq ? 'izq' : ''}${i === 0 ? ' fija' : ''}${o ? ' ord' : ''}" ${w ? `style="width:${w}px;min-width:${w}px;max-width:${w}px"` : ''}
          title="${esc((c.d || c.t) + (c.u ? ' (' + c.u + ')' : '') + ' · clic: ordenar')}"><span>${esc(c.t)}${c.u ? `<small> ${esc(c.u)}</small>` : ''}${o}</span><i class="tbl-asa"></i></th>`; }).join('');
      this.thead.querySelectorAll('th').forEach(th => {
        th.onclick = e => { if (e.target.classList.contains('tbl-asa')) return; const k = th.dataset.k;
          if (!this.orden || this.orden.k !== k) this.orden = { k, dir: (this.cols.find(c => c.k === k).tipo === 'num') ? -1 : 1 };
          else if (this.orden.dir === (this.cols.find(c => c.k === k).tipo === 'num' ? -1 : 1)) this.orden.dir *= -1; else this.orden = this.op.orden || null;
          this._guardar(); this._cabecera(); this._pintar(true); };
        const asa = th.querySelector('.tbl-asa');
        asa.onpointerdown = e => { e.preventDefault(); e.stopPropagation(); const x0 = e.clientX, w0 = th.getBoundingClientRect().width; asa.setPointerCapture(e.pointerId);
          asa.onpointermove = ev => { const w = Math.max(40, Math.round(w0 + ev.clientX - x0)); th.style.width = th.style.minWidth = th.style.maxWidth = w + 'px'; this.anchos[th.dataset.k] = w; };
          asa.onpointerup = () => { asa.onpointermove = null; this._guardar(); this._pintar(true); }; };
        asa.ondblclick = e => { e.stopPropagation(); delete this.anchos[th.dataset.k]; this._guardar(); this._cabecera(); this._pintar(true); };
      });
    }
    valor(c, f) { return c.valor ? c.valor(f) : f[c.k]; }
    texto(c, f) {
      if (c.html) return c.html(f);
      const v = this.valor(c, f);
      if (v == null || (typeof v === 'number' && !isFinite(v))) return '<span class="nd">—</span>';
      if (c.tipo === 'num') return Number(v).toFixed(c.dec ?? 0).replace('.', ',').replace('-', '−');
      return esc(v);
    }
    pausar(p) {
      this.pausada = p; const b = this.cont.querySelector('.tbl-pausa');
      if (b) { b.textContent = p ? '▶ Reanudar' : '❚❚ Pausar'; b.classList.toggle('act', p); }
      this.cont.classList.toggle('en-pausa', p);
      if (!p && this.pendiente) { this.filas = this.pendiente; this.pendiente = null; this.nuevas = 0; this._pintar(true); } else this._info();
    }
    datos(filas, opciones) {
      if (this.pausada) { this.pendiente = filas; this.nuevas++; this._info(); return; }
      this.filas = filas || []; this._pintar(false, opciones);
    }
    vistas() {
      let fs = this.filas.slice();
      if (this.filtro) { const cs = this.colsVis(); fs = fs.filter(f => cs.some(c => String(this.valor(c, f) ?? '').toLowerCase().includes(this.filtro))); }
      if (this.orden) { const c = this.cols.find(c => c.k === this.orden.k);
        if (c) { const d = this.orden.dir; fs.sort((a, b) => { const x = this.valor(c, a), y = this.valor(c, b);
          if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
          return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'es', { numeric: true })) * d; }); } }
      return fs;
    }
    _info() {
      const i = this.cont.querySelector('.tbl-info'); if (!i) return;
      const v = this.vistas().length, t = this.filas.length;
      i.innerHTML = `${v}${v !== t ? ' de ' + t : ''} fila${t === 1 ? '' : 's'}` + (this.pausada ? ` · <b class="tbl-p">en pausa${this.nuevas ? ` · ${this.nuevas} actualizaci${this.nuevas === 1 ? 'ón' : 'ones'} sin mostrar` : ''}</b>` : '');
    }
    _pintar(forzar) {
      const cs = this.colsVis(), fs = this.vistas(), clave = this.op.clave;
      this._info();
      if (!fs.length) { this.filasDom.clear(); this.tbody.innerHTML = `<tr class="vacia"><td colspan="${cs.length}">${this.filas.length ? 'Ninguna fila coincide con el filtro.' : (this.op.vacio || 'Sin datos todavía.')}</td></tr>`; return; }
      const ks = fs.map(f => String(clave(f)));
      const firma = cs.map(c => c.k).join('|');
      const mismo = !forzar && this.firma === firma && ks.length === this.ultKs?.length && ks.every((k, i) => k === this.ultKs[i]);
      if (mismo) {             // mismas filas en el mismo orden: solo cambiar el contenido de las celdas que cambian
        fs.forEach((f, i) => { const tr = this.filasDom.get(ks[i]); if (!tr) return; tr.className = (this.op.claseFila ? this.op.claseFila(f) : '') + (ks[i] === this.sel ? ' sel' : '');
          cs.forEach((c, j) => { const h = this.texto(c, f); const td = tr.children[j]; if (td._h !== h) { td.innerHTML = h; td._h = h; } }); });
        return;
      }
      this.firma = firma; this.ultKs = ks; this.filasDom.clear();
      const frag = document.createDocumentFragment();
      fs.forEach((f, i) => { const tr = document.createElement('tr'); tr.dataset.k = ks[i];
        tr.className = (this.op.claseFila ? this.op.claseFila(f) : '') + (ks[i] === this.sel ? ' sel' : '');
        cs.forEach((c, j) => { const td = document.createElement('td'); const h = this.texto(c, f); td.innerHTML = h; td._h = h;
          td.className = (c.izq ? 'izq' : '') + (j === 0 ? ' fija' : ''); const w = this.anchos[c.k] || c.ancho;
          if (w) td.style.maxWidth = w + 'px'; tr.appendChild(td); });
        frag.appendChild(tr); this.filasDom.set(ks[i], tr); });
      this.tbody.replaceChildren(frag);
    }
    _marcarSel() { this.tbody.querySelectorAll('tr[data-k]').forEach(tr => tr.classList.toggle('sel', tr.dataset.k === this.sel)); }
    seleccionar(k) { this.sel = k == null ? null : String(k); this._marcarSel(); }
    csv() {
      const cs = this.colsVis(), fs = this.vistas();
      const c1 = v => { const s = v == null ? '' : String(v); return /[",;\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
      const txt = [cs.map(c => c1(c.t + (c.u ? ' (' + c.u + ')' : ''))).join(','), ...fs.map(f => cs.map(c => c1(c.csv ? c.csv(f) : this.valor(c, f))).join(','))].join('\n');
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], { type: 'text/csv' }));
      a.download = `${this.id}_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }
  }
  window.Tabla = Tabla;
})();

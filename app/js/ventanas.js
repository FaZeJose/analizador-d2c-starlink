// Ventanas flotantes del Analizador D2C Starlink (información, ayudas).
// - Se abren grandes y centradas (≈ 86 % de la pantalla) con el programa detrás, oscurecido.
// - Se mueven arrastrando la barra de título y cambian de tamaño desde cualquier borde o esquina (como en Windows).
//   Al soltar la barra contra un borde se ajustan: izquierda/derecha = media pantalla, arriba = maximizada,
//   esquina = un cuarto. Doble clic en la barra: maximizar / restaurar.
// - «Fijar»: la ventana se queda visible donde está mientras sigues usando el programa (sin fondo oscuro).
// - Sin fijar: en cuanto vuelves al programa (clic fuera o Esc) la ventana pasa a segundo plano; queda un botón
//   abajo a la derecha para traerla otra vez. «×» la cierra del todo.
// - Posición y tamaño se recuerdan por ventana (localStorage, si está disponible).
(function () {
  const LS = { get(k) { try { return JSON.parse(localStorage.getItem('vt:' + k)); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem('vt:' + k, JSON.stringify(v)); } catch (e) { /* */ } } };
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const V = new Map();          // id -> {el, fija, atras, geom, titulo, previa}
  let z = 100, fondo = null, dock = null, guia = null;
  const MARGEN = 8, PEGA = 14;

  function base() {
    if (fondo) return;
    fondo = document.createElement('div'); fondo.className = 'vt-fondo'; fondo.hidden = true;
    fondo.addEventListener('pointerdown', e => { e.preventDefault(); aSegundoPlano(); });
    dock = document.createElement('div'); dock.className = 'dock';
    guia = document.createElement('div'); guia.className = 'vt-guia'; guia.hidden = true;
    document.body.append(fondo, dock, guia);
    document.addEventListener('keydown', e => { if (e.key !== 'Escape') return; const v = arriba(true); if (v) { e.preventDefault(); atras(v.id); } });
    window.addEventListener('resize', () => V.forEach(v => { if (!v.atras) poner(v, v.geom); }));
  }
  const vista = () => ({ W: window.innerWidth, H: window.innerHeight });
  function inicial() { const { W, H } = vista(), w = Math.min(1240, Math.round(W * 0.86)), h = Math.round(H * 0.86); return { x: Math.round((W - w) / 2), y: Math.round((H - h) / 2), w, h }; }
  function limitar(g) { const { W, H } = vista(); const w = Math.max(320, Math.min(g.w, W - 2 * MARGEN)), h = Math.max(200, Math.min(g.h, H - 2 * MARGEN));
    return { w, h, x: Math.max(MARGEN - w + 120, Math.min(g.x, W - 120)), y: Math.max(MARGEN, Math.min(g.y, H - 48)) }; }
  function poner(v, g) { v.geom = limitar(g); const s = v.el.style; s.left = v.geom.x + 'px'; s.top = v.geom.y + 'px'; s.width = v.geom.w + 'px'; s.height = v.geom.h + 'px'; }
  function guardar(v) { LS.set(v.id, { geom: v.geom, fija: v.fija }); }
  function alFrente(v) { v.el.style.zIndex = ++z; }
  function arriba(soloSueltas) { let m = null; V.forEach(v => { if (v.atras || (soloSueltas && v.fija)) return; if (!m || +v.el.style.zIndex > +m.el.style.zIndex) m = v; }); return m; }
  function actualizarFondo() { let hay = false; V.forEach(v => { if (!v.atras && !v.fija) hay = true; }); fondo.hidden = !hay; }
  function actualizarDock() {
    dock.innerHTML = ''; V.forEach(v => { if (!v.atras) return; const b = document.createElement('button'); b.textContent = '▣ ' + v.titulo; b.title = 'Volver a abrir';
      b.onclick = () => mostrar(v.id); dock.appendChild(b); }); }
  function atras(id) { const v = V.get(id); if (!v) return; v.atras = true; v.el.classList.add('atras'); actualizarFondo(); actualizarDock(); }
  function aSegundoPlano() { V.forEach(v => { if (!v.atras && !v.fija) { v.atras = true; v.el.classList.add('atras'); } }); actualizarFondo(); actualizarDock(); }
  function mostrar(id) { const v = V.get(id); if (!v) return; v.atras = false; v.el.classList.remove('atras'); poner(v, v.geom); alFrente(v); actualizarFondo(); actualizarDock(); }
  function cerrar(id) { const v = V.get(id); if (!v) return; v.el.remove(); V.delete(id); actualizarFondo(); actualizarDock(); }
  function fijar(v, si) { v.fija = si; v.el.classList.toggle('fija', si); const b = v.el.querySelector('.vt-fijar');
    b.classList.toggle('on', si); b.textContent = si ? '📌 Fijada' : '📌 Fijar';
    b.title = si ? 'Fijada: se queda visible mientras usas el programa. Clic para soltarla' : 'Fijar: seguir viéndola mientras usas el programa';
    actualizarFondo(); guardar(v); }
  function maximizar(v) { if (v.previa) { const p = v.previa; v.previa = null; poner(v, p); } else { v.previa = v.geom; const { W, H } = vista(); poner(v, { x: MARGEN, y: MARGEN, w: W - 2 * MARGEN, h: H - 2 * MARGEN }); } guardar(v); }

  // ajuste a bordes/esquinas al soltar la barra
  function zonaPegado(px, py) { const { W, H } = vista(), iz = px <= PEGA, de = px >= W - PEGA, ar = py <= PEGA, ab = py >= H - PEGA, w2 = Math.round(W / 2), h2 = Math.round(H / 2);
    if ((iz || de) && (ar || ab)) return { x: iz ? 0 : w2, y: ar ? 0 : h2, w: W - w2, h: H - h2 };
    if (iz) return { x: 0, y: 0, w: w2, h: H }; if (de) return { x: w2, y: 0, w: W - w2, h: H };
    if (ar) return { x: MARGEN, y: MARGEN, w: W - 2 * MARGEN, h: H - 2 * MARGEN }; return null; }

  function arrastre(v, e, modo) {
    e.preventDefault(); alFrente(v); const x0 = e.clientX, y0 = e.clientY, g0 = Object.assign({}, v.geom); let pegar = null;
    const el = e.currentTarget; el.setPointerCapture(e.pointerId); document.body.style.userSelect = 'none';
    if (modo === 'mover' && v.previa) {     // arrastrar una maximizada/pegada: vuelve a su tamaño bajo el puntero
      const p = v.previa; v.previa = null; g0.x = Math.round(x0 - p.w * (x0 - g0.x) / g0.w); g0.w = p.w; g0.h = p.h; poner(v, g0); }
    const mover = ev => { const dx = ev.clientX - x0, dy = ev.clientY - y0, g = Object.assign({}, g0);
      if (modo === 'mover') { g.x += dx; g.y += dy; pegar = zonaPegado(ev.clientX, ev.clientY);
        if (pegar) { Object.assign(guia.style, { left: pegar.x + 'px', top: pegar.y + 'px', width: pegar.w + 'px', height: pegar.h + 'px' }); guia.hidden = false; guia.style.zIndex = z + 1; } else guia.hidden = true; }
      else { if (modo.includes('e')) g.w = g0.w + dx; if (modo.includes('s')) g.h = g0.h + dy;
        if (modo.includes('o')) { g.w = Math.max(320, g0.w - dx); g.x = g0.x + g0.w - g.w; }
        if (modo.includes('n')) { g.h = Math.max(200, g0.h - dy); g.y = g0.y + g0.h - g.h; } }
      poner(v, g); };
    const fin = () => { el.removeEventListener('pointermove', mover); el.removeEventListener('pointerup', fin); el.removeEventListener('pointercancel', fin);
      document.body.style.userSelect = ''; guia.hidden = true;
      if (modo === 'mover' && pegar) { v.previa = g0; poner(v, pegar); } else if (modo !== 'mover') v.previa = null;
      guardar(v); };
    el.addEventListener('pointermove', mover); el.addEventListener('pointerup', fin); el.addEventListener('pointercancel', fin);
  }

  // abrir(id, {titulo, html | nodo, alAbrir(cuerpo)})
  function abrir(id, op) {
    base();
    if (V.has(id)) { const v = V.get(id); if (op && op.html != null) { v.cuerpo.innerHTML = op.html; if (op.alAbrir) op.alAbrir(v.cuerpo); } mostrar(id); return v; }
    const el = document.createElement('div'); el.className = 'vt'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', op.titulo);
    el.innerHTML = `<div class="vt-barra" title="Arrastra para mover · suéltala en un borde para ajustarla · doble clic: maximizar">
        <h3>${esc(op.titulo)}</h3>
        <button class="vt-fijar"></button>
        <button class="vt-min" title="Segundo plano: ocultarla y seguir con el programa (queda un botón abajo a la derecha)">— Atrás</button>
        <button class="vt-max" title="Maximizar / restaurar">▢</button>
        <button class="vt-x" title="Cerrar">✕</button></div>
      <div class="vt-cuerpo"></div>` + ['n', 's', 'e', 'o', 'ne', 'no', 'se', 'so'].map(d => `<div class="vt-asa ${d}" data-d="${d}"></div>`).join('');
    document.body.appendChild(el);
    const guardado = LS.get(id) || {};
    const v = { id, el, titulo: op.titulo, fija: false, atras: false, geom: guardado.geom || inicial(), previa: null, cuerpo: el.querySelector('.vt-cuerpo') };
    V.set(id, v);
    if (op.nodo) v.cuerpo.appendChild(op.nodo); else v.cuerpo.innerHTML = op.html || '';
    const barra = el.querySelector('.vt-barra');
    barra.addEventListener('pointerdown', e => { if (e.button !== 0 || e.target.closest('button')) return; arrastre(v, e, 'mover'); });
    barra.addEventListener('dblclick', e => { if (!e.target.closest('button')) maximizar(v); });
    el.querySelectorAll('.vt-asa').forEach(a => a.addEventListener('pointerdown', e => { if (e.button === 0) arrastre(v, e, a.dataset.d); }));
    el.addEventListener('pointerdown', () => alFrente(v), true);
    el.querySelector('.vt-fijar').onclick = () => fijar(v, !v.fija);
    el.querySelector('.vt-min').onclick = () => atras(id);
    el.querySelector('.vt-max').onclick = () => maximizar(v);
    el.querySelector('.vt-x').onclick = () => cerrar(id);
    poner(v, v.geom); alFrente(v); fijar(v, !!guardado.fija);
    if (op.alAbrir) op.alAbrir(v.cuerpo);
    actualizarFondo();
    return v;
  }
  window.Ventanas = { abrir, cerrar, atras, mostrar, abiertas: () => [...V.keys()] };
})();

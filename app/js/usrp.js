// Pestaña «USRP» del Analizador D2C Starlink: comprobar el X300/X310 y actualizar su FPGA a UHD 4.10, paso a paso.
// El servidor (app/usrp.py) hace el trabajo; aquí solo se muestra y se piden las acciones.
window.Usrp = (function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const PASOS = ['Comprobar el USRP', 'Actualizar la FPGA', 'Apagar y esperar 10 s', 'Encender y verificar'];
  let d = { fase: 'nada' }, activa = false, reloj = null, error = '', firma = '', verMas = false;

  const pasoDe = f => ({ buscando: 0, flasheando: 1, apagar: 2, espera: 2, encender: 3, arrancando: 3, verificando: 3, fin: 4 }[f]
    ?? (f === 'comprobado' ? (d.compat === 'ok' ? 4 : 1) : (f === 'error' && ['reintentar', 'no_aplicada'].includes(d.ayuda) ? 1 : 0)));

  const css = `
  .us-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr);gap:14px;align-items:start}
  @media (max-width:1000px){.us-grid{grid-template-columns:1fr}}
  .us-pasos{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-bottom:16px}
  .us-p{border-top:4px solid var(--line);padding:8px 2px 0;color:var(--muted);font-size:13.5px;line-height:1.3}
  .us-p b{display:block;font-size:12px;font-weight:600}
  .us-p.hecho{border-color:var(--ok)} .us-p.ahora{border-color:var(--accent);color:var(--titulo);font-weight:600}
  .us-t{font-size:22px;font-weight:600;color:var(--titulo);line-height:1.25;margin:2px 0 8px}
  .us-t.ok{color:var(--ok)} .us-t.mal{color:var(--err)}
  .us-x{font-size:15px;max-width:68ch;margin:0 0 12px}
  .us-x li{margin:4px 0}
  .us-cuenta{font-size:76px;font-weight:600;color:var(--accent);line-height:1;font-variant-numeric:tabular-nums;margin:6px 0 10px}
  .us-barra{height:12px;background:var(--grid);border-radius:99px;overflow:hidden;margin:10px 0 6px}
  .us-barra div{height:100%;background:var(--accent2);transition:width .4s}
  .us-conf{display:flex;gap:10px;align-items:flex-start;margin:12px 0;font-size:14.5px;color:var(--text);cursor:pointer}
  .us-conf input{margin-top:4px;flex:none}
  .us-b{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}
  .us-det{font:12.5px/1.5 var(--mono);white-space:pre-wrap;word-break:break-word;background:#0a2536;color:#d8eef6;border-radius:10px;padding:10px 12px;margin-top:8px;max-height:220px;overflow:auto}`;

  const btn = (a, t, c = '') => `<button class="${c}" data-us="${a}">${t}</button>`;
  const confirmar = (txt, accion, rotulo) => `<label class="us-conf"><input type="checkbox" id="us-ok"><span>${txt}</span></label>
    <div class="us-b"><button class="prim" data-us="${accion}" id="us-flash" disabled>${rotulo}</button>${btn('comprobar', 'Comprobar otra vez')}</div>`;
  const CONF = 'El X300 y la PC están enchufados a la corriente, el cable de red está firme y no voy a desconectar nada hasta que termine.';

  const AYUDA = {
    red: `<ul class="us-x"><li>¿Está encendido? Tras encenderlo tarda unos segundos en responder.</li>
      <li>¿El cable va al puerto <b>SFP+ 0</b> (1 GbE) del X300 y a la PC?</li>
      <li>¿La tarjeta de red de la PC tiene la IP <b>192.168.10.1</b>? Si no, ejecuta una vez en la terminal:<br>
      <code>CARPETA/herramientas/configurar_red_usrp.sh</code> (pide tu contraseña).</li></ul>`,
    ocupado: '<p class="us-x">Cierra los otros programas que usan el X300 (buscador, grabador, estación…) y vuelve a comprobar.</p>',
    otro: '<p class="us-x">No se recomienda actualizar la FPGA por este motivo. El detalle de UHD está abajo.</p>',
    no_aplicada: '<p class="us-x">Suele pasar si el equipo no llegó a apagarse del todo. Apágalo con su interruptor, espera 10 segundos, enciéndelo y vuelve a comprobar.</p>' };

  function cuerpo() {
    const e = d.equipo || {}, m = esc(e.product || 'X300');
    switch (d.fase) {
      case 'buscando': return `<div class="us-t">Comprobando…</div><p class="us-x">${esc(d.txt || '')}</p>`;
      case 'comprobado':
        if (d.antiguo) break;
        if (d.compat === 'ok') return `<div class="us-t ok">✓ El ${m} está listo para usarse</div>
          <p class="us-x">Su FPGA es compatible con UHD ${esc(d.version_uhd)}. No hace falta actualizar nada.</p>
          <div class="us-b">${btn('ir', 'Ir a Seguimiento', 'prim')}${btn('comprobar', 'Comprobar otra vez')}</div>
          <details style="margin-top:14px" ${verMas ? 'open' : ''} id="us-mas"><summary>Volver a grabar la FPGA de todos modos</summary>
            <p class="nota">Solo si el equipo falla o te lo pide el soporte.</p>${confirmar(CONF, 'flashear', 'Grabar de nuevo')}</details>`;
        return `<div class="us-t">La FPGA del ${m} es de otra versión de UHD</div>
          <p class="us-x">Esta app usa UHD ${esc(d.version_uhd)} y así no puede abrir el equipo. Hay que grabarle la FPGA de esa versión.
          Tarda unos minutos. No se borra ninguna captura ni configuración de la PC.</p>
          <p class="aviso" style="font-size:14px">Después, los programas que usen otra versión de UHD pueden dejar de abrir este ${m}.</p>
          ${confirmar(CONF, 'flashear', 'Actualizar la FPGA')}`;
      case 'flasheando': return `<div class="us-t">Grabando la FPGA… ${d.pct || 0} %</div>
          <div class="us-barra"><div style="width:${d.pct || 0}%"></div></div>
          <p class="us-x"><b>No apagues el ${m} ni desconectes el cable.</b> Si cierras esta ventana, la grabación continúa.</p>
          <p class="nota">Imagen: ${esc(d.imagen || '')}</p>`;
      case 'apagar': return `<div class="us-t">Ahora apaga el ${m}</div>
          ${d.aviso ? `<p class="aviso" style="font-size:15px">${esc(d.aviso)}</p>` : ''}
          <p class="us-x">La imagen ya está grabada, pero el equipo la carga al encenderse. Apágalo con su interruptor; la app lo detecta sola y empieza a contar 10 segundos.</p>
          <div class="us-b">${btn('ya_encendido', 'Ya lo apagué y lo encendí')}${btn('cancelar', 'Dejarlo para después')}</div>`;
      case 'espera': return `<div class="us-t">Apagado. No lo enciendas todavía</div><div class="us-cuenta" id="us-cuenta">${d.faltan_s ?? 10}</div>
          <p class="us-x">segundos para poder encenderlo.</p>`;
      case 'encender': return `<div class="us-t">Ya puedes encender el ${m}</div>
          <p class="us-x">Enciéndelo con su interruptor. Cuando vuelva a responder por la red, la app lo comprueba sola.</p>
          <div class="us-b">${btn('ya_encendido', 'Ya está encendido: comprobar')}${btn('cancelar', 'Dejarlo para después')}</div>`;
      case 'arrancando': return `<div class="us-t">El ${m} está arrancando…</div><p class="us-x">Unos segundos más.</p>`;
      case 'verificando': return `<div class="us-t">Verificando la nueva FPGA…</div><p class="us-x">${esc(d.txt || '')}</p>`;
      case 'fin': if (d.antiguo) break; return `<div class="us-t ok">✓ FPGA actualizada: el ${m} está listo</div>
          <p class="us-x">UHD ${esc(d.version_uhd)} ya puede abrir el equipo.</p>
          <div class="us-b">${btn('ir', 'Ir a Seguimiento', 'prim')}${btn('comprobar', 'Comprobar otra vez')}</div>`;
      case 'error':
        if (d.ayuda === 'reintentar') return `<div class="us-t mal">La grabación no terminó bien</div>
          <p class="us-x"><b>No apagues el ${m}.</b> Mientras siga encendido funciona con la FPGA que ya tenía cargada. Revisa el cable y repite la grabación ahora.</p>
          ${confirmar(CONF, 'flashear', 'Repetir la grabación')}${d.detalle ? `<div class="us-det">${esc(d.detalle)}</div>` : ''}`;
        if (d.antiguo) break;
        return `<div class="us-t mal">${esc(d.error || 'No se pudo comprobar el equipo')}</div>${(AYUDA[d.ayuda] || '').replace('CARPETA', esc(d.carpeta || ''))}
          <div class="us-b">${btn('comprobar', 'Comprobar otra vez', 'prim')}</div>${d.detalle ? `<div class="us-det">${esc(d.detalle)}</div>` : ''}`;
    }
    return `<div class="us-t">Comprueba el USRP antes de usarlo en vivo</div>
      <p class="us-x">La app mira si el X300 responde y si su FPGA corresponde a UHD ${esc(d.version_uhd || '4.10')}. Comprobar no cambia nada en el equipo.</p>
      <div class="us-b">${btn('comprobar', 'Comprobar el USRP', 'prim')}</div>`;
  }

  function pintar() {
    // no se redibuja si nada cambió: si no, se perdería la casilla marcada en cada segundo
    const f = JSON.stringify([d.fase, d.pct, d.compat, d.error, d.aviso, d.ayuda, d.antiguo, d.equipo, d.txt, error]);
    const c = $('#us-cuenta'); if (c) c.textContent = d.faltan_s ?? '';
    if (f === firma || !$('#us-cuerpo')) return; firma = f;
    const p = d.antiguo && !d.trabajando && d.ayuda !== 'reintentar' ? 0 : pasoDe(d.fase), saltado = d.fase === 'comprobado' && d.compat === 'ok' && !d.antiguo;
    $('#us-pasos').innerHTML = PASOS.map((t, i) => `<div class="us-p ${saltado ? (i ? '' : 'hecho') : (i < p ? 'hecho' : (i === p ? 'ahora' : ''))}"><b>Paso ${i + 1}</b>${t}</div>`).join('');
    $('#us-cuerpo').innerHTML = cuerpo() + (error ? `<div class="error" style="font-size:14px">${esc(error)}</div>` : '');
    const e = d.equipo || {}, kv = [['Modelo', e.product], ['Nombre', e.name], ['Número de serie', e.serial], ['Dirección IP', e.addr || d.addr],
      ['Tipo de FPGA', e.fpga && e.fpga + (e.fpga === 'HG' ? ' (1 GbE + 10 GbE)' : (e.fpga === 'XG' ? ' (2 × 10 GbE)' : ''))], ['Versión de la FPGA', e.fpga_version], ['Firmware', e.fw_version]];
    $('#us-kv').innerHTML = kv.map(([a, b]) => `<span>${a}</span><b>${esc(b || '—')}</b>`).join('');
    $('#us-estado').innerHTML = d.antiguo ? '<span class="etq">última comprobación</span>' : (d.compat === 'ok' ? '<span class="etq ok">compatible</span>' : (d.compat === 'distinta' ? '<span class="etq w">otra versión</span>' : ''));
    $('#us-addr').disabled = !!d.trabajando;
  }

  async function api(body) {
    const r = await fetch('/api/usrp', body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    const j = await r.json().catch(() => ({ error: 'respuesta inválida' })); if (!r.ok) throw new Error(j.error || r.statusText); return j;
  }
  async function sondear() { clearTimeout(reloj); try { d = await api(); } catch (e) { } pintar(); if (activa) reloj = setTimeout(sondear, d.trabajando ? 700 : 2500); }
  async function pedir(body) { error = ''; try { d = await api(body); } catch (e) { error = e.message; } firma = ''; pintar(); sondear(); }

  const ipActual = () => (($('#usrp_args') || {}).value || '').match(/addr=([\d.]+)/)?.[1] || '192.168.10.2';
  const comprobar = () => pedir({ accion: 'comprobar', addr: $('#us-addr').value || ipActual() });

  function montar() {
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    $('#t-usrp').innerHTML = `<div class="us-grid">
      <div class="card"><h2>Preparar el USRP</h2><div class="us-pasos" id="us-pasos"></div><div id="us-cuerpo"></div></div>
      <div style="display:flex;flex-direction:column;gap:14px;min-width:0">
        <div class="card"><h2>Equipo <span class="der" id="us-estado"></span></h2><div class="kv" id="us-kv"></div>
          <label>Dirección IP del X300</label><input id="us-addr" type="text" inputmode="decimal" placeholder="192.168.10.2"></div>
        <div class="card"><h2>Por qué hace falta</h2>
          <p class="nota" style="margin-top:0">El X300 guarda dentro un diseño de FPGA. Cada versión de UHD exige el suyo: si no coinciden, el equipo se ve en la red pero no se puede abrir.</p>
          <p class="nota">Esta app trae UHD 4.10.0.0 y las imágenes oficiales de Ettus para X300 y X310. UHD elige la imagen según el modelo que detecta.</p>
          <p class="nota">El analizador solo recibe. Actualizar la FPGA no hace transmitir al equipo.</p></div>
      </div></div>`;
    $('#t-usrp').addEventListener('click', ev => {
      const b = ev.target.closest('[data-us]'); if (!b || b.disabled) return; const a = b.dataset.us;
      if (a === 'comprobar') comprobar();
      else if (a === 'ir') document.querySelector('nav button[data-tab="seg"]').click();
      else if (a === 'flashear') { b.disabled = true; pedir({ accion: 'flashear', confirmado: $('#us-ok').checked, forzar: d.compat === 'ok' }); }
      else pedir({ accion: a });
    });
    $('#t-usrp').addEventListener('change', ev => { if (ev.target.id === 'us-ok') $('#us-flash').disabled = !ev.target.checked; });
    $('#t-usrp').addEventListener('toggle', ev => { if (ev.target.id === 'us-mas') verMas = ev.target.open; }, true);
  }
  function activar(si) { activa = si; clearTimeout(reloj); if (si) { if (!$('#us-addr').value) $('#us-addr').value = ipActual(); firma = ''; sondear(); } }
  return { montar, activar, comprobar };
})();

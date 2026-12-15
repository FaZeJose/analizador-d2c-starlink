// Acceso privado a las grabaciones y a las cuentas. La sesión vive solo en la memoria de esta ventana: al cerrarla o
// recargarla hay que entrar otra vez. Los permisos los comprueba el servidor (app/acceso.py), no esta página.
window.Priv = (function () {
  const q = s => document.querySelector(s);
  let ficha = null, datos = null, clics = 0, tClic = null;
  const cabecera = () => ficha ? { 'X-Acceso': ficha } : {};
  const msg = (e, o) => { err('#priv-err', e || ''); const b = q('#priv-ok'); b.hidden = !o; b.textContent = o || ''; };
  const pedir = b => api('/api/acceso', b);

  function pintar() {
    q('#priv-login').hidden = !!ficha; q('#priv-panel').hidden = !ficha; if (!ficha) return;
    q('#priv-quien').textContent = datos.correo; q('#priv-admins').hidden = !datos.principal;
    q('#priv-cuentas').innerHTML = (datos.cuentas || []).map(c => `<div class="priv-c"><span>${esc(c.correo)}</span><span class="etq">${c.principal ? 'principal' : 'desde ' + esc(c.creada)}</span>${c.principal ? '' : `<button class="tbl-b" data-priv="quitar" data-id="${esc(c.id)}">Quitar</button>`}</div>`).join('');
  }
  async function abrir() {
    q('#priv').hidden = false; msg();
    if (ficha) { try { datos = await pedir({ accion: 'estado' }); } catch (e) { ficha = null; msg('La sesión caducó: entra otra vez.'); } }
    if (ficha) { fuente = 'archivo'; actCanal(); }
    pintar(); if (!ficha) q('#priv-correo').focus();
  }
  function cerrar() { q('#priv').hidden = true; fuente = 'usrp'; actCanal();
    for (const i of ['clave', 'principal', 'nclave', 'mclave']) q('#priv-' + i).value = ''; }

  async function entrar(ev) {
    ev.preventDefault(); msg(); const b = q('#priv-entrar'); b.disabled = true;
    try {
      datos = await pedir({ accion: 'entrar', correo: q('#priv-correo').value, clave: q('#priv-clave').value });
      ficha = datos.ficha; delete datos.ficha; q('#priv-clave').value = ''; fuente = 'archivo';
      const c = (await api('/api/estado?desde=' + (estado.n || 0))).config;
      cfg = Object.assign({}, cfg, { archivo: c.archivo }); q('#t0').value = c.t0; q('#vel').value = String(c.vel); q('#carpeta').textContent = c.carpeta;
      pintar(); await cargarGrabaciones(); sondearCopia();
    } catch (e) { msg(e.message); }
    b.disabled = false;
  }
  const ACC = {
    cerrar,
    async salir() { try { await pedir({ accion: 'salir' }); } catch (e) { /* ya caducó */ } ficha = datos = null; grabs = []; q('#archivo').innerHTML = ''; cerrar(); pintar(); },
    async agregar() { datos = await pedir({ accion: 'agregar', correo: q('#priv-ncorreo').value, clave: q('#priv-nclave').value, clave_principal: q('#priv-principal').value });
      q('#priv-ncorreo').value = q('#priv-nclave').value = ''; pintar(); msg('', 'Cuenta guardada. Envía el archivo de permisos a su PC.'); },
    async quitar(b) { datos = await pedir({ accion: 'quitar', id: b.dataset.id, clave_principal: q('#priv-principal').value }); pintar();
      msg('', 'Cuenta quitada en esta PC. En las demás deja de funcionar al cargar el nuevo archivo de permisos.'); },
    async clave() { datos = await pedir({ accion: 'clave', clave: q('#priv-mclave').value, clave_principal: q('#priv-principal').value });
      q('#priv-mclave').value = q('#priv-principal').value = ''; pintar(); msg('', 'Contraseña principal cambiada.'); },
    async exportar() { const l = await pedir({ accion: 'exportar' }), a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([JSON.stringify(l, null, 1)], { type: 'application/json' })); a.download = 'permisos_analizador_d2c.json';
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 60000); },
  };
  function montar() {
    q('header img').addEventListener('click', () => { clearTimeout(tClic); tClic = setTimeout(() => { clics = 0; }, 2500); if (++clics >= 5) { clics = 0; abrir(); } });
    document.addEventListener('keydown', e => { if (e.ctrlKey && e.shiftKey && e.code === 'KeyA') { e.preventDefault(); abrir(); } else if (e.key === 'Escape' && !q('#priv').hidden) cerrar(); });
    q('#priv-form').addEventListener('submit', entrar);
    q('#priv').addEventListener('click', async e => { const b = e.target.closest('[data-priv]'); if (!b) return; msg(); b.disabled = true;
      try { await ACC[b.dataset.priv](b); } catch (x) { msg(x.message); } b.disabled = false; });
    q('#priv-iniciar').addEventListener('click', async () => { if (await iniciarCon('archivo', '#priv-err')) { cerrar(); irTab('seg'); } });
    q('#priv-importar').addEventListener('change', async e => { const f = e.target.files[0]; if (!f) return; msg();
      try { const r = await pedir({ accion: 'importar', lista: JSON.parse(await f.text()) }); msg('', `Permisos actualizados (${r.cuentas} cuentas). Ya puedes entrar.`); }
      catch (x) { msg(x instanceof SyntaxError ? 'Ese archivo no es de permisos.' : x.message); } e.target.value = ''; });
  }
  return { montar, cabecera, dentro: () => !!ficha };
})();

// Contenido de las ventanas de información del Analizador D2C Starlink (menú ⋮ y botones «i» / enlaces data-info="...").
// Diagramas propios en SVG (funcionan sin internet y sin problemas de licencia).
(function () {
  const fmt = (v, d = 1) => v == null || !isFinite(v) ? '—' : Number(v).toFixed(d).replace('.', ',').replace('-', '−');
  // colores de los diagramas
  const K = { navy: '#0a3a56', azul: '#0b84b0', cian: '#14a5cf', nar: '#e8590c', ver: '#16916f', gris: '#8aa1b1', fondo: '#f3f8fb', linea: '#c9dbe6', texto: '#0c2b40', suave: '#5d7889' };
  const T = (x, y, t, o = {}) => `<text x="${x}" y="${y}" font-size="${o.s || 15}" fill="${o.c || K.texto}" text-anchor="${o.a || 'start'}" font-weight="${o.w || 400}" font-family="Outfit,Ubuntu,sans-serif">${t}</text>`;
  const flecha = (x1, y1, x2, y2, c = K.azul, w = 2.2, raya = '') => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c}" stroke-width="${w}" ${raya ? `stroke-dasharray="${raya}"` : ''} marker-end="url(#pf${c.slice(1)})"/>`;
  // una punta de flecha por color (context-stroke no está en todos los motores)
  const defs = `<defs>${[K.azul, K.nar, K.ver, K.navy].map(c => `<marker id="pf${c.slice(1)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`).join('')}</defs>`;
  const sat = (x, y, s = 1) => `<g transform="translate(${x},${y}) scale(${s})"><rect x="-14" y="-9" width="28" height="18" rx="3" fill="${K.navy}"/><rect x="-58" y="-6" width="38" height="12" fill="${K.cian}" stroke="${K.navy}"/><rect x="20" y="-6" width="38" height="12" fill="${K.cian}" stroke="${K.navy}"/><line x1="0" y1="9" x2="0" y2="18" stroke="${K.navy}" stroke-width="2"/></g>`;
  const torre = (x, y) => `<g transform="translate(${x},${y})" stroke="${K.navy}" stroke-width="2.2" fill="none"><path d="M0,-70 L-22,0 M0,-70 L22,0 M-15,-22 L15,-22 M-9,-44 L9,-44 M-15,-22 L9,-44 M15,-22 L-9,-44"/><circle cx="0" cy="-74" r="4" fill="${K.nar}" stroke="none"/></g>`;
  const caja = (x, y, w, h, txt, o = {}) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="12" fill="${o.f || '#fff'}" stroke="${o.c || K.azul}" stroke-width="1.8"/>` + (Array.isArray(txt) ? txt : [txt]).map((t, i, a) => T(x + w / 2, y + h / 2 + 5 + (i - (a.length - 1) / 2) * 19, t, { a: 'middle', s: o.s || 15, w: i === 0 ? 600 : 400, c: i === 0 ? (o.tc || K.texto) : K.suave })).join('');
  // ids de las puntas de flecha ÚNICOS por figura: si el mismo id está en una ventana oculta (display:none), el
  // navegador no dibuja la punta en las demás
  let nFig = 0;
  const fig = (svg, cap, vb = '0 0 900 300') => { const u = 'f' + (++nFig) + '_' + Date.now().toString(36);
    return `<figure><svg viewBox="${vb}" role="img">${(defs + svg).replace(/(id="|url\(#)pf/g, `$1${u}pf`)}</svg>${cap ? `<figcaption>${cap}</figcaption>` : ''}</figure>`; };

  // --------------------------------------------------------------------------------------------------------------
  const P = {};
  P.ref = { titulo: 'Referencia terrestre', html: () => `<div class="doc">
    <h2>Para qué sirve la referencia terrestre</h2>
    <p class="lead">Para medir el Doppler de un haz satelital hay que separar lo que se corre la frecuencia por el movimiento del satélite de lo que se corre por el error del propio receptor. Una celda terrestre, que está quieta, mide justamente ese error.</p>
    ${fig(`${sat(150, 60)}${flecha(205, 60, 285, 60, K.nar)}${T(210, 45, 'se mueve: Doppler', { c: K.nar, s: 14 })}
      ${torre(740, 150)}${T(740, 175, 'celda terrestre (quieta)', { a: 'middle', s: 14 })}
      <path d="M150,85 Q260,170 410,222" stroke="${K.azul}" stroke-width="2" fill="none" stroke-dasharray="5 5"/><path d="M740,80 Q620,170 490,222" stroke="${K.nar}" stroke-width="2" fill="none" stroke-dasharray="5 5"/>
      ${caja(370, 222, 160, 58, ['X300', 'oscilador con error ε'], { c: K.navy })}
      ${T(30, 140, 'Haz satelital medido', { w: 600 })}${T(30, 162, '= Doppler residual + ε', { c: K.azul })}
      ${T(600, 230, 'Celda terrestre medida', { w: 600 })}${T(600, 252, '= ε  (no tiene Doppler)', { c: K.nar })}`,
      'El oscilador del X300 nunca está exacto (0,1 ppm a 1965 MHz ≈ 200 Hz, y cambia con la temperatura). Se mide ε en la celda terrestre cada segundo y se resta a cada haz: queda solo el Doppler residual.')}
    <div class="caja"><b>Doppler residual = (lo medido en el haz) − (lo medido en la celda terrestre)</b></div>
    <h3>Qué significa cada dato de la tarjeta</h3>
    <table><tr><th>Dato</th><th>Qué es</th></tr>
      <tr><td><b>Celda terrestre usada</b></td><td>EARFCN (y frecuencia) de la celda de referencia. En <i>automático</i> se elige sola la portadora terrestre más fuerte del espectro recibido (sin tocar la D2C); se confirma con su SSS y, si se pierde, se busca otra.</td></tr>
      <tr><td><b>PCI de esa celda</b></td><td>Su identidad física (PSS/SSS). Confirma que es una celda LTE real y que es siempre la misma.</td></tr>
      <tr><td><b>Error de frecuencia del receptor</b></td><td>ε en Hz y en ppm: cuánto está corrido el oscilador del X300. Es lo que se resta para la columna «Doppler res.».</td></tr>
      <tr><td><b>Deriva del reloj del receptor</b></td><td>Cuánto adelanta o atrasa (µs por segundo) el reloj de muestreo del X300. Se resta de la «deriva» de cada haz.</td></tr></table>
    <h3>¿Y si no hay referencia?</h3>
    <p>Todo funciona igual: el seguimiento, el MIB/SIB1 y las potencias. Solo el Doppler queda con ε sumado. La identificación del satélite lo tolera, porque estima ese sesgo, y no afecta a los dBm. En una celda terrestre la referencia no aplica: su propio CFO ya es ε.</p></div>` };

  // --------------------------------------------------------------------------------------------------------------
  function curvaS(x0, x1, y0, amp, n = 80) { let d = ''; for (let i = 0; i <= n; i++) { const u = i / n * 2 - 1, x = x0 + (x1 - x0) * i / n, y = y0 - amp * (-u / Math.sqrt(u * u + 0.08)); d += (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1); } return d; }
  P.doppler = { titulo: 'Doppler: qué es y cómo se obtiene', html: () => `<div class="doc">
    <h2>El efecto Doppler en un satélite a 360 km</h2>
    <p class="lead">Cuando el satélite se acerca, su señal llega con una frecuencia un poco más alta; cuando se aleja, un poco más baja. Lo que importa es la <b>velocidad radial</b> (lo rápido que cambia la distancia satélite–teléfono), no la velocidad total.</p>
    <div class="caja"><b>f<sub>Doppler</sub> = − f<sub>portadora</sub> × (velocidad radial) / c</b> · A 1965 MHz, 1 km/s de velocidad radial ≈ 6,55 kHz. Un satélite DTC (unos 7,6 km/s) llega a unos ±40 kHz.</div>
    <div class="dos">
    ${fig(`<line x1="60" y1="170" x2="420" y2="170" stroke="${K.linea}"/><line x1="60" y1="30" x2="60" y2="300" stroke="${K.linea}"/>
      ${T(52, 50, '+40 kHz', { a: 'end', s: 13, c: K.suave })}${T(52, 175, '0', { a: 'end', s: 13, c: K.suave })}${T(52, 296, '−40 kHz', { a: 'end', s: 13, c: K.suave })}
      <path d="${curvaS(60, 420, 170, 115)}" stroke="${K.nar}" stroke-width="3" fill="none"/>
      ${T(70, 325, 'sube (AOS)', { s: 13, c: K.suave })}${T(240, 325, 'culmina', { a: 'middle', s: 13, c: K.suave })}${T(420, 325, 'se pone (LOS)', { a: 'end', s: 13, c: K.suave })}
      ${T(240, 22, 'Sin compensar (calculado con la órbita)', { a: 'middle', w: 600 })}`,
      'Lo que tendría la señal si el satélite no hiciera nada. Es la columna «Doppler» de «Constelación DTC», calculada con SGP4 para tu posición.', '0 0 440 340')}
    ${fig(`<line x1="60" y1="170" x2="420" y2="170" stroke="${K.linea}"/><line x1="60" y1="30" x2="60" y2="300" stroke="${K.linea}"/>
      ${T(52, 50, '+2 kHz', { a: 'end', s: 13, c: K.suave })}${T(52, 175, '0', { a: 'end', s: 13, c: K.suave })}${T(52, 296, '−2 kHz', { a: 'end', s: 13, c: K.suave })}
      <path d="M60,120 C110,135 140,150 170,160" stroke="${K.azul}" stroke-width="3" fill="none"/><path d="M175,95 C220,120 260,150 300,175" stroke="${K.ver}" stroke-width="3" fill="none"/><path d="M305,140 C340,165 380,200 420,230" stroke="#7048e8" stroke-width="3" fill="none"/>
      ${T(115, 110, 'haz A', { s: 13, c: K.azul })}${T(215, 90, 'haz B', { s: 13, c: K.ver })}${T(340, 135, 'haz C', { s: 13, c: '#7048e8' })}
      ${T(240, 22, 'Residual (lo que mide el X300)', { a: 'middle', w: 600 })}${T(240, 325, 'saltos = cambio de haz (PCI)', { a: 'middle', s: 13, c: K.suave })}`,
      'El satélite precompensa el Doppler hacia el <b>centro de cada haz</b>: a ti solo te llega la diferencia entre tu posición y ese centro. Es la columna «Doppler res.» del Seguimiento.', '0 0 440 340')}
    </div>
    <h3>Cómo lo obtiene la app</h3>
    <table><tr><th></th><th>Doppler residual (medido)</th><th>Doppler sin compensar (calculado)</th></tr>
      <tr><td><b>Dónde</b></td><td>Seguimiento: «Doppler res.», gráfico «Doppler residual»</td><td>Constelación DTC: columna «Doppler» y tarjeta del satélite</td></tr>
      <tr><td><b>De dónde sale</b></td><td>Cada segundo se correlan la <b>PSS/SSS</b> de cada haz. La fase entre repeticiones da su desplazamiento de frecuencia (CFO). Se le resta el error del receptor medido en la <a href="#" data-info="ref">celda terrestre</a>.</td><td>Elementos orbitales oficiales → <b>SGP4</b> → posición y velocidad del satélite → velocidad radial respecto a ti → −f·v<sub>r</sub>/c.</td></tr>
      <tr><td><b>Tamaño típico</b></td><td>cientos de Hz a pocos kHz, con saltos al cambiar de haz</td><td>hasta ±40 kHz, cruza 0 al culminar</td></tr></table>
    <h3>Para qué sirve</h3>
    <p>La forma de la curva residual depende de <b>qué satélite</b> es (su órbita) y de dónde está el centro de cada haz. Por eso la identificación comprueba con ella el satélite: se ajusta <i>f = −(f/c)·(v<sub>r</sub> tuya − v<sub>r</sub> centro del haz) + sesgo</i> para cada candidato y se mira cuál la explica mejor (χ²ᵣ más bajo).</p>
    <div class="caja w"><b>¿Y la columna «Ritmo» (Hz/s)?</b> Era la pendiente de esa curva: cuánto cambia el Doppler cada segundo. Se quitó de las tablas porque no es un objetivo del trabajo y duplicaba la información del gráfico. Por dentro se sigue usando para una cosa: una señal cuyo Doppler <i>no</i> cambia nada (ritmo ≈ 0) y no da MIB se marca como <b>¿falsa? (posible falsa detección)</b>, porque un satélite siempre tiene ritmo.</div></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.koffset = { titulo: 'Retardo, avance temporal (TA) y K_offset', html: () => `<div class="doc">
    <h2>Retardo de la señal satelital</h2>
    <p class="lead">La señal tarda <b>distancia / c</b> en llegar. Con el satélite a 360 km encima son 1,2 ms; a 25° de elevación (unos 770 km de distancia) son 2,6 ms por trayecto, <b>5,1 ms de ida y vuelta</b>.</p>
    ${fig(`<line x1="80" y1="80" x2="860" y2="80" stroke="${K.navy}" stroke-width="2"/><line x1="80" y1="220" x2="860" y2="220" stroke="${K.navy}" stroke-width="2"/>
      ${T(70, 85, 'satélite (eNB/gNB)', { a: 'end', s: 14, w: 600 })}${T(70, 225, 'teléfono', { a: 'end', s: 14, w: 600 })}
      ${[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(i => `<line x1="${100 + i * 64}" y1="74" x2="${100 + i * 64}" y2="86" stroke="${K.gris}"/><line x1="${100 + i * 64}" y1="214" x2="${100 + i * 64}" y2="226" stroke="${K.gris}"/>`).join('')}
      <rect x="100" y="60" width="64" height="20" fill="${K.azul}" opacity=".85"/>${T(132, 55, 'permiso (n)', { a: 'middle', s: 13 })}
      ${flecha(132, 82, 260, 216, K.azul)}${T(205, 140, 'retardo', { s: 13, c: K.azul })}
      <rect x="548" y="220" width="64" height="20" fill="${K.nar}" opacity=".85"/>${T(580, 258, 'el teléfono transmite', { a: 'middle', s: 13 })}
      ${flecha(580, 218, 708, 84, K.nar)}<rect x="676" y="60" width="64" height="20" fill="${K.ver}" opacity=".85"/>${T(708, 55, 'llega (n + K2 + K_offset)', { a: 'middle', s: 13 })}
      <path d="M164,100 L676,100" stroke="${K.ver}" stroke-width="1.5" stroke-dasharray="4 4"/>${T(420, 118, 'K_offset: ranuras extra para que dé tiempo a la ida y vuelta', { a: 'middle', s: 13, c: K.ver })}`,
      'En NR-NTN (5G por satélite, 3GPP Rel-17), la red suma K_offset ranuras a los tiempos de programación de la subida, para que la respuesta del teléfono llegue a tiempo pese al retardo grande.', '-90 0 960 290')}
    <h3>¿Qué es K_offset?</h3>
    <p>Es un parámetro de <b>5G NR-NTN</b>: <code>cellSpecificKoffset-r17</code>, en el <b>SIB19</b> junto con las efemérides del satélite. Se expresa en ranuras (a 15 kHz, 1 ranura = 1 ms) y se elige de modo que cubra el retardo de ida y vuelta máximo de la celda: aproximadamente <b>K_offset ≈ ⌈RTT máximo / duración de ranura⌉</b>. La app de <b>Redes NTN</b> (red_ntn) sí lo usa, porque emite SIB19.</p>
    <h3>¿Por qué ya no aparece aquí?</h3>
    <div class="caja w">Starlink D2C es <b>LTE normal</b>: no hay SIB19, no hay K_offset y el teléfono no sabe que habla con un satélite. La tarjeta del satélite mostraba un «K_offset equivalente» (⌈RTT⌉ en ms) solo como referencia. Se quitó porque no es algo que la señal D2C tenga ni que se pueda medir.</div>
    <h3>¿Y cómo funciona LTE con 5 ms de ida y vuelta?</h3>
    <p>En LTE el avance temporal (TA) llega como mucho a 0,67 ms, unos 100 km de radio de celda. SpaceX no publica cómo lo resuelve; lo razonable (inferencia, no confirmado) es lo mismo que con el Doppler: el eNB del satélite <b>compensa el retardo común de cada haz</b> y al teléfono solo le toca la diferencia dentro del haz, que sí cabe en el TA normal. Por eso el «TA sin precompensar» también se quitó: no es lo que vería el teléfono.</p>
    <table><tr><th>Elevación</th><th>Distancia (360 km)</th><th>Retardo 1 vía</th><th>Ida y vuelta</th></tr>
      ${[90, 60, 40, 25, 10].map(e => { const R = 6371, h = 360, s = Math.sin(e * Math.PI / 180), d = Math.sqrt((R + h) ** 2 - (R * Math.cos(e * Math.PI / 180)) ** 2) - R * s; return `<tr><td>${e}°</td><td>${fmt(d, 0)} km</td><td>${fmt(d / 299.792458, 2)} ms</td><td>${fmt(2 * d / 299.792458, 2)} ms</td></tr>`; }).join('')}</table></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.pases = { titulo: 'Pases: cuánto dura un satélite DTC a la vista', html: () => {
    const arco = (c, w) => `<path d="M120,300 Q450,-176 780,300" stroke="${c}" stroke-width="${w}" fill="none"/>`;   // culmina en y = 62
    return `<div class="doc">
    <h2>Un pase: subida (AOS), culminación (TCA) y puesta (LOS)</h2>
    <p class="lead">Un satélite está «a la vista» desde que sube por encima de una elevación mínima hasta que vuelve a bajar de ella. Son los mismos términos que usa <b>Look4Sat</b>: AOS (subida), TCA o culminación (máxima elevación) y LOS (puesta).</p>
    ${fig(`<line x1="60" y1="300" x2="840" y2="300" stroke="${K.navy}" stroke-width="2"/>${T(450, 325, 'horizonte (0°)', { a: 'middle', s: 13, c: K.suave })}
      <line x1="60" y1="252" x2="840" y2="252" stroke="${K.gris}" stroke-dasharray="4 5"/>${T(845, 256, '10°', { s: 13, c: K.suave })}
      <line x1="60" y1="180" x2="840" y2="180" stroke="${K.ver}" stroke-dasharray="4 5"/>${T(845, 184, '25°', { s: 13, c: K.ver })}
      ${arco(K.azul, 3)}<circle cx="120" cy="300" r="7" fill="${K.azul}"/><circle cx="780" cy="300" r="7" fill="${K.azul}"/><circle cx="450" cy="62" r="7" fill="${K.nar}"/>
      ${T(120, 285, 'AOS', { a: 'middle', w: 600 })}${T(780, 285, 'LOS', { a: 'middle', w: 600 })}${T(450, 45, 'TCA (máxima elevación)', { a: 'middle', w: 600 })}
      ${sat(318, 100, .55)}${flecha(348, 82, 392, 57, K.azul)}<path d="M430,300 l20,-14 l20,14z" fill="${K.navy}"/>${T(450, 345, 'tú (UNSA)', { a: 'middle', s: 13 })}`,
      'Cuanto más alta la elevación mínima, más corto el pase: solo cuenta la parte del arco por encima de ella.', '0 0 900 355')}
    <h3>¿Cuánto dura? (satélites DTC a ~360 km, vistos desde la UNSA)</h3>
    <table><tr><th>Elevación mínima</th><th>Duración media</th><th>Pase más largo (sobre tu cabeza)</th><th>Uso</th></tr>
      <tr><td>0° (horizonte)</td><td>≈ 7,7 min</td><td>≈ 10 min</td><td>«Le queda» de la tabla «Sobre el horizonte»</td></tr>
      <tr><td>10°</td><td>≈ 4,6 min</td><td>≈ 6 min</td><td>el satélite ya se separó del horizonte</td></tr>
      <tr class="marca"><td>25°</td><td>≈ 2,4 min</td><td>≈ 3,2 min</td><td>donde un satélite DTC puede dar servicio</td></tr></table>
    <p class="fuentes">Calculado con el catálogo DTC actual (774, 448 y 232 pases en 6 h). Altura mediana de los DTC: 360 km (350–372 km); inclinaciones 43°, 53° y 55°.</p>
    <h3>¿Por qué no 15 minutos?</h3>
    <p>La duración depende de la <b>altura</b>: más alto, más lento cruza el cielo y más grande es su zona de cobertura. Los satélites DTC vuelan muy bajos (~360 km), así que cruzan el cielo en menos de 10 min. Los 12–15 min son de órbitas de 700–850 km, como los meteorológicos NOAA o los Starlink de internet más altos. La ISS (~420 km) da pases de unos 10 min.</p>
    <div class="caja">Cada satélite tiene varios <b>haces</b> y te cambia de uno a otro mientras pasa: en las grabaciones un mismo PCI dura del orden de 1 min, y un satélite (eNB) unos pocos minutos. Siempre hay varios DTC a la vista: la cobertura es continua aunque cada uno esté poco tiempo.</div>
    <h3>Comparar con Look4Sat</h3>
    <p>Las dos usan los mismos datos (CelesTrak), el mismo modelo de órbita (SGP4) y cuentan el pase igual: desde que el satélite aparece en el horizonte (0°) hasta que se esconde. Para que las horas coincidan, pon en Look4Sat la misma posición que en este programa (la de la UNSA es −16,4053, −71,5246, 2330 m), deja apagada la hora UTC y actualiza sus datos el mismo día. Comprobado con su código: menos de 1 segundo de diferencia con los mismos datos.</p></div>`; } };

  // --------------------------------------------------------------------------------------------------------------
  P.ident = { titulo: 'Cómo se identifica el satélite de cada señal', html: () => `<div class="doc">
    <h2>De un haz recibido a un satélite con nombre</h2>
    <p class="lead">Cada satélite Starlink D2C es un <b>eNB</b> (estación base LTE) en órbita, y su número de eNB es el mismo número del satélite en el catálogo: <b>eNB 11447 = STARLINK-11447 [DTC]</b>.</p>
    ${fig(`${caja(20, 40, 190, 80, ['1 · Haz (PCI)', 'PSS/SSS cada segundo'])}${flecha(212, 80, 238, 80)}
      ${caja(240, 40, 190, 80, ['2 · SIB1', 'Cell ID → eNB'])}${flecha(432, 80, 458, 80)}
      ${caja(460, 40, 200, 80, ['3 · Catálogo', 'STARLINK-&lt;eNB&gt; [DTC]'])}${flecha(662, 80, 688, 80)}
      ${caja(690, 40, 190, 80, ['4 · Comprobación', 'elevación + Doppler'], { c: K.ver })}
      <rect x="160" y="175" width="440" height="40" fill="${K.azul}" rx="6"/><rect x="600" y="175" width="176" height="40" fill="${K.nar}" rx="6"/>
      ${T(380, 201, 'eNB (20 bits): 11447', { a: 'middle', c: '#fff', w: 600 })}${T(688, 201, 'celda (8 bits): 177', { a: 'middle', c: '#fff', w: 600 })}
      ${T(150, 201, 'Cell ID (ECI, 28 bits) =', { a: 'end', w: 600 })}${T(470, 245, 'ECI = eNB × 256 + celda = 11447 × 256 + 177 = 2 930 609', { a: 'middle', s: 14, c: K.suave })}`,
      'El Cell ID del SIB1 se parte en eNB y celda local. Varios haces (PCI distintos) del mismo satélite comparten el eNB.', '0 0 900 265')}
    <h3>1 · El haz</h3><p>El Seguimiento detecta cada haz por su <b>PSS/SSS</b>: así obtiene su PCI, su potencia y su Doppler residual cada segundo. Un PCI solo no dice qué satélite es: se reutiliza en otros haces y en otros satélites.</p>
    <h3>2 · El SIB1</h3><p>Cada 30 s se decodifican el MIB y el <b>SIB1</b> de cada haz. El SIB1 trae el PLMN (716-88), el TAC y el <b>Cell ID</b>; de él sale el eNB.</p>
    <h3>3 · El número del satélite</h3><p>Comprobado en vivo con el X300: los 8 eNB recibidos en una sesión (11157, 11160, 11164, 11355, 11445, 11447, 11453, 11493) existen como «STARLINK-&lt;eNB&gt; [DTC]» en el catálogo oficial, y los 8 estaban sobre tu horizonte mientras se recibían. Así que el eNB <b>es</b> el número del satélite.</p>
    <h3>4 · La comprobación</h3><p>Con los elementos orbitales y SGP4 se calcula dónde estaba STARLINK-&lt;eNB&gt; mientras llegaba la señal:</p>
    <ul><li><b>Confianza alta</b>: existe en el catálogo y estaba sobre tu horizonte.</li>
      <li><b>Media</b>: existe, pero sale bajo tu horizonte. Revisa la posición del observador o la edad de los elementos.</li>
      <li><b>Baja</b>: no hay ningún STARLINK con ese número (probablemente una celda terrestre). El candidato por Doppler es solo orientativo.</li></ul>
    <p>Además se ajusta el <a href="#" data-info="doppler">Doppler residual</a> de los candidatos que estaban encima, como segunda prueba independiente (columna χ²ᵣ). Con elementos de pocos días los candidatos cercanos explican la curva casi igual, por eso el número manda.</p>
    <div class="caja w">Un PCI que desaparece y vuelve puede ser <i>otro</i> satélite: al reaparecer se pide de nuevo su SIB1.</div></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.potencia = { titulo: 'Potencia en dBm y calibración', html: () => `<div class="doc">
    <h2>De dBFS (lo que mide el X300) a dBm (lo que muestra un teléfono)</h2>
    <p class="lead">El X300 mide en <b>dBFS</b>: dB respecto a su escala máxima, que depende de la ganancia. Para dar dBm hace falta una referencia absoluta, y la app usa el <b>ruido térmico</b>, que es igual en todos los receptores.</p>
    ${fig(`<path d="M60,240 ${Array.from({ length: 80 }, (_, i) => `L${60 + i * 10},${240 - (i > 25 && i < 55 ? 70 + 8 * Math.sin(i) : 6 * Math.sin(i * 1.7))}`).join(' ')}" stroke="${K.azul}" stroke-width="2" fill="none"/>
      <line x1="60" y1="244" x2="860" y2="244" stroke="${K.nar}" stroke-width="2" stroke-dasharray="6 5"/>${T(860, 268, 'piso de ruido medido (dBFS) ≙ −174 + 10·log10(15 kHz) + NF (dBm)', { a: 'end', s: 14, c: K.nar })}
      ${T(460, 150, 'portadora', { a: 'middle', c: K.azul, w: 600 })}${flecha(470, 160, 470, 236, K.ver, 1.8)}${T(480, 205, 'SNR', { s: 14, c: K.ver })}`,
      'La figura de ruido (NF) es el ruido que añade la cadena de recepción: unos 5 dB con el X300 solo, 1–2 dB con un buen LNA delante.', '0 0 900 290')}
    <div class="caja"><b>calibración (dB) = −174 + 10·log10(15 000) + NF − piso medido (dBFS)</b> · Con NF = 5 dB el ruido por elemento de recurso es −127,2 dBm. Después, dBm = dBFS + calibración.</div>
    <ul><li>Se usa el piso <b>mínimo</b> de la sesión, porque otros haces satelitales pueden levantarlo. Para cada grabación se recuerda en <code>estado/calibracion.json</code>.</li>
      <li>Si mediste con un generador de señal por cable, escribe la <b>calibración manual</b> y la figura de ruido se ignora.</li>
      <li>Los valores <b>relativos</b> (SNR, RSRQ, cambios en el tiempo) no dependen de esto.</li></ul>
    <h3>RSRP, RSRQ, RSSI y SNR</h3>
    <table><tr><th>Medida</th><th>Qué es</th></tr>
      <tr><td>RSRP</td><td>Potencia media de un elemento de recurso con señal de referencia (CRS). Es lo que muestran NetMonster y los teléfonos.</td></tr>
      <tr><td>RSSI</td><td>Potencia total en el ancho de la celda: señal + ruido + interferencia.</td></tr>
      <tr><td>RSRQ</td><td>N·RSRP / RSSI: calidad, de −3 (excelente) a −20 dB (mala).</td></tr>
      <tr><td>SNR</td><td>Satelital: SINR medida con la PSS (los demás haces cuentan como interferencia). Terrestre: RSRP sobre el ruido térmico.</td></tr></table>
    <h3>Cómo las estima el Analizador (cada 100 ms, promedio por segundo)</h3>
    <table><tr><th>Medida</th><th>Fórmula</th><th>Notas</th></tr>
      <tr><td>Correlación con la PSS</td><td>c = Σ y[n]·PSS*[n] (62 subportadoras, a 1,92 Msps, con el Doppler del haz descontado)</td><td>en las posiciones de la PSS del haz (cada 5 ms)</td></tr>
      <tr><td>Piso (ruido + interferencia)</td><td>P_piso = media |c|² en retardos SIN PSS = 62·(N₀+I)</td><td>incluye los otros haces y los datos: por eso es SINR</td></tr>
      <tr><td><b>RSRP</b> (dBFS)</td><td>10·log₁₀((|c|² − P_piso) / 62²) = potencia por RE de la PSS</td><td>la PSS va a la misma potencia por RE que las CRS si no hay refuerzo (no publicado para la D2C)</td></tr>
      <tr><td><b>RSRP</b> (dBm)</td><td>RSRP_dBFS + calibración (ruido térmico: −174 + 10·log₁₀ 15 000 + NF)</td><td>NF = 5 dB por defecto</td></tr>
      <tr><td><b>SINR</b> (dB)</td><td>10·log₁₀((|c|² − P_piso) / (P_piso / 62)) = E_s / (N₀ + I) por RE</td><td>D2C: −6 a −14 dB medido</td></tr>
      <tr><td><b>RSSI</b></td><td>potencia total en las 12·N_RB subportadoras del canal (partes no borradas por el filtro, extrapolada)</td><td>señal + ruido + interferencia</td></tr>
      <tr><td><b>RSRQ</b> (dB)</td><td>10·log₁₀(N_RB · RSRP / RSSI), N_RB = 25</td><td>36.214; de −3 (excelente) a −20 dB</td></tr></table>
    <p>Es la misma definición que usa un teléfono (3GPP TS 36.214), con una diferencia: el teléfono promedia las CRS y aquí se usa la PSS, porque con SINR &lt; 0 dB es la única señal que se puede seguir haz por haz (combina 5 ms × 20 = 100 ms de correlación).</p></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.sgp4 = { titulo: 'Órbitas: elementos orbitales y SGP4', html: () => `<div class="doc">
    <h2>Cómo se calcula dónde está cada satélite</h2>
    ${fig(`${caja(20, 50, 200, 90, ['Elementos orbitales', 'CelesTrak · TLE API', 'Space-Track'])}${flecha(222, 95, 258, 95)}
      ${caja(260, 50, 170, 90, ['SGP4', 'posición y velocidad', '(TEME)'])}${flecha(432, 95, 468, 95)}
      ${caja(470, 50, 170, 90, ['Tierra (ECEF)', 'hora sidérea', 'lat · lon · altura'])}${flecha(642, 95, 678, 95)}
      ${caja(680, 50, 200, 90, ['Tu posición', 'elevación · azimut', 'distancia · Doppler'], { c: K.ver })}`, '', '0 0 900 180')}
    <p>Los <b>elementos orbitales</b> (formato OMM/TLE) los publica el 18th Space Defense Squadron con datos de SpaceX. Se descargan solo los satélites <b>Direct-to-Cell</b> (los que llevan «[DTC]» en el nombre). Unos 640 de los ~11 200 Starlink.</p>
    <ul><li><b>Fuentes, en orden</b>: CelesTrak (no responde desde esta red) → <b>TLE API</b> (tle.ivanstanojevic.me, copia pública de CelesTrak, sin cuenta) → Space-Track (opcional, con cuenta propia). También se puede importar un archivo.</li>
      <li><b>Actualización</b>: sola cada 8 h (nunca más de una vez cada 2 h). Los DTC nuevos entran y los que reentran salen. Se guarda un historial: una grabación antigua se calcula con los elementos más cercanos a su fecha.</li>
      <li><b>SGP4</b> es el modelo para el que se ajustan esos elementos: es el mismo que usan Look4Sat, Gpredict o Skyfield. Comprobado contra Skyfield: diferencia &lt; 0,01°.</li>
      <li><b>Precisión</b>: unos 1–2 km con elementos de 1 día y decenas de km con una semana, sobre todo a lo largo de la órbita (adelantado o atrasado unos segundos). Los Starlink maniobran a menudo: conviene tener elementos del día.</li></ul></div>` };

  // --------------------------------------------------------------------------------------------------------------
  const NOFFS_UL = { 1: 18000, 2: 18600, 3: 19200, 4: 19950, 5: 20400, 7: 20750, 8: 21450, 12: 23010, 13: 23180, 17: 23730, 20: 24150, 25: 26040, 26: 26690, 28: 27210, 66: 131972, 71: 133122 };
  const NOMBRE = { 1: 'IMT 2100', 2: 'PCS 1900', 3: 'DCS 1800', 4: 'AWS-1', 5: 'CLR 850', 7: 'IMT-E 2600', 8: 'E-GSM 900', 12: 'Lower 700 (EE. UU.)', 13: 'Upper 700 C', 17: 'Lower 700 B/C', 20: 'Digital Dividend 800', 25: 'PCS extendida', 26: '850 extendida', 28: 'APT 700', 66: 'AWS-3 extendida', 71: '600 MHz' };
  const PERU = { 2: 'Entel, Claro, Movistar, Bitel · D2C Starlink (EARFCN 950)', 4: 'Entel (bloque B), Movistar', 5: 'Claro, Movistar (850)', 7: 'Claro (EARFCN 2975, captura propia)', 28: 'Entel, Claro, Movistar (700 MHz, 2016)', 66: 'AWS-3: Bitel (2023), verificar' };
  P.bandas = { titulo: 'Bandas LTE, frecuencias y EARFCN', html: () => `<div class="doc">
    <h2>EARFCN: el número de canal de LTE</h2>
    <p class="lead">En LTE cada frecuencia de portadora (centro del canal, en pasos de 100 kHz) tiene un número: el <b>EARFCN</b>. La bajada (DL, del satélite/antena al teléfono) y la subida (UL) tienen EARFCN distintos.</p>
    <div class="caja"><b>F<sub>DL</sub> = F<sub>DL,low</sub> + 0,1 × (N<sub>DL</sub> − N<sub>offs,DL</sub>)</b> (MHz) · Ejemplo, banda 2: EARFCN 950 → 1930 + 0,1 × (950 − 600) = <b>1965,0 MHz</b> (D2C Starlink en Perú). En FDD la subida está a una distancia fija: banda 2 → 80 MHz más abajo (1885,0 MHz).</div>
    <h3>Calculadora</h3>
    <div class="calc"><div><label>Banda</label><select id="ib-b"></select></div>
      <div><label>EARFCN de bajada</label><input id="ib-n" type="number" value="950"></div>
      <div class="r" id="ib-r"></div></div>
    <div class="calc" style="margin-top:8px"><div><label>Frecuencia de bajada (MHz)</label><input id="ib-f" type="number" step="0.1" value="1965"></div><div class="r" id="ib-r2"></div></div>
    <h3>Bandas FDD que entiende el Analizador</h3>
    <table id="ib-t"><tr><th>Banda</th><th>Nombre</th><th>Bajada (MHz)</th><th>Subida (MHz)</th><th>EARFCN DL</th><th>En Perú</th></tr></table>
    <h3>Anchos de canal</h3>
    <table><tr><th>Ancho</th><th>PRB</th><th>Subportadoras</th><th>Muestreo usado (srsRAN)</th></tr>
      ${[[1.4, 6], [3, 15], [5, 25], [10, 50], [15, 75], [20, 100]].map(([b, p]) => `<tr ${p === 25 ? 'class="marca"' : ''}><td>${fmt(b, b % 1 ? 1 : 0)} MHz</td><td>${p}</td><td>${p * 12}</td><td>${fmt({ 6: 1.92, 15: 3.84, 25: 5.76, 50: 11.52, 75: 15.36, 100: 23.04 }[p], 2)} Msps</td></tr>`).join('')}</table>
    <p class="fuentes">Fuente: 3GPP TS 36.101, tabla 5.7.3-1. 1 PRB = 12 subportadoras de 15 kHz = 180 kHz. La D2C usa 5 MHz (25 PRB).</p></div>`,
    alAbrir: async c => {
      let B = []; try { B = (await (await fetch('/api/bandas')).json()).bandas; } catch (e) { return; }
      c.querySelector('#ib-t').insertAdjacentHTML('beforeend', B.map(b => `<tr ${b.banda === 2 ? 'class="marca"' : ''}><td><b>${b.banda}</b></td><td>${NOMBRE[b.banda] || ''}</td><td>${b.dl[0]}–${b.dl[1]}</td><td>${b.ul[0]}–${b.ul[1]}</td><td>${b.earfcn[0]}–${b.earfcn[1]}</td><td>${PERU[b.banda] || ''}</td></tr>`).join(''));
      const sb = c.querySelector('#ib-b'); sb.innerHTML = B.map(b => `<option value="${b.banda}">B${b.banda} · ${NOMBRE[b.banda] || ''}</option>`).join(''); sb.value = '2';
      const calc = () => { const b = B.find(x => x.banda === +sb.value), n = +c.querySelector('#ib-n').value, r = c.querySelector('#ib-r');
        if (!b) return; if (!(n >= b.earfcn[0] && n <= b.earfcn[1])) { r.innerHTML = `<span style="color:var(--err)">El EARFCN de bajada de B${b.banda} va de ${b.earfcn[0]} a ${b.earfcn[1]}</span>`; return; }
        const f = b.dl[0] + 0.1 * (n - b.earfcn[0]), ul = f - (b.dl[0] - b.ul[0]), nul = NOFFS_UL[b.banda] + (n - b.earfcn[0]);
        r.innerHTML = `Bajada <b>${fmt(f, 1)} MHz</b> · subida ${ul <= b.ul[1] + 1e-6 ? `${fmt(ul, 1)} MHz (EARFCN UL ${nul})` : 'no tiene (solo bajada)'}`; };
      const inv = () => { const f = +c.querySelector('#ib-f').value; const l = B.filter(b => f >= b.dl[0] && f <= b.dl[1]).map(b => `B${b.banda}: <b>${Math.round(b.earfcn[0] + (f - b.dl[0]) * 10)}</b>`);
        c.querySelector('#ib-r2').innerHTML = l.length ? 'EARFCN de bajada → ' + l.join(' · ') : '<span style="color:var(--err)">Ninguna banda de la tabla tiene bajada en esa frecuencia</span>'; };
      sb.onchange = calc; c.querySelector('#ib-n').oninput = calc; c.querySelector('#ib-f').oninput = inv; calc(); inv(); } };

  // --------------------------------------------------------------------------------------------------------------
  const ear2 = f => Math.round(600 + (f - 1930) * 10), ear4 = f => Math.round(1950 + (f - 2110) * 10), ear28 = f => Math.round(9210 + (f - 758) * 10);
  P.operadores = { titulo: 'Operadores móviles en Perú: bandas y EARFCN', html: () => `<div class="doc">
    <h2>Quién usa qué en Perú (LTE)</h2>
    <p class="lead">MCC de Perú = <b>716</b>. Cada operador tiene su MNC. Las capturas propias (X300) están marcadas; lo que viene de documentos públicos lleva su fuente. Lo marcado <b>«verificar»</b> no se confirmó en el MTC u OSIPTEL.</p>
    <table><tr><th>Operador</th><th>PLMN</th><th>Bandas LTE</th></tr>
      <tr><td><b>Entel Perú</b></td><td>716-17</td><td>B2 (bloques D y E), B4 AWS (bloque B), B28 700 MHz (bloque A)</td></tr>
      <tr class="marca"><td><b>Entel + Starlink (satelital D2C)</b></td><td>716-88</td><td>B2 EARFCN 950 (1965 MHz), 5 MHz: captura propia</td></tr>
      <tr><td><b>Claro</b> (América Móvil)</td><td>716-10</td><td>B2 1900 (LTE desde 2014), B7 2,6 GHz, B28 700 MHz (bloque B)</td></tr>
      <tr><td><b>Movistar</b> (Telefónica, hoy Integratel)</td><td>716-06</td><td>B4 AWS (2013), B28 700 MHz (bloque C), 850/1900 (verificar)</td></tr>
      <tr><td><b>Bitel</b> (Viettel)</td><td>716-15</td><td>B2 1900 (banda C), AWS-3 y 2300 MHz (2023)</td></tr></table>
    <h3>Bloques conocidos y su EARFCN de bajada</h3>
    <table><tr><th>Banda</th><th>Bloque</th><th>Operador</th><th>Bajada (MHz)</th><th>Subida (MHz)</th><th>EARFCN DL</th></tr>
      <tr><td>B2</td><td>D</td><td>Entel</td><td>1945–1950</td><td>1865–1870</td><td>${ear2(1945)}–${ear2(1950)}</td></tr>
      <tr class="marca"><td>B2</td><td>E</td><td>Entel</td><td>1962,5–1975</td><td>1882,5–1895</td><td>${ear2(1962.5)}–${ear2(1975)} · <b>950</b> D2C, <b>1000</b> terrestre</td></tr>
      <tr><td>B2</td><td>C</td><td>Bitel</td><td>1977,5–1990</td><td>1897,5–1910</td><td>${ear2(1977.5)}–${ear2(1990)} (incluye 1175)</td></tr>
      <tr><td>B4</td><td>B</td><td>Entel (vía Americatel, 2013)</td><td>2130–2150</td><td>1730–1750</td><td>${ear4(2130)}–${ear4(2150)}</td></tr>
      <tr><td>B28</td><td>A</td><td>Entel</td><td>758–773</td><td>703–718</td><td>${ear28(758)}–${ear28(773)} (verificar)</td></tr>
      <tr><td>B28</td><td>B</td><td>Claro</td><td>773–788</td><td>718–733</td><td>${ear28(773)}–${ear28(788)} (verificar)</td></tr>
      <tr><td>B28</td><td>C</td><td>Movistar</td><td>788–803</td><td>733–748</td><td>${ear28(788)}–${ear28(803)} (verificar)</td></tr></table>
    <p class="fuentes">700 MHz: cada operador recibió 2×15 MHz en 2016. El orden A/B/C es el de la canalización APT, que la fuente no detalla: verificar en el MTC.</p>
    <h3>Capturas propias (X300, Arequipa)</h3>
    <table><tr><th>Celda</th><th>PLMN</th><th>Banda · EARFCN</th><th>Ancho</th><th>Detalle</th></tr>
      <tr class="marca"><td>Starlink D2C (Entel)</td><td>716-88</td><td>B2 · 950 (1965,0 MHz)</td><td>5 MHz</td><td>1 antena; el eNB es el número del satélite; el TAC cambia por haz</td></tr>
      <tr><td>Entel terrestre</td><td>716-17</td><td>B2 · 1000 (1970,0 MHz)</td><td>10 MHz</td><td>eNB 140059, 4 antenas</td></tr>
      <tr><td>Claro terrestre</td><td>716-10</td><td>B7 · 2975 (2642,5 MHz)</td><td>15 MHz</td><td>eNB 183903 / 184086</td></tr></table>
    <h3>Fuentes</h3>
    <ul class="fuentes">
      <li>OSIPTEL, DT-43 «Estado del espectro» (2019) e Informe 276-2025-DPRC: Entel con 17,5 + 17,5 MHz en 1900.</li>
      <li>TeleSemana (2016): <a href="https://www.telesemana.com/blog/2016/05/26/peru-claro-movistar-y-entel-adquirieron-espectro-en-700-mhz/">Claro, Movistar y Entel adquirieron espectro en 700 MHz</a></li>
      <li>TeleSemana (2013): <a href="https://www.telesemana.com/blog/2013/12/03/claro-peru-desplegara-lte-en-la-banda-de-1900-mhz/">Claro Perú desplegará LTE en 1900 MHz</a></li>
      <li>GSMA (2023): <a href="https://www.gsma.com/latinamerica/wp-content/uploads/2023/11/GSMA_El-impacto-de-los-precios-del-espectro-en-Peru.pdf">El impacto de los precios del espectro en Perú</a></li>
      <li>OSIPTEL ante el Congreso: <a href="https://www.congreso.gob.pe/Docs/comisiones2018/Transportes/files/03sesionordinaria/osiptel.pdf">presentación (2018)</a></li>
      <li>DS 231-2013-EF (AWS para Americatel / Entel); RVM 380-2014-MTC/03 (transferencia a Entel).</li></ul></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.starlink = { titulo: 'Starlink Direct-to-Cell', html: () => `<div class="doc">
    <h2>Un eNB LTE en cada satélite</h2>
    <p class="lead">Starlink Direct-to-Cell (DTC) pone una estación base <b>LTE estándar</b> en satélites de órbita baja. Un teléfono normal la ve como una celda más: no necesita hardware especial, solo estar en la lista del operador y tener la configuración (carrier config) que marca ese PLMN como satelital.</p>
    <div class="resumen-sat"><div><b>~640</b><span>satélites con «[DTC]» en el catálogo</span></div><div><b>360 km</b><span>altura mediana (350–372)</span></div><div><b>5 MHz</b><span>25 PRB, 1 puerto de antena</span></div><div><b>±40 kHz</b><span>Doppler sin compensar</span></div><div><b>&lt; 10 min</b><span>un pase de horizonte a horizonte</span></div></div>
    <h3>En Perú, Chile y EE. UU.</h3>
    <table><tr><th>País</th><th>Operador</th><th>PLMN satelital</th><th>Canal</th><th>Cómo se sabe</th></tr>
      <tr class="marca"><td>Perú</td><td>Entel</td><td>716-88</td><td>B2 · EARFCN 950 (1965 MHz)</td><td>carrier config del teléfono + captura propia con X300</td></tr>
      <tr><td>Chile</td><td>Entel</td><td>730-29</td><td>B2 · EARFCN 1175 (1987,5 MHz)</td><td>ServiceMode de un teléfono registrado</td></tr>
      <tr><td>EE. UU.</td><td>T-Mobile</td><td>310-830</td><td>PCS bloque G, 1990–1995 MHz</td><td>mediciones publicadas (arXiv 2506.00283)</td></tr></table>
    <h3>Lo que tiene de especial la señal</h3>
    <ul><li><b>Doppler precompensado por haz</b>: el satélite corre su frecuencia para que el centro de cada haz la reciba exacta. Te llega un residual pequeño, que cambia al cambiar de haz. <a href="#" data-info="doppler">Más</a></li>
      <li><b>Haces</b>: cada satélite tiene varios, y cada haz es una celda con su PCI. En las grabaciones un PCI dura alrededor de 1 min y el TAC cambia de un haz a otro.</li>
      <li><b>eNB = número del satélite</b> (eNB 11447 = STARLINK-11447). <a href="#" data-info="ident">Más</a></li>
      <li><b>Sin NTN de 3GPP</b>: no hay SIB19 ni efemérides en la señal (eso es 5G NR-NTN, Rel-17). Las órbitas se toman del catálogo público (TLE/OMM + SGP4).</li>
      <li><b>Potencia</b>: muy débil, al nivel del ruido (RSRP −113 a −133 dBm en las grabaciones, SINR negativa). Se detecta por correlación con la PSS/SSS, no por energía.</li>
      <li><b>Prioridad</b>: la celda satelital es el último recurso: el teléfono la usa cuando no hay cobertura terrestre.</li></ul>
    <h3>En la ficha del teléfono</h3>
    <p>Entel pide un equipo de la lista, el sistema actualizado, VoLTE y roaming activos y la red «Entel SpaceX». Android oculta los PLMN satelitales en la búsqueda manual de redes (<code>remove_satellite_plmn_in_manual_network_scan_bool</code>).</p>
    <p class="fuentes">Referencias: Garcia-Cabeza et al., arXiv 2506.00283 · Chen et al., arXiv 2611.11065 (Doppler residual) · Kassas et al., OSU / Inside GNSS (2026) · RVM 0112-2025-MTC/03 (prueba Entel–Starlink, Quilca).</p></div>` };

  // --------------------------------------------------------------------------------------------------------------
  P.trama = { titulo: 'Estructura de la trama LTE de la D2C (satélite)', html: () => `<div class="doc">
    <h3>¿Es NTN?</h3>
    <p>Sí, en sentido amplio: es una red <b>no terrestre</b> (el eNB va en el satélite, a ~360 km). Pero la señal es <b>LTE 4G estándar (Rel-8…)</b>: no lleva las adaptaciones de <b>5G NR-NTN (3GPP Rel-17)</b> como el SIB19 con efemérides, el K_offset o el avance temporal calculado por el propio teléfono con GNSS. Starlink resuelve el Doppler y el retardo <b>en el satélite</b> (precompensación por haz), por eso un teléfono LTE normal se conecta.</p>
    <h3>La trama de radio LTE FDD</h3>
    <table><tr><th>Nivel</th><th>Duración</th><th>Contenido</th></tr>
      <tr><td>Trama de radio</td><td>10 ms</td><td>10 subtramas; numerada por el SFN (0–1023, va en el MIB)</td></tr>
      <tr><td>Subtrama (TTI)</td><td>1 ms</td><td>2 ranuras; la unidad de programación</td></tr>
      <tr><td>Ranura</td><td>0,5 ms</td><td>7 símbolos OFDM (CP normal) o 6 (CP extendido)</td></tr>
      <tr><td>Bloque de recursos (PRB)</td><td>1 ranura × 180 kHz</td><td>12 subportadoras de 15 kHz; la D2C usa 25 PRB = 5 MHz</td></tr>
      <tr><td>Elemento de recurso (RE)</td><td>1 símbolo × 15 kHz</td><td>la unidad mínima; el RSRP es la potencia por RE de referencia</td></tr></table>
    <h3>Dónde va cada canal (y qué lee el Analizador)</h3>
    <table><tr><th>Canal / señal</th><th>Posición</th><th>Qué da</th><th>En el Analizador</th></tr>
      <tr><td>PSS</td><td>último símbolo de la ranura 0 y 10 (sf 0 y 5), 6 PRB centrales</td><td>N_id2 (0–2), sincronía de 5 ms</td><td>detección de haces, Doppler, RSRP/SINR</td></tr>
      <tr><td>SSS</td><td>símbolo anterior a la PSS</td><td>N_id1 (0–167) → PCI = 3·N_id1 + N_id2; inicio de trama; CP</td><td>PCI de cada haz</td></tr>
      <tr><td>PBCH (MIB)</td><td>sf 0, símbolos 0–3 de la ranura 1, 6 PRB centrales; se repite 4 tramas (40 ms)</td><td>ancho de banda, PHICH, SFN; los puertos de antena por la máscara del CRC</td><td>«mib_sib mib» (srsRAN_4G)</td></tr>
      <tr><td>PCFICH / PDCCH / PHICH</td><td>primeros 1–3 símbolos de cada subtrama (CFI)</td><td>dónde va cada dato (DCI), ACK/NACK de subida</td><td>el CFI y el DCI del SIB1 se hallan <b>a ciegas</b> (con SINR &lt; 0 el PCFICH no se lee)</td></tr>
      <tr><td>CRS</td><td>símbolos 0 y 4 de cada ranura, cada 6 subportadoras, desplazadas PCI mod 6</td><td>estimación del canal; RSRP oficial</td><td>estimación del canal del SIB1</td></tr>
      <tr><td>PDSCH: SIB1</td><td>sf 5 de las tramas pares; se renueva cada 80 ms</td><td>PLMN, TAC, Cell ID, programación de los demás SIB</td><td>«mib_sib sib1» (srsRAN_4G): combina repeticiones</td></tr>
      <tr><td>PDSCH: SI (SIB2, SIB3…)</td><td>ventanas de «si-WindowLength» cada «si-Periodicity»</td><td>acceso aleatorio, reselección…</td><td>aún no decodificados (van bajo la terrestre)</td></tr></table>
    <p>En la pestaña <b>Satélites → Estructura de la trama</b> está el dibujo de una trama, de 32 tramas (SIB1 y ventanas SI de la D2C) y de un PRB con las CRS de cada PCI, con los valores decodificados: en la D2C Entel, 25 PRB, 1 puerto, CP normal, CFI 3, SIB1 con MCS 5 en 6 PRB (DCI formato 1A), ventana SI de 20 ms, SI-1 (SIB2) y SI-2 (SIB3) cada 320 ms.</p>
    <h3>Qué cambia frente a una celda terrestre</h3>
    <ul><li>Nada en la estructura: es la misma trama. Cambian los <b>valores</b>: 1 antena, CFI 3 (más control, más robusto), SIB1 con MCS bajo, q-RxLevMin −124 dBm (acepta señal muy débil), TAC que cambia con el haz/satélite.</li>
      <li>Cada haz es una celda con su PCI; un satélite (eNB) tiene varios haces.</li>
      <li>El Doppler y el retardo los compensa el satélite (no hay K_offset ni SIB19).</li></ul></div>` };
  // --------------------------------------------------------------------------------------------------------------
  P.requisitos = { titulo: 'Requisitos del proyecto: dónde está cada uno', html: () => `<div class="doc">
    <p>Punto 7 del proyecto, «Análisis de redes satelitales (5G NTN)»: con software (Python; MATLAB no hace falta) y hardware USRP (X300). Para la red real disponible en Perú (Starlink D2C de Entel), la red satelital es <b>LTE 4G desde satélite</b>; la parte 5G NR-NTN (SIB19, K_offset) se hizo en la red de laboratorio <code>red_ntn</code>.</p>
    <table><tr><th>Requisito</th><th>Dónde está en la app</th><th>Cómo se obtiene</th></tr>
      <tr><td><b>i.</b> Posición orbital</td><td>Constelación DTC: mapa 2D, globo 3D, tarjeta del satélite</td><td>elementos orbitales oficiales + SGP4 (latitud, longitud, altura, elevación, azimut, distancia)</td></tr>
      <tr><td><b>i.</b> Trayectoria</td><td>Constelación DTC: traza blanca del satélite elegido; Próximos pases (AOS/TCA/LOS)</td><td>SGP4 hacia atrás y adelante (±45 min por defecto)</td></tr>
      <tr><td><b>i.</b> K_offset</td><td>ventana «Retardo, TA y K_offset»; red <code>red_ntn</code> (SIB19)</td><td>en LTE D2C no existe; se calcula el retardo y el RTT con SGP4 (K_offset ≈ ⌈RTT⌉ en NR-NTN)</td></tr>
      <tr><td><b>i.</b> Doppler</td><td>Seguimiento (Doppler residual medido); Constelación (Doppler calculado)</td><td>medido: PSS/SSS − error del receptor (referencia terrestre); calculado: −f·v_r/c</td></tr>
      <tr><td><b>ii.</b> Cell ID, TAC, PLMN</td><td>Seguimiento (tablas y detalle); Satélites</td><td>SIB1 decodificado («mib_sib sib1», srsRAN_4G)</td></tr>
      <tr><td><b>ii.</b> BW</td><td>Seguimiento (columna BW); Estructura de la trama</td><td>MIB</td></tr>
      <tr><td><b>ii.</b> Estructura de tramas</td><td>Satélites → Estructura de la trama</td><td>MIB + SIB1 + DCI hallado (CP, puertos, PHICH, SFN, CFI, SIB1, ventanas SI)</td></tr>
      <tr><td><b>iii.</b> RSRP, RSRQ, SINR</td><td>Seguimiento (tablas, gráficos, detalle); Satélites (por eNB)</td><td>ver «Potencia en dBm y calibración»</td></tr></table>
    <p class="nd">«SIRN» del enunciado = SINR (relación señal a interferencia más ruido).</p></div>` };
  // --------------------------------------------------------------------------------------------------------------
  function abrir(id) { const p = P[id]; if (!p) return; Ventanas.abrir('info-' + id, { titulo: p.titulo, html: p.html(), alAbrir: p.alAbrir }); }
  document.addEventListener('click', e => { const a = e.target.closest('[data-info]'); if (!a) return; e.preventDefault(); e.stopPropagation(); const m = document.getElementById('menu'); if (m) m.hidden = true; abrir(a.dataset.info); }, true);
  window.Info = { abrir, temas: () => Object.keys(P) };
})();

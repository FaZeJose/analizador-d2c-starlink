"""Correcciones del receptor para el Analizador D2C Starlink.

- Referencia: una celda LTE terrestre (quieta y sincronizada) dentro de lo recibido. Su CFO y la deriva de su
  temporizacion son el error del oscilador y del reloj de muestreo del receptor, y se descuentan del satelite.
  En modo automatico se elige sola (la portadora mas fuerte del espectro recibido, fuera del canal satelital),
  se confirma con la SSS y, si se pierde, se busca otra.
- Calibracion: dBFS -> dBm igualando el piso de ruido por RE al ruido termico (-174 dBm/Hz + 10 log 15 kHz + NF).
"""
import collections
import json
import os
import time

import numpy as np

import medidas as ME

FS1 = ME.FS

# 36.101 tabla 5.7.3-1, bandas FDD: banda -> (F_DL_low MHz, F_DL_high MHz, N_offs_DL, N_DL max, F_UL_low MHz)
# (la subida es F_DL - (F_DL_low - F_UL_low): duplex fijo por banda)
BANDAS_FDD = {1: (2110, 2170, 0, 599, 1920), 2: (1930, 1990, 600, 1199, 1850), 3: (1805, 1880, 1200, 1949, 1710),
              4: (2110, 2155, 1950, 2399, 1710), 5: (869, 894, 2400, 2649, 824), 7: (2620, 2690, 2750, 3449, 2500),
              8: (925, 960, 3450, 3799, 880), 12: (729, 746, 5010, 5179, 699), 13: (746, 756, 5180, 5279, 777),
              17: (734, 746, 5730, 5849, 704), 20: (791, 821, 6150, 6449, 832), 25: (1930, 1995, 8040, 8689, 1850),
              26: (859, 894, 8690, 9039, 814), 28: (758, 803, 9210, 9659, 703), 66: (2110, 2200, 66436, 67335, 1710),
              71: (617, 652, 68586, 68935, 663)}
UL_ALTO = {66: 1780}      # B66: la subida es mas corta que la bajada (2180-2200 MHz es solo bajada)
BANDAS = {b: (v[0], v[2]) for b, v in BANDAS_FDD.items()}       # compatibilidad: (F_DL_low, N_offs_DL)
# PRB -> tasa de muestreo de srsRAN (simbolos no estandar: 25 PRB = 5.76 Msps) y ancho de banda nominal
TASA_PRB = {6: 1.92e6, 15: 3.84e6, 25: 5.76e6, 50: 11.52e6, 75: 15.36e6, 100: 23.04e6}
BW_PRB = {6: 1.4, 15: 3, 25: 5, 50: 10, 75: 15, 100: 20}


def earfcn_hz(banda, n):
    f_low, n_offs = BANDAS[banda]
    return (f_low + 0.1 * (n - n_offs)) * 1e6


def revisar_canal(banda, n, prb):
    """Comprueba que el EARFCN sea de la banda y que el canal (prb) quepa en la bajada. Devuelve
    dict(ok, f_dl_mhz, f_ul_mhz, rango, error)."""
    if banda not in BANDAS_FDD:
        return dict(ok=False, error=f"Banda {banda} no soportada (solo FDD: {', '.join(map(str, BANDAS_FDD))}).")
    dl_lo, dl_hi, n_offs, n_max, ul_lo = BANDAS_FDD[banda]
    if prb not in TASA_PRB:
        return dict(ok=False, error="PRB debe ser 6, 15, 25, 50, 75 o 100.")
    d = dict(rango=[n_offs, n_max], dl_mhz=[dl_lo, dl_hi])
    if not n_offs <= n <= n_max:
        return dict(d, ok=False, error=f"El EARFCN {n} no es de la banda {banda} (bajada: EARFCN {n_offs}–{n_max}, "
                                       f"{dl_lo}–{dl_hi} MHz).")
    f = dl_lo + 0.1 * (n - n_offs)
    d.update(f_dl_mhz=round(f, 1), f_ul_mhz=round(f - (dl_lo - ul_lo), 1))
    mitad = BW_PRB[prb] / 2
    if f - mitad < dl_lo - 1e-6 or f + mitad > dl_hi + 1e-6:
        return dict(d, ok=False, error=f"Un canal de {BW_PRB[prb]:g} MHz en {f:.1f} MHz se sale de la bajada de la banda "
                                       f"{banda} ({dl_lo}–{dl_hi} MHz).")
    return dict(d, ok=True)


def psd_ancha(X, fs, fc):
    """Espectro de todo lo recibido en celdas de 40 kHz (para buscar portadoras): (f_abs, dB)."""
    g = 40000 if len(X) % 40000 == 0 else 10000
    P = (np.abs(X[: len(X) // g * g]) ** 2).reshape(-1, g).mean(1)
    fr = np.fft.fftfreq(len(P), 1.0 / (len(P) * g * fs / len(X)))
    o = np.argsort(fr)
    return fc + fr[o], 10 * np.log10(P[o] + 1e-30)


def portadoras(f_abs, db, fc, banda, excluir_hz=1.5e6):
    """Celdas LTE candidatas a referencia: tramos ocupados (>10 dB sobre el piso) de al menos 1 MHz.
    Devuelve [(f, earfcn)] en el raster de 100 kHz, de la portadora mas fuerte a la mas debil."""
    piso = np.percentile(db, 20)
    occ = db > piso + 10
    df = f_abs[1] - f_abs[0]
    tramos, i = [], 0
    while i < len(occ):
        if occ[i]:
            j = i
            while j + 1 < len(occ) and occ[j + 1]:
                j += 1
            if (j - i + 1) * df >= 1.0e6 and not (i <= 1 and j >= len(occ) - 2):
                # bordes a -3 dB de la meseta (no en los faldones, que harian errar el centro 100-200 kHz)
                meseta = float(np.median(db[i:j + 1]))
                a_, b_ = i, j
                while a_ < b_ and db[a_] < meseta - 3:
                    a_ += 1
                while b_ > a_ and db[b_] < meseta - 3:
                    b_ -= 1
                tramos.append((f_abs[a_] - df / 2, f_abs[b_] + df / 2, meseta,
                               i <= 1, j >= len(occ) - 2))      # toca el borde izquierdo / derecho
            i = j + 1
        else:
            i += 1
    f_low, n_offs = BANDAS[banda]
    cands = []
    ANCHOS = (9e6, 4.5e6, 13.5e6, 18e6, 2.7e6)            # ocupado (-3 dB) de 10, 5, 15, 20 y 3 MHz
    for lo, hi, _nivel, borde_i, borde_d in sorted(tramos, key=lambda t: -t[2]):
        ancho = hi - lo
        if borde_i:          # cortado por la izquierda: el borde fiable es el derecho
            opciones = [hi - w / 2 for w in ANCHOS if w >= ancho - 0.2e6]
        elif borde_d:        # cortado por la derecha: el borde fiable es el izquierdo
            opciones = [lo + w / 2 for w in ANCHOS if w >= ancho - 0.2e6]
        else:
            opciones = [(lo + hi) / 2]
            # si no mide un ancho LTE estandar (otra portadora pegada), probar desde cada borde
            if min(abs(ancho - w) for w in ANCHOS + (1.08e6,)) > 0.4e6:
                opciones += [v for w in ANCHOS if w < ancho for v in (lo + w / 2, hi - w / 2)]
        for f0 in opciones:
            n0 = int(round((f0 / 1e6 - f_low) * 10)) + n_offs
            for dn in (0, 1, -1, 2, -2):           # el borde medido puede errar 100-200 kHz
                n = n0 + dn
                f = earfcn_hz(banda, n)
                if abs(f - fc) >= excluir_hz and all(abs(f - c) > 50e3 for c, _ in cands):
                    cands.append((f, n))
    return cands[:15]


class Referencia:
    """Celda terrestre de referencia. modo: 'auto', 'fijo' o 'no'.

    La etapa 1 (otro hilo) lee .f (banda a extraer) y .quiere_psd (si hace falta el espectro ancho);
    el bucle principal llama a paso() cada bloque."""

    def __init__(self, modo, banda, fc, cubre, log, emitir, earfcn=None):
        self.modo, self.banda, self.fc, self.cubre = modo, banda, fc, cubre
        self.log, self.emitir = log, emitir
        self.f = earfcn_hz(banda, earfcn) if modo == "fijo" else None
        self.n = earfcn if modo == "fijo" else None
        self.quiere_psd = modo == "auto"
        self.celda = None
        self.hist = collections.deque(maxlen=60)      # (t, cfo_hz, tau_us) de los ultimos 60 s
        self.confirmada = False
        self.fallos = 0
        self.probados = {}                            # f -> ultima vez que se probo
        self.cfo = self.deriva = None

    def escala(self):
        """Factor para llevar el error de frecuencia medido en la referencia a la frecuencia satelital."""
        return self.fc / self.f if self.f else 1.0

    def t0(self):
        return self.hist[0][0] if self.hist else None

    def _cambiar(self, f, n, t_blk):
        if self.f is not None:
            self.log(f"Se perdió la referencia EARFCN {self.n}: busco otra." if self.confirmada else
                     f"EARFCN {self.n}: no hay una celda terrestre confirmable.")
            if self.confirmada:
                self.emitir("E", dict(tipo="ref_perdida", earfcn=self.n, t_utc=t_blk.isoformat()))
        self.f, self.n = f, n
        self.celda, self.fallos, self.confirmada = None, 0, False
        self.hist.clear()
        if f is not None:
            self.quiere_psd = False
            self.log(f"Probando referencia terrestre EARFCN {n} ({f/1e6:.1f} MHz)")
        else:
            self.log("No hay ninguna celda terrestre utilizable en lo recibido: sigo sin corrección del oscilador.")

    def _elegir(self, psd, t_blk):
        """Modo automatico: si no hay referencia valida (o se perdio), probar otra portadora."""
        valida = (self.celda is not None and not self.celda.lazo.perdido and self.celda.pci is not None
                  and len(self.hist) >= 2)
        self.fallos = 0 if valida else self.fallos + 1
        # confirmada: se tolera 5 s sin medidas; candidata sin PSS en 2 s o sin confirmar en 4 s: la siguiente
        limite = 5 if self.confirmada else (2 if self.celda is None else 4)
        if self.f is not None and self.fallos < limite:
            return
        self.quiere_psd = True
        if psd is None:
            return
        ahora = time.time()
        cands = [c for c in portadoras(psd[0], psd[1], self.fc, self.banda)
                 if self.cubre(c[0], FS1) and ahora - self.probados.get(c[0], -1e9) > 60]
        if cands:
            self.probados[cands[0][0]] = ahora
            self._cambiar(cands[0][0], cands[0][1], t_blk)
        elif self.f is not None:
            self._cambiar(None, None, t_blk)

    def paso(self, yr, f_yr, n192, t_blk, psd):
        """yr: la banda de referencia a 1.92 Msps (o None), extraida en f_yr; psd: espectro ancho (o None)."""
        if self.modo == "auto":
            self._elegir(psd, t_blk)
        if yr is not None and f_yr == self.f:
            c = self.celda
            if c is None or c.lazo.perdido:
                r = ME.buscar(yr, rango=3000, paso=1000, psr_min=8.0, max_nid2=1)
                if r:
                    self.celda = c = ME.Celda(r[0]["nid2"], r[0]["cfo"], n192 + r[0]["k0"], r[0]["psr"], t_blk)
                    self.hist.clear()
                    self.log(f"Referencia terrestre: N_id2 {r[0]['nid2']} CFO ~{r[0]['cfo']:.0f} Hz PSR {r[0]['psr']:.0f}")
            if c is not None:
                ok = [v for v in c.lazo.procesar(yr, n192) if v["ok"]]
                pos = c.lazo.posiciones(n192, len(yr))
                if len(pos) > 20 and ok:
                    pci, conf, dif = c.lazo.identificar(yr, n192, pos)
                    if conf > 1.2 and abs(c.lazo.sss_cfo) < 3000:
                        if self.modo == "auto" and not self.confirmada and c.pci == pci:
                            self.confirmada = True
                            self.log(f"Referencia terrestre confirmada: EARFCN {self.n}, PCI {pci}")
                            self.emitir("E", dict(tipo="ref_ok", earfcn=self.n, pci=pci, t_utc=t_blk.isoformat()))
                        c.pci = pci
                        c.lazo.corregir_alias(dif, n_min=3)
                        tau = c.tau_us()
                        # la referencia es fuerte: su CFO absoluto sale directo de la SSS
                        c.hist.append((t_blk.timestamp(), c.lazo.sss_cfo, tau))
                        self.hist.append((t_blk.timestamp(), c.lazo.sss_cfo, tau))
        self.cfo = self.deriva = None
        if len(self.hist) >= 5:
            hh = np.array(self.hist)
            self.cfo = float(np.median(hh[-10:, 1]))
            self.deriva = float(np.polyfit(hh[:, 0] - hh[0, 0], hh[:, 2], 1)[0])

    def estado(self):
        r = lambda v, d=1: None if v is None else round(v, d)      # noqa: E731
        return dict(modo=self.modo, earfcn=self.n, f_mhz=self.f / 1e6 if self.f else None,
                    pci=self.celda.pci if self.celda else None, cfo_hz=r(self.cfo), deriva_us_s=r(self.deriva, 3),
                    ppm=r(-self.cfo / self.f * 1e6, 3) if self.cfo is not None and self.f else None)


class Calibracion:
    """dBFS -> dBm. El piso del canal (percentil 25 de las subbandas, en la escala del RSSI/RSRP por RE) se iguala
    al ruido termico. Con varios haces en la misma frecuencia el piso sube (suma de los demas haces), asi que se
    toma el MINIMO de la sesion (mediana de 5 s). En una grabacion ese minimo se recuerda entre sesiones (los
    primeros segundos salen ya calibrados); en vivo no, porque la antena/LNA pudo cambiar."""

    def __init__(self, nf_db, manual_db, ruta, clave, fs_canal):
        self.ruido_re_dbm = -174.0 + 10 * np.log10(15e3) + nf_db
        self.nf_db, self.manual = nf_db, manual_db
        self.ruta, self.clave = ruta, clave
        self.k_db = 10 * np.log10(128 * 15e3 / fs_canal ** 2)   # densidad del filtro -> potencia por RE (dBFS)
        self.ult = collections.deque(maxlen=5)
        self.piso_min = self.guardado = None
        if clave:
            try:
                self.piso_min = self.guardado = float(json.load(open(ruta))[clave])
            except Exception:
                pass

    def actualizar(self, ref_db):
        if ref_db is None:
            return
        self.ult.append(ref_db + self.k_db)
        if len(self.ult) == self.ult.maxlen:
            m = float(np.median(self.ult))
            self.piso_min = m if self.piso_min is None else min(self.piso_min, m)

    def poner_fs(self, fs_canal):
        """Cambio de ancho (PRB automatico): el piso guardado es por RE y sigue valiendo."""
        self.k_db = 10 * np.log10(128 * 15e3 / fs_canal ** 2)

    def actualizar_re(self, piso_re):
        """Igual que actualizar(), con el piso ya por RE (p. ej. el de todo el espectro, filtro.piso_re_dbfs)."""
        if piso_re is not None:
            self.actualizar(piso_re - self.k_db)

    @property
    def cal_db(self):
        if self.manual is not None:
            return self.manual
        return None if self.piso_min is None else self.ruido_re_dbm - self.piso_min

    def estado(self):
        piso = float(np.median(self.ult)) if self.ult else None
        sobre = piso - self.piso_min if piso is not None and self.piso_min is not None else None
        r = lambda v: None if v is None else round(float(v), 1)      # noqa: E731
        return dict(cal_db=r(self.cal_db), modo="manual" if self.manual is not None else "ruido térmico",
                    nf_db=self.nf_db, ruido_re_dbm=r(self.ruido_re_dbm) if self.manual is None else None,
                    piso_sobre_termico_db=r(sobre))

    def guardar(self):
        if not self.clave or self.piso_min is None or self.piso_min == self.guardado:
            return
        try:
            d = json.load(open(self.ruta))
        except Exception:
            d = {}
        d.pop(self.clave, None)
        d[self.clave] = round(self.piso_min, 2)
        tmp = self.ruta + ".tmp"
        json.dump(dict(list(d.items())[-200:]), open(tmp, "w"))
        os.replace(tmp, self.ruta)
        self.guardado = self.piso_min

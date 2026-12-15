#!/usr/bin/env python3
"""Copia rápida de una grabación: solo lo que el Analizador usa, para reproducirla más rápido que el tiempo real.

Por qué: la grabación de 15,36 Msps sc16 pide 61 MB/s y el HDD da 48–100 MB/s según la zona del disco; leerla
tardaba 1,2 s por cada segundo de señal (la reproducción iba a ~0,8× del tiempo real). El cálculo sobra (~0,6 s/s).

Qué guarda: la banda que contiene
  - el canal a seguir (banda/EARFCN, ancho del MIB: 25 PRB = 5,76 Msps en la D2C) y
  - el centro de la referencia terrestre (1,92 MHz; la que el motor halla en la original),
con la tasa mínima múltiplo de 0,96 MHz que los cubre (D2C Entel: ~9,6 Msps = 38 MB/s en vez de 61).

Exactitud: se hace con las mismas funciones del motor (filtro.fft_bloque/extraer/a_tiempo), en bloques de 1 s
alineados con los de la original y desplazamientos enteros en Hz. Al leer la copia, el motor obtiene los MISMOS bins
del canal y de la referencia que con la original (solo cambia el redondeo a 16 bits, muy por debajo del ruido).
Lo único que se pierde es la parte del espectro que el motor no mide (se ve más angosta en la cascada).

La copia lleva su .json con `copia_de`, `ruta_original` (para compartir la calibración a dBm) y `ref_earfcn`.
SOLO lee la grabación original; nunca la modifica.

Uso:  copia_rapida.py ORIGINAL.iq [--banda 2 --earfcn 950] [--prb 0] [--ref-earfcn -1] [--carpeta DIR]
Progreso en la salida: líneas «@@P {json}».
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import filtro as FI          # noqa: E402
import referencia as RF      # noqa: E402
from fuentes import FuenteArchivo   # noqa: E402

FS1 = 1.92e6
MARGEN = 0.15e6


def progreso(**d):
    print("@@P " + json.dumps(d, ensure_ascii=False), flush=True)


def detectar(ruta, banda, earfcn, tipo, segundos=10):
    """Referencia terrestre y ancho (PRB) como los halla el motor: corre el motor unos segundos sobre la original."""
    sal = tempfile.mkdtemp(prefix="copia_rapida_")
    cmd = [sys.executable, os.path.join(AQUI, "analizador.py"), "--fuente", "archivo", "--archivo", ruta, "--t0", "0",
           "--dur", str(segundos), "--vel", "0", "--banda", str(banda), "--earfcn", str(earfcn), "--tipo", tipo,
           "--salida", sal]
    ref, prb = None, None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=600).stdout
        for l in out.splitlines():
            m = re.search(r"Referencia terrestre confirmada: EARFCN (\d+)", l)
            if m:
                ref = int(m.group(1))
            m = re.search(r"el MIB dice (\d+) PRB", l)
            if m:
                prb = int(m.group(1))
    finally:
        shutil.rmtree(sal, ignore_errors=True)
    return ref, prb


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("original")
    ap.add_argument("--banda", type=int, default=2)
    ap.add_argument("--earfcn", type=int, default=950)
    ap.add_argument("--tipo", choices=["satelital", "terrestre"], default="satelital")
    ap.add_argument("--prb", type=int, default=0, help="ancho del canal; 0 = el que diga el MIB (si no, 25)")
    ap.add_argument("--ref-earfcn", type=int, default=-1, help="-1 = la que halle el motor; 0 = sin referencia")
    ap.add_argument("--carpeta", default=None, help="dónde escribir la copia (por defecto, junto a la original)")
    a = ap.parse_args()

    src = FuenteArchivo(a.original, vel=0)
    if src.meta.get("copia_de"):
        sys.exit("Esa grabación ya es una copia rápida.")
    fc_ch = RF.earfcn_hz(a.banda, a.earfcn)

    prb, ref = (a.prb or None), (a.ref_earfcn if a.ref_earfcn >= 0 else None)
    if prb is None or ref is None:
        progreso(fase="detectar", pct=0, txt="Buscando la referencia terrestre y el ancho en los primeros 10 s…")
        r_det, p_det = detectar(src.ruta, a.banda, a.earfcn, a.tipo)
        prb = prb or p_det or 25
        if ref is None:
            ref = 0 if a.tipo == "terrestre" else (r_det or 0)
    fsc = RF.TASA_PRB[prb]
    bandas = [(fc_ch - fsc / 2, fc_ch + fsc / 2)]
    if ref:
        fr = RF.earfcn_hz(a.banda, ref)
        bandas.append((fr - FS1 / 2, fr + FS1 / 2))
    lo = min(b[0] for b in bandas) - MARGEN
    hi = max(b[1] for b in bandas) + MARGEN
    fs_out = math.ceil((hi - lo) / 0.96e6) * 0.96e6
    fc_out = src.fc + round((lo + hi) / 2 - src.fc)          # desplazamiento entero en Hz: fase continua
    if fs_out >= src.fs * 0.95:
        sys.exit(f"La copia no ahorraría nada ({fs_out/1e6:g} de {src.fs/1e6:g} Msps).")
    if abs(fc_out - src.fc) + fs_out / 2 > src.fs / 2:
        sys.exit("La banda pedida no cabe en la grabación original.")

    carpeta = os.path.expanduser(a.carpeta) if a.carpeta else os.path.dirname(src.ruta)
    base = os.path.basename(src.ruta)
    base = re.sub(r"[\d.]+Msps", f"{fs_out/1e6:g}Msps", base)
    base = re.sub(r"_[\d.]+MHz_", f"_{fc_out/1e6:.3f}MHz_", base)
    destino = os.path.join(carpeta, "rapida_" + os.path.splitext(base)[0] + ".iq")
    n_seg = int(src.duracion)
    m_out = int(round(fs_out))
    bytes_total = n_seg * m_out * 4
    libre = shutil.disk_usage(carpeta).free
    if libre < bytes_total + 1e9:
        sys.exit(f"No hay espacio: la copia ocupa {bytes_total/1e9:.1f} GB y quedan {libre/1e9:.1f} GB libres.")

    meta = dict(archivo_iq=os.path.basename(destino), copia_de=os.path.basename(src.ruta), ruta_original=src.ruta,
                banda=a.banda, earfcn_canal=a.earfcn, prb=prb, ref_earfcn=ref or 0, tipo=a.tipo,
                frecuencia_central_hz=float(fc_out), frecuencia_real_hz=float(fc_out),
                rango_cubierto_mhz=[(fc_out - fs_out / 2) / 1e6, (fc_out + fs_out / 2) / 1e6],
                tasa_muestreo_sps=float(fs_out), formato="sc16", formato_descripcion="int16 I,Q intercalados, little-endian",
                hora_inicio_utc=src.meta.get("hora_inicio_utc"), duracion_real_s=float(n_seg),
                mb_s=round(fs_out * 4 / 1e6, 1), mb_s_original=round(src.mb_s, 1),
                ganancia_db=src.meta.get("ganancia_db"), creado_utc=datetime.now(timezone.utc).isoformat())
    progreso(fase="copiar", pct=0, txt=f"Copia de {fs_out/1e6:g} Msps ({meta['mb_s']:.0f} MB/s en vez de "
             f"{meta['mb_s_original']:.0f}); referencia EARFCN {ref or 'ninguna'}; {bytes_total/1e9:.1f} GB",
             destino=destino)
    tmp = destino + ".parcial"
    t0 = time.time()
    recortes = 0
    try:
        with open(tmp, "wb") as f:
            for i in range(n_seg):
                x = src._leer(i * int(round(src.fs)), int(round(src.fs)))
                X = FI.fft_bloque(x)
                del x
                y = FI.a_tiempo(FI.extraer(X, src.fs, src.fc, fc_out, fs_out))
                del X
                v = y.view(np.float32) * np.float32(32768.0)
                recortes += int(np.count_nonzero(np.abs(v) > 32767))
                np.clip(np.rint(v), -32768, 32767).astype("<i2").tofile(f)
                el = time.time() - t0
                progreso(fase="copiar", pct=round(100 * (i + 1) / n_seg, 1), seg=i + 1, de=n_seg,
                         resta_s=round(el / (i + 1) * (n_seg - i - 1)))
        os.replace(tmp, destino)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    meta["muestras_recortadas"] = recortes
    with open(os.path.splitext(destino)[0] + ".json", "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    progreso(fase="fin", pct=100, destino=destino, s=round(time.time() - t0), recortadas=recortes,
             txt=f"Lista: {os.path.basename(destino)} ({bytes_total/1e9:.1f} GB, {meta['mb_s']:.0f} MB/s)")


if __name__ == "__main__":
    main()

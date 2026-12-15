#!/usr/bin/env python3
"""Analizador D2C Starlink: sigue UN EARFCN y decodifica las celdas que van pasando. Pensado para la portadora satelital
(Starlink D2C, B2 EARFCN 950, 25 PRB), pero sirve para cualquier celda LTE FDD (--tipo terrestre): banda,
EARFCN y PRB se eligen.

Cada bloque de 1 s:
  1. una FFT: se sacan el canal (tasa segun PRB: 25 PRB = 5.76 Msps) y la celda terrestre de referencia
     (1.92 Msps), y una cascada de todo lo recibido (4 filas por segundo);
  2. filtro adaptativo: se borra donde otra portadora pisa el canal (sin corte fijo);
  3. todas las celdas presentes (pueden ser varias a la vez: haces y satelites distintos): PSS -> lazo,
     SSS -> PCI, CFO absoluto, temporizacion; cada 5 s se buscan celdas nuevas;
  4. medidas: RSRP, RSSI (dBm), RSRQ, SNR (dB), Doppler residual y su ritmo, deriva del retardo; corregidos con
     la referencia terrestre (referencia.py: automatica, fija y sincronizada: su CFO y deriva = error del receptor);
  5. cada PCI -> MIB + SIB1 (PLMN, TAC, ECI = eNB/satelite + celda local; el haz es el PCI) con mib_sib (srsRAN_4G), cada 30 s.
La posicion de los satelites ya no se estima aqui: la calcula la app con los elementos orbitales oficiales (CelesTrak,
app/constelacion.py), y con ellos identifica que satelite DTC es cada eNB.
SOLO ESCUCHA. Salida: lineas '@@S {estado}', '@@E {evento}', '@@L texto'; CSV por sesion.
"""
import argparse
import collections
import csv
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
import filtro as FI      # noqa: E402
import fuentes as FU     # noqa: E402
import medidas as ME     # noqa: E402
import referencia as RF  # noqa: E402
from referencia import earfcn_hz  # noqa: E402

DECODIFICADOR = os.path.join(RAIZ, "entorno", "mib_sib")     # llama directamente a las librerías de srsRAN_4G
TMP = "/dev/shm" if os.path.isdir("/dev/shm") else "/tmp"
CALIBRACION = os.path.join(RAIZ, "estado", "calibracion.json")   # piso minimo por grabacion (dBFS por RE)
FS1 = ME.FS

_parar = False


_SALIDA = threading.Lock()   # varios hilos (decodificadores en paralelo) escriben líneas: que no se mezclen


def emitir(tipo, obj):
    linea = f"@@{tipo} " + (obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)) + "\n"
    with _SALIDA:
        sys.stdout.write(linea)
        sys.stdout.flush()


def log(txt):
    emitir("L", f"{datetime.now():%H:%M:%S}  {txt}")


def r1(v, n=1):
    return None if v is None else round(float(v), n)


class DecodificadorSIB:
    """MIB+SIB1 de una celda en segundo plano (no frena el seguimiento), una a la vez.

    1. MIB en el centro del canal (1.92 Msps, «mib_sib mib»): da los puertos de antena, el PRB y el
       PHICH reales. Hace falta porque «mib_sib sib1» arranca suponiendo --puertos: la D2C tiene 1 antena, una
       terrestre suele tener 2 o 4, y con un numero equivocado el PBCH no decodifica.
    2. SIB1 con «mib_sib sib1» (combinacion, CFI forzado, busqueda a ciegas del DCI) y esos puertos.
    Con la senal satelital muy debil el paso 1 puede no ver el MIB: entonces se usa 1 antena (satelital) o se
    prueban 4, 2 y 1 en intentos sucesivos (terrestre).
    Con PRB automatico (prb None) solo se lee el MIB, en el centro: el paso 1 y, si no lo ve, «sib1» con 6 PRB y el PCI
    y CFO del lazo (mas sensible). El MIB dice el ancho; el bucle principal pasa a ese ancho y vuelve a pedir el SIB1."""

    MAX_PAR = 3        # decodificaciones a la vez (cada una es un proceso de un hilo; un SIB1 tarda 6-15 s de reloj)

    def __init__(self, prb, tipo):
        self.prb = prb
        self.tipo = tipo
        self.en_curso = set()   # PCI que se están decodificando ahora
        self.res = {}     # pci -> dict
        self.fallos = {}  # pci -> intentos seguidos sin MIB
        self.puertos = {}  # pci -> puertos de antena (del MIB)

    def _mib(self, ruta192, pci):
        r = subprocess.run([DECODIFICADOR, "mib", "--archivo", ruta192], capture_output=True, text=True, timeout=60)
        for l in r.stdout.splitlines():
            if l.startswith("RESULTADO "):
                d = json.loads(l[10:])
                if d.get("pci") == pci and d.get("mib_ok"):
                    return d
        return None

    @property
    def ocupado(self):
        return len(self.en_curso) >= self.MAX_PAR

    @property
    def trabajando(self):
        return bool(self.en_curso)

    def lanzar(self, pci, cfo, muestras, muestras192, t_sig=None):
        if self.ocupado or pci in self.en_curso or not os.path.exists(DECODIFICADOR):
            return False
        self.en_curso.add(pci)
        prb = self.prb
        ruta = os.path.join(TMP, f"analizador_d2c_{os.getpid()}_{pci}.cf32")
        ruta192 = os.path.join(TMP, f"analizador_d2c_{os.getpid()}_{pci}_192.cf32")
        muestras192.astype(np.complex64).tofile(ruta192)
        if prb:
            muestras.astype(np.complex64).tofile(ruta)

        def tarea():
            res = None
            try:
                m = self._mib(ruta192, pci)
                if m:
                    self.puertos[pci] = m["ports"]
                if pci in self.puertos:
                    t = self.puertos[pci]
                elif self.tipo == "satelital":
                    t = 1
                else:
                    t = (4, 2, 1)[self.fallos.get(pci, 0) % 3]
                if prb:
                    cmd = [DECODIFICADOR, "sib1", "--archivo", ruta, "--pci", str(pci), "--prb", str(prb), "--puertos", str(t),
                           "--cfo", str(int(round(cfo))), "--intentos", "80", "--sub-si", "1", "--max-l", "10"]
                else:                                   # solo el MIB, en el centro (6 PRB), sin busqueda a ciegas
                    cmd = [DECODIFICADOR, "sib1", "--archivo", ruta192, "--pci", str(pci), "--prb", "6", "--puertos", str(t),
                           "--cfo", str(int(round(cfo))), "--intentos", "3", "--sub-si", "1", "--max-l", "1",
                           "--sin-ciegas"]
                r = (subprocess.run(cmd, capture_output=True, text=True, timeout=120) if (prb or not m)
                     else None)
                if r is None:                           # el paso 1 ya dio el MIB
                    res = dict(fase="mib", pci=pci, mib_ok=True, sib1_ok=False)
                mib = {}
                for l in (r.stdout.splitlines() if r else []):
                    if l.startswith("RESULTADO "):
                        res = json.loads(l[10:])
                    elif l.startswith("DIAG MIB ok:"):    # «DIAG MIB ok: prb=25 puertos=1 phich_len=norm phich_res=1 sfn=...»
                        mib = dict(kv.split("=", 1) for kv in l[12:].split() if "=" in kv)
                if res is not None:
                    if mib.get("prb", "").isdigit():
                        res["mib_prb"] = int(mib["prb"])
                        res["puertos"] = int(mib["puertos"]) if mib.get("puertos", "").isdigit() else None
                    elif m:                                # el paso 2 no vio el MIB pero el paso 1 si
                        res.update(mib_prb=m["prb"], puertos=m["ports"])
                    if res.get("puertos"):
                        self.puertos[pci] = res["puertos"]
                    res["trama"] = trama(m, mib, res)
            except Exception as e:
                log(f"decodificador: {e}")
            finally:
                for f in (ruta, ruta192):
                    try:
                        os.remove(f)
                    except OSError:
                        pass
            if res:
                res["t_utc"] = datetime.now(timezone.utc).isoformat()
                res["t_sig"] = t_sig          # instante de la SEÑAL decodificada (para no heredar el eNB de otro haz)
                if "eci" in res:
                    res["enb"], res["celda"] = res["eci"] >> 8, res["eci"] & 0xFF
                viejo = self.res.get(pci)
                self.fallos[pci] = 0 if (res.get("mib_ok") or res.get("mib_prb")) else self.fallos.get(pci, 0) + 1
                if viejo and viejo.get("sib1_ok") and res.get("sib1_ok") and viejo.get("tac") != res.get("tac"):
                    log(f"PCI {pci}: el TAC cambió {viejo.get('tac')} → {res.get('tac')}")
                    emitir("E", dict(tipo="tac", pci=pci, antes=viejo.get("tac"), ahora=res.get("tac"), t_utc=res["t_utc"]))
                if res.get("sib1_ok") or not (viejo and viejo.get("sib1_ok")):
                    self.res[pci] = res
                ok = "SIB1 OK" if res.get("sib1_ok") else ("solo MIB" if res.get("mib_ok") or res.get("mib_prb") else "sin MIB")
                plmn = ",".join(f"{p['mcc']}-{p['mnc']}" for p in res.get("plmn", []))
                extra = f" PLMN {plmn} TAC {res.get('tac')} eNB {res.get('enb')} celda {res.get('celda')}" if plmn else ""
                bw = (f" · MIB: {res['mib_prb']} PRB, {res.get('puertos')} antena(s)" if res.get("mib_prb") else "")
                log(f"PCI {pci}: {ok}{extra}{bw}")
                if self.prb and res.get("mib_prb") and res["mib_prb"] != self.prb:
                    log(f"Aviso: el MIB del PCI {pci} dice {res['mib_prb']} PRB y se está extrayendo {self.prb} PRB: "
                        f"cambia el ancho de banda a {RF.BW_PRB.get(res['mib_prb'], '?')} MHz para decodificar el SIB1.")
                emitir("E", dict(tipo="sib1", pci=pci, res=res))
            self.en_curso.discard(pci)

        threading.Thread(target=tarea, daemon=True).start()
        return True


PHICH_NG = {0: "1/6", 1: "1/2", 2: "1", 3: "2"}


def trama(m, mib, res):
    """Estructura de trama de la celda, con lo que de verdad se decodificó (MIB del paso 1, «DIAG MIB» del paso 2 y
    SIB1). Lo fijo de LTE FDD (10 subtramas de 1 ms, PSS/SSS en las subtramas 0 y 5, PBCH en la 0, SIB1 en la 5 de
    las tramas pares) lo dibuja la app; aquí van los parámetros medidos."""
    t = {}
    if m:
        t.update(cp=m.get("cp"), sfn=m.get("sfn"), phich_ng=m.get("phich") or None, prb=m.get("prb"), puertos=m.get("ports"))
    if mib:
        if mib.get("phich_len"):
            t["phich_len"] = mib["phich_len"]
        if str(mib.get("phich_res", "")).lstrip("-").isdigit():
            t["phich_ng"] = PHICH_NG.get(int(mib["phich_res"]), mib["phich_res"])
        if str(mib.get("sfn", "")).isdigit():
            t["sfn"] = int(mib["sfn"])
        if str(mib.get("prb", "")).isdigit():
            t["prb"] = int(mib["prb"])
        if str(mib.get("puertos", "")).isdigit():
            t["puertos"] = int(mib["puertos"])
    via = res.get("via") or ""
    if "cfi=" in via:                       # «ciegas(cfi=3,loc,L=6,ini=0,mcs=5,nprb1a=2)»: cómo se halló el SIB1
        kv = dict(x.split("=", 1) for x in via[via.find("(") + 1:via.rfind(")")].split(",") if "=" in x)
        t.update(cfi=int(kv["cfi"]) if kv.get("cfi", "").isdigit() else None, dci_L=kv.get("L"), sib1_mcs=kv.get("mcs"),
                 sib1_nprb=kv.get("nprb1a"), busqueda="ciegas" if via.startswith("ciegas") else via.split("(")[0])
    for k in ("si_win_ms", "si_tag", "sched", "q_rx_lev_min_dbm", "p_max", "freq_band", "cell_barred", "intra_freq_resel",
              "si_tipos", "sib2_ok"):
        if res.get(k) not in (None, ""):
            t[k] = res[k]
    return {k: v for k, v in t.items() if v is not None}


def vigente(res, celda):
    """¿El MIB/SIB1 guardado para este PCI es de ESTA celda (tramo continuo)? Un PCI que desaparece y vuelve puede
    ser otro haz de otro satélite: su eNB/TAC no se heredan."""
    t = res.get("t_sig")
    return t is None or t >= celda.desde.timestamp() - 1.0


def main():
    ap = argparse.ArgumentParser(description="Analizador de una portadora LTE, satelital D2C o terrestre (solo escucha)")
    ap.add_argument("--fuente", choices=["archivo", "usrp"], default="archivo")
    ap.add_argument("--archivo", default="")
    ap.add_argument("--t0", type=float, default=0.0, help="segundo de inicio en la grabacion")
    ap.add_argument("--dur", type=float, default=None, help="segundos a procesar (grabacion)")
    ap.add_argument("--vel", type=float, default=1.0, help="ritmo (1 = tiempo real, 0 = lo mas rapido posible)")
    ap.add_argument("--banda", type=int, default=2)
    ap.add_argument("--earfcn", type=int, default=950)
    ap.add_argument("--prb", type=int, default=0,
                    help="ancho de banda: 6, 15, 25, 50, 75 o 100 PRB; 0 = automatico (lo dice el MIB de la celda)")
    ap.add_argument("--tipo", choices=["satelital", "terrestre"], default="satelital",
                    help="terrestre: sin referencia ni marca de espurias (la celda esta quieta)")
    ap.add_argument("--filtro", choices=["auto", "no"], default="auto",
                    help="auto: borra donde otra portadora mas fuerte pisa el canal; no: no borra nada")
    ap.add_argument("--ref-earfcn", type=int, default=-1,
                    help="celda terrestre de referencia: -1 = automatica (la busca sola), 0 = ninguna, N = EARFCN fijo")
    ap.add_argument("--nf-db", type=float, default=5.0, help="figura de ruido del receptor (calibracion a dBm por ruido termico)")
    ap.add_argument("--cal-db", type=float, default=None, help="calibracion manual dBFS -> dBm (anula la del ruido termico)")
    ap.add_argument("--usrp-args", default="type=x300,addr=192.168.10.2")
    ap.add_argument("--ganancia", type=float, default=30.0)
    ap.add_argument("--antena", default="RX2")
    ap.add_argument("--subdev", default="")
    ap.add_argument("--umbral-db", type=float, default=8.0, help="dB sobre el nivel tipico para borrar una subbanda")
    ap.add_argument("--psr-min", type=float, default=7.0, help="PSR minima para aceptar una celda nueva")
    ap.add_argument("--max-celdas", type=int, default=6)
    ap.add_argument("--salida", default=os.path.join(RAIZ, "registros"))
    ap.add_argument("--sin-orbita", action="store_true", help="obsoleto (ya no se estima la orbita en el motor)")
    a = ap.parse_args()

    def _stop(*_):
        global _parar
        _parar = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    canal = RF.revisar_canal(a.banda, a.earfcn, a.prb or 6)
    if not canal["ok"]:
        log(canal["error"])
        emitir("E", dict(tipo="fin", error="canal", detalle=canal["error"]))
        raise SystemExit(2)
    fc = earfcn_hz(a.banda, a.earfcn)
    # Canal actual. Con PRB automatico se empieza con el centro (6 PRB = 1.92 Msps: PSS/SSS/MIB) y, cuando el MIB de
    # una celda dice el ancho real, se pasa a ese (lo leen las dos etapas en cada bloque; "ver" cambia al cambiar).
    CH = dict(auto=a.prb == 0, fijo=a.prb != 0, ver=0)

    def poner_prb(prb):
        CH.update(prb=prb, fsc=RF.TASA_PRB[prb], ancho=prb * 180e3, ver=CH["ver"] + 1)
    # ancho automático: una celda satelital D2C empieza ya en 25 PRB (5 MHz, lo que usa Starlink): el filtro adaptativo
    # aprende desde el segundo 0 y el primer SIB1 no espera al cambio de ancho. Si el MIB dice otro ancho, se cambia.
    # Una terrestre empieza con los 6 PRB centrales (su ancho puede ser cualquiera).
    poner_prb(a.prb or (25 if a.tipo == "satelital" else 6))
    modo_ref = "auto" if a.ref_earfcn < 0 else ("no" if a.ref_earfcn == 0 else "fijo")
    fref = earfcn_hz(a.banda, a.ref_earfcn) if modo_ref == "fijo" else None
    if a.fuente == "archivo":
        src = FU.FuenteArchivo(a.archivo, t0=a.t0, vel=a.vel, dur=a.dur)
        if src.meta.get("copia_de"):
            # copia rápida (copia_rapida.py): trae solo el canal y el centro de la referencia; la referencia que se
            # halló en la grabación original va en su .json (la búsqueda automática no la vería entera)
            if a.ref_earfcn < 0 and src.meta.get("ref_earfcn"):
                a.ref_earfcn = int(src.meta["ref_earfcn"])
                modo_ref, fref = "fijo", earfcn_hz(a.banda, a.ref_earfcn)
            log(f"Copia rápida de {src.meta['copia_de']} ({src.fs/1e6:g} Msps, {src.mb_s:.0f} MB/s en vez de "
                f"{src.meta.get('mb_s_original', 0):.0f}); referencia terrestre: "
                + (f"EARFCN {a.ref_earfcn}" if a.ref_earfcn > 0 else "ninguna") + ".")
        if not src.cubre(fc, 1.08e6):
            msg = (f"La grabación ({src.fc/1e6:.2f} MHz ± {src.fs/2e6:.2f}) no contiene EARFCN {a.earfcn} = "
                   f"{fc/1e6:.1f} MHz")
            log(msg)
            emitir("E", dict(tipo="fin", error="canal", detalle=msg))
            raise SystemExit(2)
        if CH["fijo"] and not src.cubre(fc, CH["ancho"]):
            log(f"Aviso: la grabación corta parte del canal de {RF.BW_PRB[a.prb]:g} MHz (lo que falta queda en cero); "
                "el centro (PSS/SSS/MIB) está completo.")
    else:
        lo, hi = fc - CH["fsc"] / 2, fc + CH["fsc"] / 2
        if CH["auto"]:               # ancho aun desconocido: 15.36 Msps cubren hasta 10 MHz (mas ancho: bordes en cero)
            lo, hi = min(lo, fc - 6.9e6), max(hi, fc + 6.9e6)
        if fref:
            lo, hi = min(lo, fref - FS1 / 2), max(hi, fref + FS1 / 2)
        elif modo_ref == "auto":     # 15.36 Msps centrados en el canal: +-6.9 MHz para encontrar una terrestre
            lo, hi = min(lo, fc - 6.9e6), max(hi, fc + 6.9e6)
        try:
            try:
                src = FU.FuenteUSRP(a.usrp_args, lo, hi, a.ganancia, a.antena, a.subdev)
            except ValueError as e:
                log(f"{e}")
                modo_ref, fref = "no", None
                src = FU.FuenteUSRP(a.usrp_args, fc - CH["fsc"] / 2, fc + CH["fsc"] / 2, a.ganancia, a.antena, a.subdev)
        except ImportError as e:
            log(f"No se pudo cargar UHD (módulo python «uhd»): {e}")
            emitir("E", dict(tipo="fin", error="uhd"))
            raise SystemExit(2)
        except RuntimeError as e:
            log(f"No se pudo abrir el X300 ({a.usrp_args}): {e}. ¿Encendido, cable y NIC en 192.168.10.1/24? "
                "La pestaña «USRP» lo comprueba y, si la FPGA es de otra versión de UHD, la actualiza.")
            emitir("E", dict(tipo="fin", error="usrp"))
            raise SystemExit(2)
    if fref and not src.cubre(fref, FS1):
        log(f"La referencia EARFCN {a.ref_earfcn} no está en lo recibido: se buscará otra automáticamente.")
        modo_ref, fref = "auto", None
    ref = RF.Referencia(modo_ref, a.banda, fc, src.cubre, log, emitir, earfcn=a.ref_earfcn if fref else None)
    # el piso se guarda por RE (no depende del PRB); por EARFCN y por tipo (la terrestre lo mide en otro sitio)
    ruta_cal = (src.meta.get("ruta_original") if a.fuente == "archivo" and src.meta.get("ruta_original") else a.archivo)
    clave_cal = (os.path.realpath(os.path.expanduser(ruta_cal)) + (f"#e{a.earfcn}" if a.earfcn != 950 else "")
                 + ("#t" if a.tipo == "terrestre" else "") if a.fuente == "archivo" else None)
    cal = RF.Calibracion(a.nf_db, a.cal_db, CALIBRACION, clave_cal, CH["fsc"])

    os.makedirs(a.salida, exist_ok=True)
    sesion = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_csv = os.path.join(a.salida, f"analizador_{sesion}_b{a.banda}_e{a.earfcn}.csv")
    fcsv = open(ruta_csv, "w", newline="")
    w = csv.writer(fcsv)
    campos = ["t_utc", "pci", "enb", "celda", "tac", "cfo_hz", "cfo_corr_hz", "doppler_rate_hz_s", "tau_corr_us",
              "deriva_corr_us_s", "psr", "snr_db", "rsrp_dbm", "rssi_dbm", "rsrq_db", "rsrp_dbfs", "rssi_dbfs",
              "cal_db", "ref_earfcn", "ref_cfo_hz", "ref_deriva_us_s", "cortes_mhz"]
    w.writerow(campos)
    log(f"Fuente: {src.desc}. Banda {a.banda} EARFCN {a.earfcn} = {fc/1e6:.3f} MHz (subida {canal['f_ul_mhz']} MHz), "
        + (f"{a.prb} PRB ({RF.BW_PRB[a.prb]:g} MHz)" if a.prb else "ancho automático (del MIB)") + f", celda {a.tipo}"
        + (f"; referencia EARFCN {ref.n} = {ref.f/1e6:.3f} MHz" if ref.f else
           ("; referencia terrestre: automática" if ref.modo == "auto" else "; sin referencia terrestre"))
        + f". Registro: {ruta_csv}")
    emitir("E", dict(tipo="inicio", fc_mhz=fc / 1e6, banda=a.banda, earfcn=a.earfcn, prb=a.prb or None, fuente=src.desc,
                     bw_mhz=RF.BW_PRB[a.prb] if a.prb else None, prb_auto=CH["auto"], ul_mhz=canal["f_ul_mhz"],
                     celda=a.tipo,
                     span_mhz=[(src.fc - src.fs / 2) / 1e6, (src.fc + src.fs / 2) / 1e6],
                     ref_mhz=ref.f / 1e6 if ref.f else None, csv=ruta_csv, duracion=src.duracion,
                     inicio_utc=getattr(src, "inicio", datetime.now(timezone.utc)).isoformat()))

    # el filtro solo tiene sentido para una celda debil pisada por otra mas fuerte (la D2C); en una terrestre fuerte
    # borraria trozos de la propia celda
    filtro_activo = a.filtro == "auto" and a.tipo == "satelital"
    dec = DecodificadorSIB(a.prb or None, a.tipo)
    celdas = []
    ultimos = collections.deque(maxlen=3)        # espectro de los ultimos 3 s del canal limpio (para el SIB1)
    pedir_sib = {}
    t_inicio = None
    def preprocesar():
        """Etapa 1 (en otro hilo): leer, una FFT, extraer bandas, filtro adaptativo, potencia del canal.
        Asi el bloque siguiente se prepara mientras se siguen las celdas del actual."""
        try:
            _etapa1()
        except Exception as e:                 # p. ej. el X300 se desconecto: terminar ordenadamente
            log(f"Error leyendo la fuente: {e}")
        finally:
            cola.put(None)

    def _reducir(v, n):
        v = np.asarray(v)
        if len(v) <= n:
            return v
        k = len(v) // n
        return v[: k * n].reshape(n, k).max(axis=1)

    def _etapa1():
        mascara = filt = None
        ver = -1
        for x, fs, fcx, t_blk in src.bloques(parar=lambda: _parar):
            t1 = time.time()
            if ver != CH["ver"]:                       # PRB nuevo (automatico): filtro y mascara para ese ancho
                ver, fsc, prb = CH["ver"], CH["fsc"], CH["prb"]
                filt = FI.FiltroAdaptativo(fsc, prb * 90e3, umbral_db=a.umbral_db, activo=filtro_activo)
                mascara = None
            filas = FI.espectrograma(x, fs)
            piso_ancho = FI.piso_re_dbfs(filas, fs)
            # cascada para la pantalla: 256 columnas como mucho (máximo de cada grupo, no se pierde una portadora
            # estrecha); es solo para ver, las medidas usan la señal completa
            cascada = [np.round(_reducir(v, 256)).astype(int).tolist() for v in filas]
            X = FI.fft_bloque(x)
            del x
            Y5 = FI.extraer(X, fs, fcx, fc, fsc, parcial=True)
            f_r = ref.f
            try:
                Yr = FI.extraer(X, fs, fcx, f_r, FS1) if f_r else None
            except ValueError:
                Yr = None
            psd_ancho = RF.psd_ancha(X, fs, fcx) if ref.quiere_psd else None   # para buscar una referencia
            casc = dict(f_mhz=[(fcx - fs / 2) / 1e6, (fcx + fs / 2) / 1e6], filas=cascada)
            del X
            cortes = filt.actualizar(Y5)
            Y5 = filt.aplicar(Y5)
            # potencia del canal en la parte NO borrada, extrapolada a las 12*N_RB subportadoras;
            # escala = la del RSRP (FFT de 128 normalizada): 128 * potencia
            if mascara is None or len(mascara) != len(Y5):
                mascara = np.abs(FI._k(len(Y5)) * (fsc / len(Y5))) <= prb * 90e3
            Yc = Y5[mascara]
            pb = np.abs(Yc[Yc != 0]) ** 2
            pdb = float(10 * np.log10(128 * pb.mean() / len(Y5) ** 2 * prb * 180e3 + 1e-30)) if len(pb) else None
            del Yc, pb
            y192 = FI.centro_192(Y5, fsc)
            yr = FI.a_tiempo(Yr) if Yr is not None else None
            cola.put((t_blk, Y5, y192, (yr, f_r), cortes, pdb, filt.resumen(), time.time() - t1, psd_ancho,
                      dict(casc, lectura_s=round(src.t_lectura, 2), piso_ancho=piso_ancho, fsc=fsc, prb=prb, ver=ver)))

    cola = queue.Queue(maxsize=2)
    reloj = collections.deque(maxlen=11)         # (t de la senal, t de pared): ritmo frente al tiempo real
    threading.Thread(target=preprocesar, daemon=True).start()
    while True:
        item = cola.get()
        if item is None:
            break
        t_blk, Y5, y192, (yr, f_yr), cortes, p_canal_db, espectro, t_etapa1, psd_ancho, casc = item
        t_proc = time.time()
        reloj.append((t_blk.timestamp(), t_proc))
        if t_inicio is None:
            t_inicio = t_blk
        k_bloque = int(round((t_blk - t_inicio).total_seconds()))
        n192 = k_bloque * int(FS1)
        ultimos.append((k_bloque, Y5, casc["ver"]))   # espectro; se pasa al tiempo solo si hay que decodificar
        fsc_blk, prb_blk = casc["fsc"], casc["prb"]
        del Y5

        # ---- referencia terrestre: error de frecuencia y de reloj del receptor ----
        ref.paso(yr, f_yr, n192, t_blk, psd_ancho)
        ref_cfo, ref_der, escala = ref.cfo, ref.deriva, ref.escala()

        # ---- celdas D2C ----
        for c in celdas:
            c.ult = {}
            meds = [v for v in c.lazo.procesar(y192, n192) if v["ok"]]
            pos = c.lazo.posiciones(n192, len(y192))
            # SSS (PCI + CFO absoluto): cada segundo hasta fijar PCI y alias; despues cada 3 s
            fijo = c.pci is not None and c.lazo.alias_ok and len(c.votos) >= 3 and len(set(c.votos)) == 1
            if len(pos) >= 8 and meds and (not fijo or k_bloque % 3 == c.id % 3):
                pci, conf, dif = c.lazo.identificar(y192, n192, pos, desvio=1 if fijo else 2)
                if conf > 1.3:
                    c.votos.append(pci)
                    c.lazo.corregir_alias(dif)
                if len(c.votos) >= 2 and c.votos[-1] == c.votos[-2] and c.votos[-1] != c.pci:
                    anterior, c.pci = c.pci, c.votos[-1]
                    log(f"Celda #{c.id}: PCI {c.pci}" + (f" (antes {anterior})" if anterior else "")
                        + f", CFO {c.lazo.cfo:.0f} Hz")
                    emitir("E", dict(tipo="haz", id=c.id, pci=c.pci, anterior=anterior, t_utc=t_blk.isoformat(),
                                     cfo_hz=c.lazo.cfo))
            if not meds:
                continue
            tau = c.tau_us()
            c.hist.append((t_blk.timestamp(), c.lazo.cfo, tau))
            rsrp = float(np.mean([v["rsrp_dbfs"] for v in meds]))

            # RSSI (36.214): potencia total en las 12*N_RB subportadoras (misma escala que RSRP por RE)
            rssi = p_canal_db
            u = dict(id=c.id, pci=c.pci, nid2=c.lazo.nid2, cfo_hz=r1(c.lazo.cfo), alias_ok=c.lazo.alias_ok,
                     t_utc=t_blk.isoformat(), seg=k_bloque,
                     psr=r1(np.mean([v["psr"] for v in meds])), snr_db=r1(np.mean([v["snr_db"] for v in meds])),
                     rsrp_dbfs=r1(rsrp), rssi_dbfs=r1(rssi),
                     rsrq_db=r1(10 * np.log10(prb_blk * 10 ** (rsrp / 10) / 10 ** (rssi / 10))),
                     desde=c.desde.isoformat())
            if ref_cfo is not None:
                u["cfo_corr_hz"] = r1(c.lazo.cfo - ref_cfo * escala)
            hh = np.array(c.hist)[-15:]
            if len(hh) >= 4:
                tt = hh[:, 0] - hh[0, 0]
                u["doppler_rate_hz_s"] = r1(np.polyfit(tt, hh[:, 1], 1)[0])
                der = float(np.polyfit(tt, hh[:, 2], 1)[0])
                u["deriva_us_s"] = r1(der, 3)
                if ref_der is not None:
                    u["deriva_corr_us_s"] = r1(der - ref_der, 3)
            if ref_der is not None:
                u["tau_corr_us"] = r1(tau - ref_der * (t_blk.timestamp() - ref.t0()), 3)
            s = dec.res.get(c.pci) if c.pci is not None else None
            if s and not vigente(s, c):
                s = None              # SIB1 de un tramo anterior de este PCI: el PCI se reutiliza en otros haces/satélites
            if s:
                u.update(enb=s.get("enb"), celda=s.get("celda"), tac=s.get("tac"), eci=s.get("eci"),
                         mib_prb=s.get("mib_prb"), puertos=s.get("puertos"),
                         plmn=",".join(f"{p['mcc']}-{p['mnc']}" for p in s.get("plmn", [])) or None)
            c.ult = u
            u["fallos_mib"] = dec.fallos.get(c.pci, 0) if c.pci is not None else 0
            estatica = abs(u.get("deriva_corr_us_s") or 0) < 0.15 and abs(u.get("doppler_rate_hz_s") or 0) < 10
            u["espuria"] = (a.tipo == "satelital" and u["fallos_mib"] >= 2 and not (s and (s.get("mib_ok") or s.get("mib_prb")))
                            and estatica)
        # ---- dBFS -> dBm (ver referencia.Calibracion) ----
        # satelital: piso dentro del canal (la D2C esta al nivel del ruido); terrestre: el canal esta lleno por la
        # propia celda, asi que el piso sale de las partes vacias de todo lo recibido
        if a.tipo == "terrestre":
            cal.actualizar_re(casc.get("piso_ancho"))
        else:
            cal.actualizar(espectro.get("ref_db") if espectro else None)
        cal_db = cal.cal_db
        if k_bloque % 30 == 29:
            cal.guardar()
        for c in celdas:
            # terrestre: la SNR por PSS no vale (alrededor de la PSS hay datos de la misma celda, no ruido):
            # SNR = RSRP - ruido por RE del espectro
            if c.ult and a.tipo == "terrestre" and cal.piso_min is not None and c.ult.get("rsrp_dbfs") is not None:
                c.ult["snr_db"] = r1(c.ult["rsrp_dbfs"] - cal.piso_min)
            if c.ult and cal_db is not None:
                c.ult["rsrp_dbm"] = r1(c.ult["rsrp_dbfs"] + cal_db)
                c.ult["rssi_dbm"] = r1(c.ult["rssi_dbfs"] + cal_db) if c.ult.get("rssi_dbfs") is not None else None
        # MIB/SIB1: un haz a la vez; cada PCI se repite cada 30 s (el TAC puede cambiar), los que fallan
        # el MIB cada 20 s y los que ya fallaron 2 veces (¿espurias?) cada 2 min
        # (solo con 3 s seguidos: en vivo se puede haber descartado un bloque)
        if (len(ultimos) == ultimos.maxlen and ultimos[-1][0] - ultimos[0][0] == 2
                and len({v for *_, v in ultimos}) == 1):
            ahora = t_blk.timestamp()
            pend = []
            for c in celdas:
                if c.pci is None or not c.ult or c.pci in dec.en_curso:
                    continue
                r = dec.res.get(c.pci, {})
                if not vigente(r, c):
                    r = {}                    # el PCI reapareció: es otro haz (u otro satélite) hasta que su SIB1 diga
                # con SIB1: cada 30 s (el TAC cambia). Sin SIB1 pero con MIB (haz real): en cuanto haya 3 s NUEVOS
                # de señal (los haces duran ~1 min). Sin MIB:
                # 20 s, y 2 min tras 2 fallos (¿espuria?)
                mib_visto = bool(r.get("mib_ok") or r.get("mib_prb")) or c.pci in dec.puertos
                espera = (30 if r.get("sib1_ok") else 4 if mib_visto
                          else (120 if dec.fallos.get(c.pci, 0) >= 2 else 20))
                if not r and pedir_sib.get(c.pci, -1e9) < c.desde.timestamp():
                    espera = 0
                if ahora - pedir_sib.get(c.pci, -1e9) >= espera:
                    # prioridad: primero los haces sin eNB (los que ya tienen SIB1 solo refrescan el TAC)
                    pend.append((1 if r.get("sib1_ok") else 0, pedir_sib.get(c.pci, -1e9), c))
            pend.sort(key=lambda v: v[:2])
            # grabación: si un haz sin eNB espera turno, se espera al decodificador (hasta 20 s de reloj) para que la
            # velocidad de reproducción no le quite decodificaciones. En vivo no se espera (se perderían bloques).
            if pend and pend[0][0] == 0 and dec.ocupado and a.fuente == "archivo":
                t_esp = time.time()
                while dec.ocupado and time.time() - t_esp < 20:
                    time.sleep(0.05)
            todo = y192s = None
            for _, _, c in pend:
                if dec.ocupado:
                    break
                if y192s is None:
                    todo = (np.concatenate([FI.a_tiempo(Y) for _, Y, _ in ultimos]) if dec.prb else None)
                    y192s = np.concatenate([FI.centro_192(Y, fsc_blk) for _, Y, _ in ultimos])
                if dec.lanzar(c.pci, c.lazo.cfo, todo, y192s,
                              t_sig=ahora):         # fin de las 3 s de señal enviadas: la celda estaba ahí
                    pedir_sib[c.pci] = ahora
                    log(f"Decodificando MIB/SIB1 del PCI {c.pci}…")
        # PRB automatico: en cuanto un MIB dice el ancho, se pasa a el (todas las celdas de un EARFCN lo comparten)
        if not CH["fijo"]:
            prbs = [r.get("mib_prb") for r in list(dec.res.values()) if r.get("mib_prb") in RF.TASA_PRB]
            if prbs:
                p = max(set(prbs), key=prbs.count)
                if p != CH["prb"]:                  # otro ancho: filtro y bloques nuevos
                    poner_prb(p)
                    cal.poner_fs(CH["fsc"])
                    ultimos.clear()
                CH["fijo"] = True
                dec.prb = p
                pedir_sib.clear()                   # el SIB1 de todas las celdas, ya con el ancho correcto
                r = RF.revisar_canal(a.banda, a.earfcn, p)
                log(f"Ancho de banda automático: el MIB dice {p} PRB = {RF.BW_PRB[p]:g} MHz. "
                    + ("Paso a ese ancho." if ultimos.maxlen and not ultimos else "Es el que ya se usaba.")
                    + ("" if r["ok"] else f" Aviso: {r['error']}")
                    + (" La grabación corta parte del canal (lo que falta queda en cero)."
                       if a.fuente == "archivo" and not src.cubre(fc, CH["ancho"]) else ""))
                emitir("E", dict(tipo="prb", prb=p, bw_mhz=RF.BW_PRB[p], t_utc=t_blk.isoformat()))
        # quitar perdidas y duplicadas (dos lazos que terminaron en la misma celda)
        for c in celdas:
            if c.lazo.perdido:
                log(f"Celda #{c.id} (PCI {c.pci}) se fue.")
                emitir("E", dict(tipo="perdida", id=c.id, pci=c.pci, t_utc=t_blk.isoformat()))
        celdas = [c for c in celdas if not c.lazo.perdido]
        vistas = []
        for c in sorted(celdas, key=lambda c: -(c.ult.get("psr") or 0)):
            k = c.lazo.pos % ME.MT
            if any(o.lazo.nid2 == c.lazo.nid2 and min(abs(k - o.lazo.pos % ME.MT), ME.MT - abs(k - o.lazo.pos % ME.MT)) < 4
                   for o in vistas):
                continue
            # mismo PCI dos veces (un lazo enganchado en un eco o en un alias): queda el de mayor PSR
            if c.pci is not None and len(c.votos) >= 2 and any(o.pci == c.pci for o in vistas):
                continue
            vistas.append(c)
        celdas = vistas
        # buscar celdas nuevas: sin celdas, cada bloque; si no, cada 5 s
        if len(celdas) < a.max_celdas and (not celdas or k_bloque % 5 == 0):
            excl = [(c.lazo.nid2, (c.lazo.pos - n192) % ME.MT) for c in celdas]
            for cd in ME.buscar(y192, psr_min=a.psr_min, excluir=excl)[: a.max_celdas - len(celdas)]:
                c = ME.Celda(cd["nid2"], cd["cfo"], n192 + cd["k0"], cd["psr"], t_blk)
                celdas.append(c)
                log(f"Celda nueva #{c.id}: N_id2 {cd['nid2']}, CFO ~{cd['cfo']:.0f} Hz, PSR {cd['psr']:.1f}")

        # ---- salida ----
        for c in celdas:
            u = c.ult
            if u:
                w.writerow([t_blk.isoformat(), u.get("pci"), u.get("enb"), u.get("celda"), u.get("tac"), u.get("cfo_hz"),
                            u.get("cfo_corr_hz"), u.get("doppler_rate_hz_s"), u.get("tau_corr_us"),
                            u.get("deriva_corr_us_s"), u.get("psr"), u.get("snr_db"), u.get("rsrp_dbm"),
                            u.get("rssi_dbm"), u.get("rsrq_db"), u.get("rsrp_dbfs"), u.get("rssi_dbfs"), r1(cal_db),
                            ref.n, r1(ref_cfo), r1(ref_der, 3),
                            json.dumps([[round(p / 1e6, 3), round(q / 1e6, 3)] for p, q in cortes])])
        fcsv.flush()
        ritmo = None
        if len(reloj) >= 3 and reloj[-1][1] > reloj[0][1]:
            ritmo = round((reloj[-1][0] - reloj[0][0]) / (reloj[-1][1] - reloj[0][1]), 2)
        estado = dict(t_utc=t_blk.isoformat(), seg=k_bloque, celdas=[c.ult for c in celdas if c.ult],
                      cascada=casc, ritmo_x=ritmo,
                      buscando=[dict(id=c.id, nid2=c.lazo.nid2) for c in celdas if not c.ult],
                      ref=ref.estado(), cal=cal.estado(),
                      espectro=espectro, proceso_s=round(max(time.time() - t_proc, t_etapa1), 2),
                      etapas_s=[round(t_etapa1, 2), round(time.time() - t_proc, 2)], lectura_s=casc["lectura_s"],
                      overflows=src.overflows, perdidos=src.perdidos)
        emitir("S", estado)

    for _ in range(90):                         # esperar los MIB/SIB1 en curso
        if not dec.trabajando:
            break
        time.sleep(1)
    fcsv.close()
    cal.guardar()
    src.cerrar()
    emitir("E", dict(tipo="fin", csv=ruta_csv, haces={str(k): v for k, v in dec.res.items()}))
    log("Fin.")


if __name__ == "__main__":
    main()

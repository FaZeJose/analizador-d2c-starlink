#!/usr/bin/env python3
"""Analizador D2C Starlink — aplicación (servidor local 127.0.0.1:8820 + interfaz HTML en app/interfaz.html).

Sigue UN EARFCN (por defecto banda 2 EARFCN 950, Entel/Starlink D2C; también cualquier celda LTE FDD terrestre),
SOLO ESCUCHANDO, desde el X300 en vivo o desde una grabación del Grabador IQ. El motor (../motor/analizador.py) corre como proceso aparte:
si se cierra la ventana sigue trabajando y al volver a abrirla se reengancha.
"""
import argparse
import collections
import glob
import json
import os
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

APP = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(APP)
MOTOR = os.path.join(RAIZ, "motor")
EST = os.path.join(RAIZ, "estado")
LOGS = os.path.join(RAIZ, "logs")
REG = os.path.join(RAIZ, "registros")
CONFIG = os.path.join(RAIZ, "config.json")
OBSERVADOR = os.path.join(EST, "observador.json")
PROCESO = os.path.join(EST, "motor.json")
for d in (EST, LOGS, REG):
    os.makedirs(d, exist_ok=True)

HISTORIAL = os.path.join(EST, "historial_satelites.json")
sys.path.insert(0, MOTOR)
import referencia as RF  # noqa: E402
sys.path.insert(0, APP)
import constelacion as K  # noqa: E402
import usrp as U  # noqa: E402
import acceso as A  # noqa: E402

# Posicion de referencia: UNSA, Area de Ingenierias (Av. Independencia, Arequipa). Aproximada (+-300 m): para la
# geometria de los satelites (cientos de km) basta de sobra.
UNSA = dict(lat=-16.4053, lon=-71.5246, alt=2330.0, fuente="UNSA Arequipa (Área de Ingenierías)")

DEFECTO = {"fuente": "usrp", "carpeta": "~/capturas_iq", "archivo": "", "t0": 0, "vel": 1.0,
           "tipo": "satelital", "filtro": "auto",
           "banda": 2, "earfcn": 950, "ref_earfcn": -1, "prb": 0, "nf_db": 5.0, "cal_db": None,
           "usrp_args": "type=x300,addr=192.168.10.2", "ganancia": 30, "antena": "RX2",
           "umbral_db": 8}


def leer_json(ruta, defecto=None):
    try:
        return json.load(open(ruta))
    except (OSError, ValueError):
        return defecto


def escribir_json_seguro(ruta, datos):
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(K.limpio(datos), f, ensure_ascii=False)
    os.replace(tmp, ruta)


def leer_config():
    c = dict(DEFECTO)
    c.update({k: v for k, v in (leer_json(CONFIG, {}) or {}).items() if k in DEFECTO})
    return c


def bandas():
    """Tabla de bandas FDD para la interfaz: bajada, subida y rango de EARFCN."""
    return [dict(banda=b, dl=[v[0], v[1]], earfcn=[v[2], v[3]], ul=[v[4], RF.UL_ALTO.get(b, v[4] + v[1] - v[0])])
            for b, v in sorted(RF.BANDAS_FDD.items())]


def grabaciones(carpeta, banda, earfcn, prb=0):
    prb = prb or 6                       # automatico: basta con el centro
    out = []
    f = RF.earfcn_hz(banda, earfcn) / 1e6 if banda in RF.BANDAS else None
    for ruta in sorted(glob.glob(os.path.join(os.path.expanduser(carpeta), "*.iq")) +
                       glob.glob(os.path.join(os.path.expanduser(carpeta), "*.cf32"))):
        m = leer_json(os.path.splitext(ruta)[0] + ".json", {}) or {}
        fc = m.get("frecuencia_real_hz") or m.get("frecuencia_central_hz")
        fs = m.get("tasa_muestreo_sps")
        fmt = m.get("formato") or ("cf32" if ruta.endswith(".cf32") else "sc16")
        bps = {"sc16": 4, "sc8": 2, "cf32": 8}.get(fmt, 4)
        dur = os.path.getsize(ruta) / bps / fs if fs else None
        # cubre: el centro (PSS/SSS/MIB, 1.08 MHz) esta dentro; completo: todo el canal
        cubre = bool(fc and fs and f and abs(f * 1e6 - fc) + 0.54e6 <= fs / 2)
        completo = bool(cubre and abs(f * 1e6 - fc) + prb * 90e3 <= fs / 2)
        out.append(dict(ruta=ruta, nombre=os.path.basename(ruta), fc_mhz=fc / 1e6 if fc else None,
                        fs_msps=fs / 1e6 if fs else None, dur_s=round(dur) if dur else None,
                        inicio=m.get("hora_inicio_utc"), cubre=cubre, completo=completo,
                        gb=round(os.path.getsize(ruta) / 1e9, 1), mb_s=round(fs * bps / 1e6) if fs else None,
                        copia_de=m.get("copia_de"), ref_earfcn=m.get("ref_earfcn")))
    copias = {g["copia_de"] for g in out if g["copia_de"]}
    for g in out:
        g["tiene_copia"] = g["nombre"] in copias
    return out


class CopiaRapida:
    """Crea en segundo plano la copia rápida de una grabación (motor/copia_rapida.py); una a la vez."""

    def __init__(self):
        self.proc, self.estado, self.lock = None, {}, threading.Lock()

    def iniciar(self, ruta, banda, earfcn, tipo):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                raise ValueError("Ya se está creando una copia rápida.")
            if not os.path.isfile(ruta):
                raise ValueError("No existe esa grabación.")
            self.estado = dict(ruta=ruta, fase="inicio", pct=0, txt="Empezando…")
            self.proc = subprocess.Popen([sys.executable, os.path.join(MOTOR, "copia_rapida.py"), ruta,
                                          "--banda", str(banda), "--earfcn", str(earfcn), "--tipo", tipo],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            threading.Thread(target=self._leer, args=(self.proc,), daemon=True).start()

    def _leer(self, p):
        ultimo = ""
        for l in p.stdout:
            l = l.strip()
            if l.startswith("@@P "):
                try:
                    d = json.loads(l[4:])
                except ValueError:
                    continue
                with self.lock:
                    self.estado.update(d)
            elif l:
                ultimo = l
        p.wait()
        with self.lock:
            if p.returncode != 0 and self.estado.get("fase") != "fin":
                self.estado.update(fase="error", txt=ultimo or f"terminó con código {p.returncode}")

    def detener(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                self.estado.update(fase="error", txt="Cancelada.")

    def ver(self):
        with self.lock:
            return dict(self.estado, corriendo=bool(self.proc and self.proc.poll() is None))


def vivo(pid):
    try:
        os.kill(pid, 0)
        st = open(f"/proc/{pid}/cmdline", "rb").read()
        return b"motor/analizador.py" in st
    except (OSError, ValueError):
        return False


class Motor:
    """Lanza el motor, sigue su salida (lineas @@) y guarda lo reciente con memoria ACOTADA."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reiniciar_buffers()
        self.proc = None
        self.info = leer_json(PROCESO, {}) or {}
        if self.info.get("pid") and vivo(self.info["pid"]):
            self._seguir(self.info["log"])         # la ventana se cerro con el motor andando: reenganchar
        elif self.info.get("log") and os.path.exists(self.info["log"]):
            self._seguir(self.info["log"], terminado=True)

    def reiniciar_buffers(self):
        self.n = 0
        self.serie = collections.deque(maxlen=3600)   # 1 h de puntos por segundo (compactos)
        self.eventos = collections.deque(maxlen=300)
        self.logs = collections.deque(maxlen=400)
        self.ultimo = None
        self.inicio = None
        self.parada = None            # por qué se detuvo solo (se muestra UNA vez, en un aviso fijo)
        self.por_usuario = False      # se pulsó «Detener»
        self.t_dato = time.time()     # último segundo de señal recibido (para avisar si dejan de llegar datos)
        self.fin = None
        self.haces = {}
        self.fpga_distinta = False
        self.cascada = collections.deque(maxlen=150)   # filas de la cascada (4 por segundo) de los ultimos 150 s

    def corriendo(self):
        if self.proc is not None:
            return self.proc.poll() is None
        return bool(self.info.get("pid")) and vivo(self.info["pid"])

    def iniciar(self, cfg):
        if self.corriendo():
            raise ValueError("El analizador ya está corriendo.")
        args = [sys.executable, "-u", os.path.join(MOTOR, "analizador.py"), "--fuente", cfg["fuente"],
                "--banda", str(cfg["banda"]), "--earfcn", str(cfg["earfcn"]), "--prb", str(cfg["prb"]),
                "--ref-earfcn", str(cfg["ref_earfcn"]), "--umbral-db", str(cfg["umbral_db"]), "--salida", REG,
                "--nf-db", str(cfg["nf_db"]), "--tipo", cfg["tipo"], "--filtro", cfg["filtro"]]
        if cfg.get("cal_db") is not None:
            args += ["--cal-db", str(cfg["cal_db"])]
        env = dict(os.environ)
        if cfg["fuente"] == "archivo":
            if not cfg.get("archivo") or not os.path.exists(cfg["archivo"]):
                raise ValueError("Elige una grabación.")
            args += ["--archivo", cfg["archivo"], "--t0", str(cfg["t0"]), "--vel", str(cfg["vel"])]
        else:
            if USRPX.trabajando():
                raise ValueError("Hay una operación en curso en la pestaña «USRP»: espera a que termine.")
            ocupado = U.programas_usando_usrp()
            if ocupado:
                raise ValueError(f"Otro programa está usando el X300 ({', '.join(ocupado)}): detenlo antes.")
            args += ["--usrp-args", cfg["usrp_args"], "--ganancia", str(cfg["ganancia"]), "--antena", cfg["antena"]]
            env = U.entorno(env)                       # UHD 4.10 propio (entorno/uhd)
        ruta_log = os.path.join(LOGS, time.strftime("motor_%Y%m%d_%H%M%S.log"))
        with self.lock:
            self.reiniciar_buffers()
        log = open(ruta_log, "w")
        self.proc = subprocess.Popen(args, cwd=MOTOR, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     start_new_session=True, env=env)
        self.info = dict(pid=self.proc.pid, log=ruta_log, cfg=cfg, t=time.time())
        json.dump(self.info, open(PROCESO, "w"))
        self._seguir(ruta_log)

    def detener(self):
        self.por_usuario = True
        pid = self.info.get("pid")
        if pid and vivo(pid):
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def _seguir(self, ruta, terminado=False):
        def hilo():
            f = open(ruta, "r", errors="replace")
            resto = ""
            while True:
                trozo = f.read()
                if trozo:
                    resto += trozo
                    *lineas, resto = resto.split("\n")
                    for l in lineas:
                        self._linea(l)
                    continue
                if terminado or not self.corriendo():
                    trozo = f.read()
                    if not trozo:
                        if resto:
                            self._linea(resto)
                        break
                    resto += trozo
                    continue
                time.sleep(0.3)
            with self.lock:
                self.fin = time.time()
                if not terminado:
                    self.parada = self._motivo_parada()
            try:
                self.guardar_historial()
            except Exception:
                pass
        threading.Thread(target=hilo, daemon=True).start()

        def periodico():
            while self.corriendo():
                time.sleep(30)
                try:
                    self.guardar_historial()
                except Exception:
                    pass
        if not terminado:
            threading.Thread(target=periodico, daemon=True).start()

    def _motivo_parada(self):
        """Si el seguimiento terminó sin pulsar «Detener» (o con error), una explicación corta para la pantalla."""
        if self.por_usuario:
            return None
        cfg = self.info.get("cfg") or {}
        fin = next((e for e in reversed(self.eventos) if e.get("tipo") == "fin"), None)
        rc = self.proc.poll() if self.proc is not None else None
        if fin and not fin.get("error") and cfg.get("fuente") == "archivo":
            return None                               # la grabación terminó normalmente
        logs = list(self.logs)
        msg = next((l for l in reversed(logs) if "No se pudo" in l or "Error" in l or "error" in l), None)
        if msg:
            msg = msg[10:] if msg[:2].isdigit() and msg[8:10] == "  " else msg
            msg = msg.split("\n")[0]
        usrp = bool(fin and fin.get("error") == "usrp") or (cfg.get("fuente") == "usrp" and msg is not None
                                                            and ("X300" in msg or "UHD" in msg or "USRP" in msg))
        if usrp:
            corto = "No se pudo usar el X300." if not self.ultimo else "Se perdió la conexión con el X300."
            return dict(tipo="usrp", titulo=corto, detalle=(msg or "")[:400], t=time.time(),
                        que_hacer="Revisa que esté encendido y el cable de red conectado, espera 30 s y pulsa "
                                  "«Iniciar seguimiento» otra vez. La pestaña «USRP» lo comprueba.")
        if cfg.get("fuente") == "usrp":
            return dict(tipo="motor", titulo="El seguimiento se detuvo solo.", t=time.time(),
                        detalle=(msg or (logs[-1] if logs else f"terminó con código {rc}"))[:400],
                        que_hacer="Mira la pestaña «Registro» para el detalle y vuelve a iniciar.")
        if rc not in (0, None):
            return dict(tipo="motor", titulo="El análisis de la grabación se detuvo con un error.", t=time.time(),
                        detalle=(msg or (logs[-1] if logs else f"código {rc}"))[:400], que_hacer="Mira la pestaña «Registro».")
        return None

    def _linea(self, l):
        with self.lock:
            if l.startswith("@@S "):
                try:
                    d = json.loads(l[4:])
                except ValueError:
                    return
                self.n += 1
                self.t_dato = time.time()
                casc = d.pop("cascada", None)
                if casc:
                    self.cascada.append(dict(casc, i=self.n, seg=d.get("seg")))
                self.ultimo = d
                self.serie.append(dict(i=self.n, t=d["t_utc"], seg=d.get("seg"),
                                       ref=d.get("ref"), proceso_s=d.get("proceso_s"),
                                       c=[{k: c.get(k) for k in ("id", "pci", "enb", "celda", "eci", "cfo_corr_hz", "cfo_hz",
                                                                 "snr_db", "rsrp_dbm", "rssi_dbm", "rsrq_db", "alias_ok", "tac", "rsrp_dbfs",
                                                                 "deriva_corr_us_s", "doppler_rate_hz_s", "tau_corr_us",
                                                                 "espuria", "psr", "plmn", "mib_prb")} for c in d.get("celdas", [])]))
            elif l.startswith("@@E "):
                try:
                    e = json.loads(l[4:])
                except ValueError:
                    return
                if e.get("tipo") == "inicio":
                    self.inicio = e
                if e.get("tipo") == "prb" and self.inicio:       # ancho automatico: ya se sabe por el MIB
                    self.inicio.update(prb=e["prb"], bw_mhz=e["bw_mhz"])
                if e.get("tipo") == "sib1":
                    # un intento fallido (haz que se apaga) no borra el eNB/TAC/trama ya decodificados de ese PCI
                    k, r, v = str(e["pci"]), e["res"], self.haces.get(str(e["pci"]))
                    if v and v.get("sib1_ok") and not r.get("sib1_ok"):
                        v = dict(v, ultimo_intento=r.get("t_utc"))
                        if r.get("trama") and not v.get("trama"):
                            v["trama"] = r["trama"]
                        self.haces[k] = v
                    else:
                        self.haces[k] = r
                if e.get("tipo") == "fin":
                    self.fin = time.time()
                self.eventos.append(e)
            elif l.startswith("@@O "):
                pass                                      # sesiones antiguas: orbita estimada con la senal (ya no se usa)
            elif l.startswith("@@L "):
                self.logs.append(l[4:])
            elif l.strip():
                if U.es_fpga_distinta(l):              # UHD dice que la FPGA del X300 es de otra versión
                    self.fpga_distinta = True
                self.logs.append(l.strip()[:300])

    # ---------- historial por satelite (eNB) ----------
    def por_enb(self):
        """Desde la serie de la sesion: por eNB, la mejor medida de sus haces cada segundo (RSRP dBm, SNR)."""
        with self.lock:
            serie = list(self.serie)
            haces = dict(self.haces)
            ini = self.inicio
            cal = ((self.ultimo or {}).get("cal") or {}).get("cal_db")
        enb_de = {int(k): v.get("enb") for k, v in haces.items() if v.get("enb") is not None}
        sats = {}
        for p in serie:
            mejor = {}
            for c in p["c"]:
                e = enb_de.get(c.get("pci"))
                # con la calibracion mas reciente (el piso de ruido se afina durante la sesion)
                r = round(c["rsrp_dbfs"] + cal, 1) if cal is not None and c.get("rsrp_dbfs") is not None else c.get("rsrp_dbm")
                if e is None or c.get("espuria") or r is None:
                    continue
                if e not in mejor or r > mejor[e][0]:
                    mejor[e] = (r, c.get("snr_db"), c["pci"])
                h = sats.setdefault(e, dict(enb=e, haces={}, serie=[]))["haces"].setdefault(str(c["pci"]), dict(
                    pci=c["pci"], primera=p["t"], ultima=p["t"], rsrp_max=r, segundos=0))
                h["ultima"] = p["t"]
                h["segundos"] += 1
                h["rsrp_max"] = max(h["rsrp_max"], r)
            for e, (r, snr, pci) in mejor.items():
                sats[e]["serie"].append([p["t"], r, snr, pci])
        for e, s in sats.items():
            for k, h in s["haces"].items():
                info = haces.get(k, {})
                h.update(celda=info.get("celda"), tac=info.get("tac"),
                         plmn=",".join(f"{q['mcc']}-{q['mnc']}" for q in info.get("plmn", [])) or None)
            r = [v[1] for v in s["serie"]]
            s.update(primera=s["serie"][0][0], ultima=s["serie"][-1][0], segundos=len(r),
                     rsrp_max=round(max(r), 1), rsrp_mediana=round(sorted(r)[len(r) // 2], 1),
                     tacs=sorted({h["tac"] for h in s["haces"].values() if h.get("tac") is not None}))
        return dict(sesion=(ini or {}).get("csv"), fuente=(ini or {}).get("fuente"), satelites=sats)

    def guardar_historial(self):
        """Mezcla la sesion actual en estado/historial_satelites.json (idempotente; tamano acotado)."""
        d = self.por_enb()
        if not d["sesion"] or not d["satelites"]:
            return
        h = leer_json(HISTORIAL, {}) or {}
        ident = IDENT.mapa() if IDENT else {}
        for e, s in d["satelites"].items():
            reg = h.setdefault(str(e), dict(enb=e, sesiones={}))
            if e in ident:
                reg["satelite"] = ident[e]
            paso = max(1, len(s["serie"]) // 300)                 # como mucho 300 puntos por sesion
            reg["sesiones"][d["sesion"]] = dict(fuente=d["fuente"], primera=s["primera"], ultima=s["ultima"],
                                                segundos=s["segundos"], rsrp_max=s["rsrp_max"],
                                                rsrp_mediana=s["rsrp_mediana"], tacs=s["tacs"],
                                                haces=sorted(int(k) for k in s["haces"]),
                                                serie=[v[:3] for v in s["serie"][::paso]])
            if len(reg["sesiones"]) > 30:
                for k in sorted(reg["sesiones"], key=lambda k: reg["sesiones"][k]["primera"])[:-30]:
                    del reg["sesiones"][k]
        if len(h) > 200:
            for k in sorted(h, key=lambda k: max(v["ultima"] for v in h[k]["sesiones"].values()))[:-200]:
                del h[k]
        tmp = HISTORIAL + ".tmp"
        json.dump(h, open(tmp, "w"))
        os.replace(tmp, HISTORIAL)

    # ---------- medidas para identificar el satelite (eNB) con los elementos orbitales oficiales ----------
    def medidas(self):
        """[dict(t, pci, enb, cfo)] de la sesion. El eNB (del SIB1) se extiende a todo el tramo continuo del PCI
        (huecos < 10 s): un PCI se reutiliza en otro haz u otro satelite mas tarde, asi que no se asigna globalmente.
        Doppler: el corregido con la referencia terrestre; sin referencia, el medido (el error del oscilador del
        receptor es casi constante y lo absorbe el sesgo del ajuste).
        Un haz que se ve pocos segundos puede irse sin que se confirme su Doppler (ambiguo en 200 Hz) o antes de que
        termine su SIB1: se incluye igual, con cfo = None, porque el eNB ya dice qué satélite es."""
        with self.lock:
            serie = list(self.serie)
            haces = dict(self.haces)
        por = {}
        for p in serie:
            t = datetime.fromisoformat(p["t"]).timestamp()
            for c in p["c"]:
                if c.get("pci") is None or c.get("espuria"):
                    continue
                f = c.get("cfo_corr_hz") if c.get("cfo_corr_hz") is not None else c.get("cfo_hz")
                if c.get("alias_ok") is False:
                    f = None
                por.setdefault(c["pci"], []).append((t, f, c.get("enb")))
        out = []
        for pci, v in por.items():
            tramos = [[v[0]]]
            for a, b in zip(v, v[1:]):
                (tramos[-1].append(b) if b[0] - a[0] < 10 else tramos.append([b]))
            for tr in tramos:
                enb = next((x[2] for x in tr if x[2] is not None), None)
                if enb is None:                        # el SIB1 llegó cuando el haz ya se había ido
                    h = haces.get(str(pci)) or {}
                    if h.get("sib1_ok") and h.get("t_sig") and tr[0][0] - 1 <= h["t_sig"] <= tr[-1][0] + 2:
                        enb = h.get("enb")
                if enb is not None:
                    out += [dict(t=x[0], pci=pci, enb=enb, cfo=x[1]) for x in tr]
        return out

    def estado(self, desde):
        with self.lock:
            return dict(corriendo=self.corriendo(), inicio=self.inicio, ultimo=self.ultimo,
                        serie=[p for p in self.serie if p["i"] > desde], n=self.n,
                        cascada=[c for c in self.cascada if c["i"] > desde][-120:],
                        eventos=list(self.eventos)[-80:], logs=list(self.logs)[-150:],
                        haces=self.haces, cfg=self.info.get("cfg"),
                        csv=(self.inicio or {}).get("csv"), parada=self.parada,
                        sin_datos_s=round(time.time() - self.t_dato) if self.corriendo() else 0)


MOTORX = None
CAT = None
IDENT = None
SESIONES = None
COPIA = None


_RESUMEN = {}


def registros():
    """Las sesiones guardadas en registros/ (cada inicio crea un archivo; nunca se borran) con un resumen."""
    import csv as _csv
    out = []
    for ruta in sorted(glob.glob(os.path.join(REG, "analizador_*.csv")), reverse=True)[:200]:
        st = os.stat(ruta)
        clave = (ruta, st.st_size, st.st_mtime)
        if clave not in _RESUMEN:
            pcis, enbs, t0, t1, rsrp, n = set(), set(), None, None, None, 0
            try:
                with open(ruta, newline="") as f:
                    for fila in _csv.DictReader(f):
                        n += 1
                        t = fila.get("t_utc")
                        t0 = t0 or t
                        t1 = t or t1
                        if fila.get("pci"):
                            pcis.add(int(float(fila["pci"])))
                        if fila.get("enb"):
                            enbs.add(int(float(fila["enb"])))
                        if fila.get("rsrp_dbm"):
                            v = float(fila["rsrp_dbm"])
                            rsrp = v if rsrp is None or v > rsrp else rsrp
            except Exception:
                pass
            dur = None
            if t0 and t1:
                try:
                    dur = datetime.fromisoformat(t1).timestamp() - datetime.fromisoformat(t0).timestamp()
                except ValueError:
                    pass
            _RESUMEN[clave] = dict(t_ini=t0, t_fin=t1, duracion_s=dur, pcis=sorted(pcis), enbs=sorted(enbs),
                                   rsrp_max=rsrp, filas=n)
        nombre = os.path.basename(ruta)
        partes = nombre[:-4].split("_")
        out.append(dict(_RESUMEN[clave], archivo=nombre, kb=round(st.st_size / 1024),
                        banda=next((p[1:] for p in partes if p.startswith("b") and p[1:].isdigit()), None),
                        earfcn=next((p[1:] for p in partes if p.startswith("e") and p[1:].isdigit()), None)))
    return out


def fc_actual():
    """Frecuencia de bajada seguida (Hz): la de la sesion o, si no hay, la de la configuracion."""
    ini = MOTORX.inicio if MOTORX else None
    if ini and ini.get("fc_mhz"):
        return ini["fc_mhz"] * 1e6
    c = leer_config()
    try:
        return RF.earfcn_hz(int(c["banda"]), int(c["earfcn"]))
    except Exception:
        return 1965e6


class Sesiones:
    """Identifica el satélite DTC de cada eNB en las sesiones GUARDADAS (registros/*.csv): así el historial y la
    pestaña «Satélites» relacionan las señales ya decodificadas con la constelación. Las celdas terrestres (Doppler
    casi constante) no se identifican. Resultado en estado/identificacion_sesiones.json (se recalcula si cambian el
    archivo, el catálogo o el observador)."""
    RUTA = os.path.join(EST, "identificacion_sesiones.json")

    def __init__(self):
        self.res = leer_json(self.RUTA) or {}
        self.calculando = False
        self.error = None
        self.t = 0.0

    @staticmethod
    def medidas_csv(ruta):
        import csv
        por = {}
        with open(ruta, newline="") as f:
            for r in csv.DictReader(f):
                if not r.get("pci"):
                    continue
                cfo = r.get("cfo_corr_hz") or r.get("cfo_hz")
                if not cfo:
                    continue
                t = datetime.fromisoformat(r["t_utc"]).timestamp()
                enb = int(float(r["enb"])) if r.get("enb") else None
                por.setdefault(int(float(r["pci"])), []).append((t, float(cfo), enb))
        out = []
        for pci, v in por.items():
            v.sort()
            tramos = [[v[0]]]
            for a, b in zip(v, v[1:]):
                (tramos[-1].append(b) if b[0] - a[0] < 10 else tramos.append([b]))
            for tr in tramos:
                enb = next((x[2] for x in tr if x[2] is not None), None)
                if enb is not None:
                    out += [dict(t=x[0], pci=pci, enb=enb, cfo=x[1]) for x in tr]
        return out

    def _calcular(self, obs):
        import re as _re
        import numpy as _np
        nuevo = {}
        for ruta in sorted(glob.glob(os.path.join(REG, "analizador_*.csv"))):
            nombre = os.path.basename(ruta)
            m = _re.search(r"_b(\d+)_e(\d+)\.csv$", nombre)
            if not m:
                continue
            clave = [os.path.getsize(ruta), CAT.ver, CAT.meta.get("descargado_unix"), obs["lat"], obs["lon"]]
            ant = self.res.get(nombre)
            if ant and ant.get("clave") == clave:
                nuevo[nombre] = ant
                continue
            reg = dict(clave=clave, banda=int(m.group(1)), earfcn=int(m.group(2)), enbs=[])
            try:
                med = self.medidas_csv(ruta)
                if med:
                    reg["t_ini"], reg["t_fin"] = min(x["t"] for x in med), max(x["t"] for x in med)
                    # ¿satelital? el Doppler residual de un haz satelital varía cientos de Hz en un minuto;
                    # el de una celda terrestre es casi constante (solo el error del oscilador)
                    por = {}
                    for x in med:
                        por.setdefault(x["enb"], []).append(x["cfo"])
                    # y su eNB es el número de un satélite del catálogo (eNB 11447 = STARLINK-11447 [DTC])
                    nombres = set(CAT.nombres)
                    sat = {e for e, v in por.items() if f"STARLINK-{e} [DTC]" in nombres
                           or (len(v) >= 5 and _np.percentile(v, 95) - _np.percentile(v, 5) > 150 and e < 100000)}
                    reg["terrestres"] = sorted(e for e in por if e not in sat)
                    med = [x for x in med if x["enb"] in sat]
                    if med:
                        fc = RF.earfcn_hz(reg["banda"], reg["earfcn"])
                        r = CAT.identificar(med, obs, fc)
                        reg["enbs"] = r["enbs"]
            except Exception as e:
                reg["error"] = f"{type(e).__name__}: {e}"
            nuevo[nombre] = reg
        self.res = nuevo
        escribir_json_seguro(self.RUTA, nuevo)

    def pedir(self, forzar=False):
        obs = leer_json(OBSERVADOR)
        if not obs:
            return dict(sesiones={}, aviso="Falta la posición del observador.", calculando=False)
        if CAT.vacio():
            return dict(sesiones={}, aviso="No hay catálogo DTC.", calculando=False)
        if not self.calculando and (forzar or time.time() - self.t > 60):
            self.calculando = True
            self.t = time.time()

            def tarea():
                try:
                    self._calcular(obs)
                    self.error = None
                except Exception as e:
                    self.error = f"{type(e).__name__}: {e}"
                self.calculando = False
            threading.Thread(target=tarea, daemon=True).start()
        return dict(sesiones=self.res, calculando=self.calculando, error=self.error)

    def mapa(self):
        """{(nombre_csv, enb): dict(norad, nombre, confianza, metodo)}"""
        out = {}
        for nombre, reg in (self.res or {}).items():
            for e in reg.get("enbs", []):
                m = next((c for c in e["candidatos"] if c["norad"] == e["mejor"]), None)
                if m:
                    out[(nombre, str(e["enb"]))] = dict(norad=m["norad"], nombre=m["nombre"], confianza=e["confianza"],
                                                        metodo=e["metodo"])
        return out


class Identificador:
    """Que satelite DTC (NORAD) es cada eNB de la sesion: se recalcula en segundo plano como mucho cada 15 s y solo
    si cambian las medidas, el observador o el catalogo."""

    def __init__(self):
        self.res = None
        self.clave = None
        self.calculando = False
        self.error = None
        self.t = 0.0

    def mapa(self):
        """{enb: dict(norad, nombre, confianza)} del ultimo calculo."""
        out = {}
        for e in (self.res or {}).get("enbs", []):
            m = next((c for c in e["candidatos"] if c["norad"] == e["mejor"]), None)
            if m:
                out[e["enb"]] = dict(norad=m["norad"], nombre=m["nombre"], confianza=e["confianza"], metodo=e["metodo"])
        return out

    def pedir(self, forzar=False):
        obs = leer_json(OBSERVADOR)
        if ((MOTORX.inicio or {}).get("celda")) == "terrestre":
            return dict(res=None, calculando=False, error=None, n_medidas=0,
                        aviso="Sesión de una celda terrestre: la estación base está quieta, no hay satélite que identificar.")
        med = MOTORX.medidas()
        fc = fc_actual()
        if obs and med and not CAT.vacio():
            clave = (len(med), med[-1]["t"], obs["lat"], obs["lon"], CAT.ver, round(fc))
            if (forzar or clave != self.clave) and not self.calculando and (forzar or time.time() - self.t > 15):
                self.calculando = True
                self.clave = clave
                self.t = time.time()

                def tarea():
                    try:
                        self.res = CAT.identificar(med, obs, fc)
                        self.error = None
                    except Exception as e:
                        self.error = f"{type(e).__name__}: {e}"
                    self.calculando = False
                threading.Thread(target=tarea, daemon=True).start()
        aviso = None
        if not obs:
            aviso = "Falta la posición del observador (panel izquierdo)."
        elif CAT.vacio():
            aviso = "No hay catálogo de satélites DTC: actualízalo o impórtalo."
        elif not med:
            aviso = "Todavía no hay haces con SIB1 (eNB conocido) en esta sesión."
        return dict(res=self.res, calculando=self.calculando, error=self.error, aviso=aviso, n_medidas=len(med))


def ubicar(body):
    """Guarda la posicion del observador (grados decimales; sur y oeste negativos) o la de la UNSA."""
    if body.get("unsa"):
        o = dict(UNSA)
    else:
        try:
            lat, lon = float(body["lat"]), float(body["lon"])
            alt = float(body.get("alt") or 0)
        except (KeyError, TypeError, ValueError):
            raise ValueError("Latitud y longitud deben ser números en grados decimales (p. ej. −16.4053, −71.5246).")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Latitud (−90…90) o longitud (−180…180) fuera de rango.")
        o = dict(lat=lat, lon=lon, alt=alt, fuente="manual")
    o["t"] = time.time()
    tmp = OBSERVADOR + ".tmp"
    json.dump(o, open(tmp, "w"), indent=1)
    os.replace(tmp, OBSERVADOR)
    return o


def guardar_config(body):
    c = leer_config()
    num = {"t0": float, "vel": float, "banda": int, "earfcn": int, "ref_earfcn": int, "prb": int, "ganancia": float,
           "umbral_db": float, "nf_db": float, "cal_db": float}
    for k, v in body.items():
        if k not in DEFECTO:
            continue
        if k == "cal_db" and (v is None or str(v).strip() == ""):
            c[k] = None
            continue
        if k in num:
            try:
                v = num[k](v)
            except (TypeError, ValueError):
                raise ValueError(f"«{k}» no es un número válido.")
        c[k] = v
    if c["fuente"] not in ("archivo", "usrp"):
        raise ValueError("Fuente no válida.")
    if c["tipo"] not in ("satelital", "terrestre") or c["filtro"] not in ("auto", "no"):
        raise ValueError("Tipo de celda o filtro no válidos.")
    if c["prb"] not in (0, *RF.TASA_PRB):
        raise ValueError("Ancho de banda: automático o 6, 15, 25, 50, 75, 100 PRB.")
    canal = RF.revisar_canal(c["banda"], c["earfcn"], c["prb"] or 6)     # 0 = automatico (lo dice el MIB)
    if not canal["ok"]:
        raise ValueError(canal["error"])
    if c["ref_earfcn"] < -1 or (c["ref_earfcn"] > 0 and c["ref_earfcn"] == c["earfcn"]):
        raise ValueError("Referencia: automática, ninguna o un EARFCN distinto del satelital.")
    if not 0 <= c["nf_db"] <= 20:
        raise ValueError("Figura de ruido entre 0 y 20 dB.")
    if not 0 <= c["ganancia"] <= 31.5:
        raise ValueError("Ganancia del X300 entre 0 y 31,5 dB.")
    if not 0 <= c["vel"] <= 20:
        raise ValueError("Velocidad entre 0 (lo más rápido) y 20.")
    json.dump(dict(c, fuente="usrp"), open(CONFIG, "w"), indent=1)      # la app siempre abre en vivo
    return c


PRIVADO = ("archivo", "carpeta", "t0", "vel")          # opciones de grabación: solo con acceso privado


def sin_privado(c):
    return {k: v for k, v in dict(c, fuente="usrp").items() if k not in PRIVADO}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(K.limpio(body), ensure_ascii=False, allow_nan=False)   # NaN -> null (antes: error 500)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        extra = dict(extra or {})
        self.send_header("Cache-Control", extra.pop("Cache-Control", "no-store"))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

    def _ficha(self):
        return self.headers.get("X-Acceso")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "solo local"})
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send(200, open(os.path.join(APP, "interfaz.html"), "rb").read(), "text/html; charset=utf-8")
        if u.path == "/icono.svg":
            return self._send(200, open(os.path.join(APP, "icono.svg"), "rb").read(), "image/svg+xml")
        if u.path.startswith("/js/"):
            nombre = os.path.basename(u.path)
            ruta = os.path.join(APP, "js", nombre)
            if nombre.endswith(".js") and os.path.isfile(ruta):
                return self._send(200, open(ruta, "rb").read(), "text/javascript; charset=utf-8")
            return self._send(404, {"error": "no existe"})
        if u.path.startswith("/fuentes/") or u.path.startswith("/img/"):
            carpeta = u.path.split("/")[1]
            nombre = os.path.basename(u.path)
            ruta = os.path.join(APP, carpeta, nombre)
            tipos = {".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}
            ext = os.path.splitext(nombre)[1].lower()
            if ext in tipos and os.path.isfile(ruta):
                return self._send(200, open(ruta, "rb").read(), tipos[ext])
            return self._send(404, {"error": "no existe"})
        if u.path == "/api/estado":
            d = MOTORX.estado(int(q.get("desde", ["0"])[0]))
            d["config"] = leer_config() if ACCESO.sesion(self._ficha()) else sin_privado(leer_config())
            d["observador"] = leer_json(OBSERVADOR)
            d["fpga_distinta"] = MOTORX.fpga_distinta
            return self._send(200, d)
        if u.path in ("/api/grabaciones", "/api/copia_rapida") and not ACCESO.sesion(self._ficha()):
            return self._send(403, {"error": "Acceso privado."})
        if u.path == "/api/grabaciones":
            c = leer_config()
            try:
                b, e, p = int(q["banda"][0]), int(q["earfcn"][0]), int(q.get("prb", ["0"])[0])
            except (KeyError, ValueError):
                b, e, p = c["banda"], c["earfcn"], c["prb"]
            return self._send(200, grabaciones(c["carpeta"], b, e, p))
        if u.path == "/api/copia_rapida":
            return self._send(200, COPIA.ver())
        if u.path == "/api/usrp":
            return self._send(200, USRPX.ver())
        if u.path == "/api/bandas":
            return self._send(200, dict(bandas=bandas(), unsa=UNSA))
        if u.path == "/api/historial":
            d = MOTORX.por_enb()
            d["anteriores"] = leer_json(HISTORIAL, {}) or {}
            return self._send(200, d)
        if u.path == "/mundo.json":
            return self._send(200, open(os.path.join(APP, "mundo.json"), "rb").read(), "application/json",
                              {"Cache-Control": "max-age=86400"})
        if u.path.startswith("/api/cons/"):
            return self._cons_get(u.path[10:], q)
        if u.path == "/api/registros":
            return self._send(200, dict(registros=registros()))
        if u.path == "/api/csv":
            nom = os.path.basename(q.get("f", [""])[0])
            ruta = os.path.join(REG, nom) if nom.startswith("analizador_") and nom.endswith(".csv") else (MOTORX.inicio or {}).get("csv")
            if not ruta or not os.path.exists(ruta):
                return self._send(404, {"error": "todavía no hay registro"})
            return self._send(200, open(ruta, "rb").read(), "text/csv; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="{os.path.basename(ruta)}"'})
        return self._send(404, {"error": "no existe"})

    def _cons_get(self, que, q):
        g = lambda k, d=None: q.get(k, [d])[0]                       # noqa: E731
        obs = leer_json(OBSERVADOR)
        try:
            t = float(g("t") or time.time())
            if que == "info":
                d = CAT.info()
                d["observador"] = obs
                d["fc_mhz"] = fc_actual() / 1e6
                return self._send(200, d)
            if que == "lista":
                return self._send(200, CAT.lista())
            if que == "pos":
                datos, th = CAT.posiciones_bin(t, max(0.5, min(3600.0, float(g("dt", "1")))))
                return self._send(200, datos, "application/octet-stream",
                                  {"X-Gmst": repr(th), "X-Ver": str(CAT.ver), "X-T": repr(t)})
            if que == "sat":
                return self._send(200, CAT.detalle(int(g("norad")), t, obs, fc_actual()))
            if que == "traza":
                return self._send(200, CAT.traza(int(g("norad")), t, float(g("antes", "2700")),
                                                 float(g("despues", "2700")), max(1.0, float(g("paso", "20"))), obs))
            if que == "visibles":
                if not obs:
                    return self._send(200, dict(t=t, sats=[], aviso="Falta la posición del observador."))
                return self._send(200, dict(t=t, sats=CAT.visibles(t, obs, fc_actual(), float(g("elev", "0")),
                                                                    float(g("serv", "25")))))
            if que == "pases":
                if not obs:
                    return self._send(200, dict(t=t, pases=[], aviso="Falta la posición del observador."))
                norad = g("norad")
                return self._send(200, dict(t=t, pases=CAT.pases(t, obs, min(48.0, float(g("horas", "6"))),
                                                                  float(g("elev", "0")),
                                                                  norad=int(norad) if norad else None,
                                                                  elev_max_min=float(g("max", "0")))))
            if que == "identificar":
                return self._send(200, IDENT.pedir())
            if que == "sesiones":
                return self._send(200, SESIONES.pedir(forzar=g("forzar", "") == "1"))
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})
        return self._send(404, {"error": "no existe"})

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": "solo local"})
        n = int(self.headers.get("Content-Length") or 0)
        u = urlparse(self.path)
        crudo = self.rfile.read(n) if n else b""
        if u.path == "/api/cons/importar":                     # archivo JSON OMM o TLE, tal cual
            try:
                reg = CAT.importar(crudo, os.path.basename(self.headers.get("X-Nombre") or "archivo"))
                return self._send(200, dict(ok=True, registro=reg))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
        try:
            body = json.loads(crudo or b"{}")
        except ValueError:
            return self._send(400, {"error": "JSON inválido"})
        try:
            if u.path == "/api/acceso":
                return self._send(200, ACCESO.accion(body, self._ficha()))
            if u.path in ("/api/config", "/api/iniciar") and not ACCESO.sesion(self._ficha()):
                if body.get("fuente") == "archivo":
                    raise A.SinPermiso("Acceso privado: inicia sesión.")
                body = sin_privado(body)
            if u.path == "/api/copia_rapida":
                ACCESO.exigir(self._ficha())
            if u.path == "/api/config":
                return self._send(200, sin_privado(guardar_config(body)))
            if u.path == "/api/iniciar":
                c = guardar_config(body)
                MOTORX.iniciar(c)
                return self._send(200, {"ok": True})
            if u.path == "/api/detener":
                MOTORX.detener()
                return self._send(200, {"ok": True})
            if u.path == "/api/copia_rapida":
                if body.get("cancelar"):
                    COPIA.detener()
                else:
                    c = leer_config()
                    COPIA.iniciar(body.get("ruta") or "", int(body.get("banda") or c["banda"]),
                                  int(body.get("earfcn") or c["earfcn"]), body.get("tipo") or c.get("tipo", "satelital"))
                return self._send(200, COPIA.ver())
            if u.path == "/api/usrp":
                if body.get("accion") in ("comprobar", "flashear") and MOTORX.corriendo() and \
                        (MOTORX.info.get("cfg") or {}).get("fuente") == "usrp":
                    raise ValueError("El X300 se está usando en vivo: pulsa «Detener» en la pestaña Seguimiento primero.")
                return self._send(200, USRPX.accion(body))
            if u.path == "/api/observador":
                o = ubicar(body)
                IDENT.pedir(forzar=True)                          # la identificacion depende del lugar
                return self._send(200, o)
            if u.path == "/api/cons/actualizar":
                CAT.actualizar(forzar=True)
                return self._send(200, {"ok": True})
            if u.path == "/api/cons/spacetrack":
                CAT.poner_spacetrack((body.get("usuario") or "").strip(), body.get("clave") or "")
                return self._send(200, {"ok": True})
            if u.path == "/api/cons/identificar":
                return self._send(200, IDENT.pedir(forzar=True))
        except A.SinPermiso as e:
            return self._send(403, {"error": str(e)})
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})
        return self._send(404, {"error": "no existe"})


def main():
    global MOTORX, CAT, IDENT, SESIONES, COPIA, USRPX, ACCESO
    COPIA = CopiaRapida()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8820)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    USRPX = U.Usrp()
    ACCESO = A.Acceso()
    MOTORX = Motor()
    CAT = K.Catalogo()
    IDENT = Identificador()
    SESIONES = Sesiones()

    def auto_catalogo():                       # actualizar solo si tiene mas de 8 h (nunca mas de 1 vez cada 2 h)
        while True:
            try:
                CAT.actualizar(forzar=False, en_hilo=False)
            except ValueError:
                pass
            except Exception as e:
                CAT.error = f"{type(e).__name__}: {e}"
            time.sleep(3600)
    threading.Thread(target=auto_catalogo, daemon=True).start()
    srv = None
    for p in range(a.port, a.port + 10):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Analizador D2C Starlink en {url}", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    srv.serve_forever()


if __name__ == "__main__":
    main()

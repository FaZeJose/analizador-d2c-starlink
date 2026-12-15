"""USRP X300/X310: comprobar el equipo y actualizar («flashear») su FPGA a la versión de UHD de esta app (4.10.0.0).

Usa los programas oficiales de Ettus que vienen en entorno/uhd (sin modificar):
  uhd_find_devices   encuentra el equipo (modelo, número de serie, tipo de FPGA HG/XG)
  uhd_usrp_probe     lo abre de verdad: si la FPGA es de otra versión de UHD, lo dice aquí
  uhd_image_loader   graba la imagen en la memoria flash del equipo

Pasos (fase):  nada -> buscando -> comprobado | error
               flasheando -> apagar -> espera (10 s) -> encender -> arrancando -> verificando -> fin | error

Cuidados:
  - nunca se flashea solo: lo pide el usuario desde la app y solo tras haber comprobado el equipo;
  - la imagen la elige UHD según el modelo detectado (X300 o X310) y antes se revisa que el archivo no esté dañado;
  - el grabador corre como proceso APARTE y escribe en un archivo: cerrar la ventana o la app no lo interrumpe;
  - mientras graba se pide al sistema que no suspenda el equipo;
  - no se flashea si otro programa está usando el equipo.
Si la grabación falla a la mitad, el X300 sigue funcionando con la FPGA que ya tiene cargada MIENTRAS no se apague: hay
que repetirla antes de apagarlo. (Si se apagó con la flash a medias, se recupera por JTAG: manual de Ettus, X3x0.)
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

APP = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(APP)
UHD = os.path.join(RAIZ, "entorno", "uhd")
IMAGENES = os.path.join(UHD, "images")
LOGS = os.path.join(RAIZ, "logs")
ESTADO = os.path.join(RAIZ, "estado", "usrp.json")
VERSION = "4.10.0.0"
ESPERA_APAGADO = 10          # segundos que debe quedar apagado

EN_CURSO = ("buscando", "flasheando", "apagar", "espera", "encender", "arrancando", "verificando")
CICLO = ("apagar", "espera", "encender")

# Programas que abren el X300 
_NOMBRES = ("srsenb", "srsue", "cell_search", "cell_search_plmn", "pdsch_ue", "rx_iq_grabador", "receptor_nb",
            "nr-softmodem", "nr-uesoftmodem", "sonica_enb", "gnuradio-companion", "uhd_fft", "uhd_rx_cfile",
            "uhd_image_loader", "uhd_usrp_probe")

_FPGA_DISTINTA = re.compile(r"compat number mismatch|Expected (FPGA|firmware) compatibility number|"
                            r"is revision [\d.]+ and UHD supports", re.I)


def es_fpga_distinta(texto):
    return bool(_FPGA_DISTINTA.search(texto))


def entorno(base=None):
    """Variables para usar el UHD 4.10 propio (entorno/uhd) y no otro que haya en el sistema."""
    e = dict(os.environ if base is None else base)
    e["LD_LIBRARY_PATH"] = os.path.join(UHD, "lib")
    e.pop("PYTHONPATH", None)
    e["UHD_IMAGES_DIR"] = IMAGENES
    return e


def _cmdline(pid):
    try:
        return [x.decode(errors="replace") for x in open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0") if x]
    except OSError:
        return []


def programas_usando_usrp():
    """Nombres de los programas en marcha que usan (o pueden usar) el X300."""
    out = []
    for d in glob.glob("/proc/[0-9]*"):
        pid = int(d[6:])
        a = _cmdline(pid)
        if not a or pid == os.getpid():
            continue
        nombre = os.path.basename(a[0])
        if nombre in _NOMBRES:
            out.append(nombre)
        elif nombre.startswith("python") and "--fuente" in a and a[-1] != "--fuente" and a[a.index("--fuente") + 1] == "usrp":
            guion = next((os.path.basename(x) for x in a[1:] if x.endswith(".py")), "un programa en Python")
            out.append({"analizador.py": "Analizador D2C Starlink"}.get(guion, guion))
    return sorted(set(out))


def ping(addr, espera=1):
    try:
        return subprocess.run(["ping", "-n", "-c", "1", "-W", str(espera), addr], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=espera + 3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def imagen_sana(nombre):
    """El archivo de la FPGA existe y coincide con su suma SHA-256 (SHA256SUMS)."""
    try:
        sumas = dict(reversed(l.split(None, 1)) for l in open(os.path.join(IMAGENES, "SHA256SUMS")).read().splitlines() if l)
        esperada = sumas[nombre]
        h = hashlib.sha256()
        with open(os.path.join(IMAGENES, nombre), "rb") as f:
            for t in iter(lambda: f.read(1 << 20), b""):
                h.update(t)
        return h.hexdigest() == esperada
    except (OSError, KeyError, ValueError):
        return False


class Usrp:
    def __init__(self):
        self.lock = threading.RLock()
        self.proc = None
        self.ver_hilo = 0                 # cambia para terminar el hilo del ciclo de apagado anterior
        self.e = dict(fase="nada")
        try:
            g = json.load(open(ESTADO))
        except (OSError, ValueError):
            g = {}
        f = g.get("fase")
        if f == "flasheando":             # la app se cerró mientras se grababa: seguir donde iba
            self.e = g
            threading.Thread(target=self._vigilar_flash, daemon=True).start()
        elif f in EN_CURSO and f != "buscando":
            self.e = dict(g, fase="apagar", t_fase=time.time())
            self._iniciar_ciclo()
        elif f in ("comprobado", "fin", "error"):
            self.e = dict(g, antiguo=True)    # solo informativo: hay que volver a comprobar

    # ---------------------------------------------------------------- estado
    def _poner(self, **k):
        with self.lock:
            if "fase" in k and k["fase"] != self.e.get("fase"):
                self.e["t_fase"] = time.time()
            self.e.update(k)
            copia = dict(self.e)
            tmp = ESTADO + ".tmp"
            with open(tmp, "w") as f:
                json.dump(copia, f, ensure_ascii=False)
            os.replace(tmp, ESTADO)

    def trabajando(self):
        return self.e.get("fase") in EN_CURSO

    def ver(self):
        with self.lock:
            d = dict(self.e)
        d.pop("pid", None)
        d["version_uhd"] = VERSION
        d["carpeta"] = RAIZ
        d["espera_total"] = ESPERA_APAGADO
        if d.get("fase") == "espera":
            d["faltan_s"] = max(0, round(ESPERA_APAGADO - (time.time() - d.get("t_fase", 0))))
        d["trabajando"] = self.trabajando()
        return d

    def accion(self, b):
        a = b.get("accion")
        if a == "comprobar":
            self.comprobar(b.get("addr") or "")
        elif a == "flashear":
            self.flashear(forzar=bool(b.get("forzar")), confirmado=bool(b.get("confirmado")))
        elif a == "ya_encendido":                    # el usuario ya hizo el apagado: comprobar sin esperar
            with self.lock:
                if self.e.get("fase") not in CICLO:
                    raise ValueError("Ahora no hay un reinicio pendiente.")
                self.ver_hilo += 1
                self._poner(fase="arrancando")
            threading.Thread(target=self._verificar, args=(self.ver_hilo,), daemon=True).start()
        elif a == "cancelar":
            with self.lock:
                if self.e.get("fase") not in CICLO:
                    raise ValueError("Esta operación no se puede cancelar.")
                self.ver_hilo += 1
                self._poner(fase="nada")
        else:
            raise ValueError("Acción no válida.")
        return self.ver()

    # ---------------------------------------------------------------- 1. comprobar
    def comprobar(self, addr):
        addr = addr.strip()
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", addr) or any(int(x) > 255 for x in addr.split(".")):
            raise ValueError("Dirección IP del X300 no válida (por ejemplo, 192.168.10.2).")
        with self.lock:
            if self.trabajando():
                raise ValueError("Ya hay una operación en curso.")
            ocupado = programas_usando_usrp()
            if ocupado:
                raise ValueError(f"Otro programa está usando el X300 ({', '.join(ocupado)}): detenlo antes.")
            self.e = dict(fase="buscando", addr=addr, t_fase=time.time())
            self._poner(txt="Buscando el equipo…")

        def hilo():
            try:
                self._poner(**self._examinar(addr))
            except Exception as x:
                self._poner(fase="error", error=f"{type(x).__name__}: {x}")
        threading.Thread(target=hilo, daemon=True).start()

    def _correr(self, prog, *args, limite=60):
        r = subprocess.run([os.path.join(UHD, "bin", prog), *args], env=entorno(), text=True, errors="replace",
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limite)
        return r.returncode, r.stdout

    def _examinar(self, addr):
        """Estado completo del equipo: red -> modelo -> ¿se abre con este UHD?"""
        base = dict(fase="error", error=None, ayuda=None, equipo=None, compat=None, detalle=None, pct=None, txt=None)
        if not (ping(addr) or ping(addr, 2)):
            return dict(base, error=f"El X300 no responde en {addr}.", ayuda="red")
        self._poner(txt="Leyendo el modelo…")
        try:
            _, sal = self._correr("uhd_find_devices", f"--args=type=x300,addr={addr}", limite=40)
        except subprocess.TimeoutExpired:
            return dict(base, error="El equipo no contestó al buscarlo.", ayuda="red")
        eq = {k: m.group(1).strip() for k in ("serial", "name", "product", "fpga", "type")
              if (m := re.search(rf"^\s*{k}:\s*(\S.*)$", sal, re.M))}
        if not eq.get("type"):
            return dict(base, error="Hay red con el equipo, pero UHD no lo reconoce o lo tiene abierto otro programa.",
                        ayuda="ocupado", detalle=sal[-1500:])
        eq["addr"] = addr
        self._poner(txt="Abriendo el equipo con UHD " + VERSION + "…", equipo=eq)
        try:
            rc, sal = self._correr("uhd_usrp_probe", f"--args=type=x300,addr={addr}", limite=90)
        except subprocess.TimeoutExpired:
            return dict(base, equipo=eq, error="El equipo no respondió al abrirlo.", ayuda="red")
        if rc == 0:
            for k, pat in (("fpga_version", r"FPGA Version:\s*([\d.]+)"), ("fw_version", r"FW Version:\s*([\d.]+)"),
                           ("fpga_hash", r"FPGA git hash:\s*(\S+)")):
                m = re.search(pat, sal)
                if m:
                    eq[k] = m.group(1)
            return dict(base, fase="comprobado", equipo=eq, compat="ok")
        if es_fpga_distinta(sal):
            lineas = [l.strip() for l in sal.splitlines() if es_fpga_distinta(l)]
            return dict(base, fase="comprobado", equipo=eq, compat="distinta", detalle="\n".join(lineas[:3]))
        return dict(base, equipo=eq, error="UHD no pudo abrir el equipo por otro motivo (no es la versión de la FPGA).",
                    ayuda="otro", detalle=sal[-1500:])

    # ---------------------------------------------------------------- 2. grabar la FPGA
    def flashear(self, forzar=False, confirmado=False):
        with self.lock:
            e = self.e
            if self.trabajando():
                raise ValueError("Ya hay una operación en curso.")
            reintento = e.get("fase") == "error" and e.get("ayuda") == "reintentar"
            if not reintento and (e.get("fase") != "comprobado" or e.get("antiguo") or
                                  time.time() - e.get("t_fase", 0) > 900):
                raise ValueError("Primero pulsa «Comprobar el USRP».")
            if not confirmado:
                raise ValueError("Marca la casilla de confirmación antes de actualizar.")
            if e.get("compat") == "ok" and not forzar:
                raise ValueError("La FPGA ya es compatible: no hace falta actualizarla.")
            eq = e.get("equipo") or {}
            modelo = (eq.get("product") or "").lower()
            modelo = "x310" if modelo == "ni-2974" else modelo
            if modelo not in ("x300", "x310"):
                raise ValueError("No se pudo leer el modelo del equipo (X300 o X310): no se graba a ciegas.")
            # se conserva el tipo que tiene (HG: 1 GbE + 10 GbE; XG: 2 × 10 GbE), para no perder la conexión de red
            tipo = eq.get("fpga") if eq.get("fpga") in ("HG", "XG") else "HG"
            imagen = f"usrp_{modelo}_fpga_{tipo}.bit"
            if not imagen_sana(imagen):
                raise ValueError(f"La imagen {imagen} falta o está dañada: vuelve a ejecutar instalar.sh.")
            ocupado = programas_usando_usrp()
            if ocupado:
                raise ValueError(f"Otro programa está usando el X300 ({', '.join(ocupado)}): detenlo antes.")
            if not (ping(e["addr"]) or ping(e["addr"], 2)):
                raise ValueError("El X300 dejó de responder: revisa el cable y vuelve a comprobar.")
            ruta = os.path.join(LOGS, time.strftime("flash_%Y%m%d_%H%M%S.log"))
            # sin ruta de archivo: UHD elige la imagen por el modelo que él mismo detecta
            args = [os.path.join(UHD, "bin", "uhd_image_loader"), f"--args=type=x300,addr={e['addr']},fpga={tipo}"]
            with open(ruta, "w") as log:
                self.proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                             start_new_session=True, env=entorno())
            self._poner(fase="flasheando", pid=self.proc.pid, log=ruta, pct=0, imagen=imagen, error=None, ayuda=None,
                        detalle=None, antiguo=False, txt="Grabando la imagen…")
            self._no_suspender(self.proc.pid)
        threading.Thread(target=self._vigilar_flash, daemon=True).start()

    def _no_suspender(self, pid):
        """Pide al sistema no suspender mientras viva el grabador. Si no se puede, la grabación sigue igual."""
        if not shutil.which("systemd-inhibit"):
            return
        try:
            subprocess.Popen(["systemd-inhibit", "--what=sleep:idle:handle-lid-switch", "--who=Analizador D2C Starlink",
                              "--why=Grabando la FPGA del USRP", "tail", f"--pid={pid}", "-f", "/dev/null"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            pass

    def _grabador_vivo(self):
        if self.proc is not None:
            return self.proc.poll() is None
        return any("uhd_image_loader" in x for x in _cmdline(self.e.get("pid") or 0))

    def _vigilar_flash(self):
        ruta = self.e.get("log") or ""

        def leer():
            try:
                return open(ruta, errors="replace").read().replace("\r", "\n")
            except OSError:
                return ""
        while True:
            vivo = self._grabador_vivo()             # antes de leer: así la última lectura ve la salida completa
            t = leer()
            p = re.findall(r"FPGA image:\s*(\d+)%", t)
            if p and int(p[-1]) != self.e.get("pct"):
                self._poner(pct=int(p[-1]))
            if not vivo:
                break
            time.sleep(0.5)
        self.proc = None
        if "Power-cycle the USRP" in t:              # última línea del grabador: solo sale si todo fue bien
            self._poner(fase="apagar", pct=100, txt=None, pid=None)
            self._iniciar_ciclo()
        else:
            cola = "\n".join(l for l in t.splitlines() if l.strip() and "FPGA image:" not in l)[-1500:]
            self._poner(fase="error", pid=None, error="La grabación no terminó bien.", ayuda="reintentar", detalle=cola)

    # ---------------------------------------------------------------- 3. apagar, esperar 10 s, encender y verificar
    def _iniciar_ciclo(self):
        with self.lock:
            self.ver_hilo += 1
            n = self.ver_hilo
        threading.Thread(target=self._ciclo, args=(n,), daemon=True).start()

    def _ciclo(self, n):
        """Sigue el apagado y el encendido por la red: el equipo deja de responder y luego vuelve."""
        addr, fallos, exitos = self.e.get("addr"), 0, 0
        while n == self.ver_hilo:
            t0 = time.time()
            vivo = ping(addr)
            fallos, exitos = (0, exitos + 1) if vivo else (fallos + 1, 0)
            with self.lock:
                if n != self.ver_hilo:
                    return
                fase = self.e.get("fase")
                if fase == "apagar" and fallos >= 3:
                    self._poner(fase="espera", aviso=None)
                elif fase == "espera":
                    if exitos >= 2:                  # volvió antes de los 10 s
                        self._poner(fase="apagar", aviso="Se encendió antes de 10 segundos. Apágalo otra vez y espera.")
                    elif time.time() - self.e["t_fase"] >= ESPERA_APAGADO:
                        self._poner(fase="encender")
                elif fase == "encender" and exitos >= 2:
                    self._poner(fase="arrancando")
                    break
            time.sleep(max(0.0, 1.0 - (time.time() - t0)))
        if n == self.ver_hilo:
            self._verificar(n)

    def _verificar(self, n):
        r = {}
        for intento in range(4):                     # recién encendido puede tardar unos segundos en estar listo
            time.sleep(5)
            if n != self.ver_hilo:
                return
            self._poner(fase="verificando", txt="Abriendo el equipo…")
            try:
                r = self._examinar(self.e["addr"])
            except Exception as x:
                r = dict(fase="error", error=f"{type(x).__name__}: {x}")
            if r.get("fase") == "comprobado":
                break
        if n != self.ver_hilo:
            return
        if r.get("compat") == "ok":
            r["fase"] = "fin"
        elif r.get("compat") == "distinta":
            r.update(fase="error", error="El X300 sigue con la FPGA anterior.", ayuda="no_aplicada")
        self._poner(**r)

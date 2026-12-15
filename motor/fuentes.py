"""Fuentes de muestras para el analizador: bloques crudos de 1 s (x, fs, fc, t_utc).

- FuenteArchivo: grabaciones del Grabador IQ (.iq + .json; sc16 / sc8 / cf32). Reproduce al ritmo real
  (vel=1), mas rapido (vel>1) o sin pausa (vel=0). Un hilo lee del disco por adelantado (2 s) mientras se
  procesa el bloque anterior; suelta la cache (poca RAM). Si el disco no da abasto (HDD ~45 MB/s y la
  grabacion de 15.36 Msps sc16 pide 61 MB/s), la reproduccion va mas lenta que el tiempo real: t_lectura
  lo dice.
- FuenteUSRP: X300 en vivo, SOLO RECEPCION. Reloj maestro 184.32 MHz y una tasa LTE (5.76 ... 23.04 Msps)
  que cubra el canal D2C y la celda terrestre de referencia a la vez (referencia automatica: 15.36 Msps).
"""
import json
import os
import queue
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np

TASAS_X300 = (5.76e6, 7.68e6, 11.52e6, 15.36e6, 23.04e6)    # 184.32 MHz / (32, 24, 16, 12, 8)


def _utc(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


class FuenteArchivo:
    def __init__(self, ruta, t0=0.0, vel=1.0, dur=None):
        self.ruta = os.path.abspath(os.path.expanduser(ruta))
        js = os.path.splitext(self.ruta)[0] + ".json"
        meta = json.load(open(js)) if os.path.exists(js) else {}
        self.meta = meta
        self.fmt = meta.get("formato") or ("cf32" if self.ruta.endswith(".cf32") else "sc16")
        self.fs = float(meta.get("tasa_muestreo_sps") or meta.get("fs") or 20e6)
        self.fc = float(meta.get("frecuencia_real_hz") or meta.get("frecuencia_central_hz") or meta.get("fc_hz"))
        self.inicio = _utc(meta.get("hora_inicio_utc", "")) or datetime.now(timezone.utc)
        self.bps = {"sc16": 4, "sc8": 2, "cf32": 8}[self.fmt]
        self.fd = os.open(self.ruta, os.O_RDONLY)
        self.n = os.fstat(self.fd).st_size // self.bps
        self.duracion = self.n / self.fs
        self.vel = vel
        self.t0 = float(t0)
        self.dur = dur
        self.desc = f"grabación {os.path.basename(self.ruta)}"
        self.overflows = self.perdidos = 0
        self.t_lectura = 0.0           # s que tardo el disco en dar el ultimo bloque
        self.mb_s = self.fs * self.bps / 1e6

    def cubre(self, f, ancho):
        return abs(f - self.fc) + ancho / 2 <= self.fs / 2

    def _leer(self, a, m):
        raw = os.pread(self.fd, m * self.bps, a * self.bps)
        try:
            os.posix_fadvise(self.fd, a * self.bps, m * self.bps, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass
        if self.fmt == "cf32":
            return np.frombuffer(raw, np.complex64).copy()
        v = np.frombuffer(raw, np.int16 if self.fmt == "sc16" else np.int8).astype(np.float32)
        v *= np.float32(1.0 / (32768.0 if self.fmt == "sc16" else 128.0))
        return v.view(np.complex64)          # I,Q intercalados = complex64 (sin copia)

    def bloques(self, parar=lambda: False):
        m = int(round(self.fs))
        ini = int(self.t0)
        fin = int(self.duracion) if self.dur is None else min(int(self.duracion), int(self.t0 + self.dur))
        cola = queue.Queue(maxsize=2)

        def lector():
            for i in range(ini, fin):
                if parar():
                    break
                t = time.time()
                x = self._leer(i * m, m)
                cola.put((i, x, time.time() - t))
            cola.put(None)
        threading.Thread(target=lector, daemon=True).start()
        t_wall0 = time.time()
        while not parar():
            item = cola.get()
            if item is None:
                break
            i, x, self.t_lectura = item
            if self.vel > 0:
                espera = (i - ini) / self.vel - (time.time() - t_wall0)
                if espera > 0:
                    time.sleep(espera)
            yield x, self.fs, self.fc, self.inicio + timedelta(seconds=i)

    def cerrar(self):
        os.close(self.fd)


class FuenteUSRP:
    """X300 en vivo, SOLO RX (modulo uhd de UHD 4.10).

    - Bloques de exactamente 1 s con la cuenta de muestras del propio USRP (time_spec): si hay un overflow, las
      muestras perdidas se rellenan con ceros, asi la temporizacion de los bloques siguientes no se corre.
    - El LO se pone FUERA de la banda recibida (desplazamiento con el DDC): el pico de DC y la imagen de IQ
      no caen sobre el canal D2C ni sobre la referencia.
    """

    def __init__(self, args, f_lo, f_hi, ganancia, antena="RX2", subdev=""):
        import uhd
        self.uhd = uhd
        span = f_hi - f_lo
        self.fs = next((r for r in TASAS_X300 if r * 0.9 >= span), None) or next((r for r in TASAS_X300 if r >= span), None)
        if self.fs is None:
            raise ValueError(f"No cabe {span/1e6:.1f} MHz en una tasa del X300 por 1 GbE: quita la referencia")
        self.fc = (f_lo + f_hi) / 2
        a = args if "master_clock_rate" in args else args + ",master_clock_rate=184.32e6"
        self.usrp = uhd.usrp.MultiUSRP(a)
        if subdev:
            self.usrp.set_rx_subdev_spec(uhd.usrp.SubdevSpec(subdev))
        self.usrp.set_rx_rate(self.fs, 0)
        self.fs = float(self.usrp.get_rx_rate(0))             # la tasa real que acepto el equipo
        self.lo_off = -(self.fs / 2 + 2e6)                   # LO 2 MHz por debajo del borde inferior
        self.usrp.set_rx_freq(uhd.types.TuneRequest(self.fc, self.lo_off), 0)
        self.usrp.set_rx_gain(ganancia, 0)
        self.usrp.set_rx_antenna(antena, 0)
        self.ganancia = float(self.usrp.get_rx_gain(0))
        st = uhd.usrp.StreamArgs("fc32", "sc16")
        st.channels = [0]
        self.rx = self.usrp.get_rx_stream(st)
        self.cola = queue.Queue(maxsize=3)       # como mucho 3 s en memoria
        self.overflows = self.perdidos = 0
        self.desc = (f"X300 en vivo ({args}), {self.fs/1e6:.2f} Msps a {self.fc/1e6:.3f} MHz, "
                     f"ganancia {self.ganancia:g} dB, antena {antena}")
        self.duracion = None
        self.t_lectura = 0.0
        self._parar = False

    def cubre(self, f, ancho):
        return abs(f - self.fc) + ancho / 2 <= self.fs / 2

    def _hilo(self):
        uhd = self.uhd
        n = int(round(self.fs))
        cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
        cmd.stream_now = False
        cmd.time_spec = self.usrp.get_time_now() + uhd.types.TimeSpec(0.2)
        self.rx.issue_stream_cmd(cmd)
        md = uhd.types.RXMetadata()
        buf = np.zeros((1, self.rx.get_max_num_samps() * 8), np.complex64)
        t0 = None                 # hora UTC de la primera muestra
        ts0 = None                # time_spec (s) de la primera muestra
        cuenta = 0                # muestras entregadas (incluidos los ceros de relleno)
        blk, got, i = np.zeros(n, np.complex64), 0, 0
        while not self._parar:
            k = self.rx.recv(buf, md, 1.0)
            if md.error_code == uhd.types.RXMetadataErrorCode.overflow:
                self.overflows += 1
                continue
            if md.error_code != uhd.types.RXMetadataErrorCode.none or k == 0:
                continue
            ts = md.time_spec.get_real_secs()
            if ts0 is None:
                ts0, t0 = ts, datetime.now(timezone.utc)
            hueco = int(round((ts - ts0) * self.fs)) - cuenta     # muestras perdidas en un overflow
            datos = buf[0, :k]
            if hueco > 0:
                datos = np.concatenate([np.zeros(min(hueco, 2 * n), np.complex64), datos])
            elif hueco < 0:                                      # no deberia pasar: descartar lo repetido
                datos = datos[-hueco:]
            cuenta += len(datos)
            while len(datos):
                c = min(len(datos), n - got)
                blk[got:got + c] = datos[:c]
                got += c
                datos = datos[c:]
                if got == n:                                     # el sobrante pasa al bloque siguiente
                    try:
                        self.cola.put_nowait((blk, self.fs, self.fc, t0 + timedelta(seconds=i)))
                    except queue.Full:
                        self.perdidos += 1        # procesado atrasado: se descarta (el lazo se reengancha)
                    blk, got, i = np.zeros(n, np.complex64), 0, i + 1
        self.rx.issue_stream_cmd(uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont))

    def bloques(self, parar=lambda: False):
        th = threading.Thread(target=self._hilo, daemon=True)
        th.start()
        while not parar():
            try:
                yield self.cola.get(timeout=2.0)
            except queue.Empty:
                if not th.is_alive():
                    break
                continue
        self._parar = True
        th.join(3)

    def cerrar(self):
        self._parar = True

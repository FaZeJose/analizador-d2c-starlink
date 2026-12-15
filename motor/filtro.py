"""Extraccion de bandas y filtro adaptativo en el dominio de la frecuencia (una FFT por bloque de 1 s).

- extraer(X, ...): de la FFT de un bloque de 1 s (bins de 1 Hz) saca una banda centrada en f con la tasa pedida.
  Al ser bloques de 1 s y desplazamientos enteros en Hz, la fase es continua entre bloques.
- FiltroAdaptativo: borra (pone a cero) las partes del canal donde otra portadora mas fuerte lo pisa
  (p. ej. la terrestre EARFCN 1000 encima de la D2C 950). No hay corte fijo: se decide cada segundo por
  subbandas de 60 kHz comparando con el nivel tipico del canal, con memoria e histeresis.
- espectrograma(x, ...): filas de espectro de todo lo recibido cada 250 ms (cascada de la interfaz).
"""
import numpy as np
import os
from scipy import fft as F

_W = os.cpu_count() or 4

SUB = 60e3            # ancho de cada subbanda de decision
_TW = {}


def _divisor(N):
    """Divisor de N cercano a sqrt(N) (para la FFT en dos pasos)."""
    r = int(N ** 0.5)
    for d in range(r, max(1, r // 4), -1):
        if N % d == 0:
            return d
    return None


def fft_bloque(x):
    """FFT de un bloque largo (1 s) repartida entre los nucleos: algoritmo de cuatro pasos
    (N = N1*N2: FFT por columnas, giro, FFT por filas). La FFT 1-D de scipy usa un solo hilo:
    con 15.36 M muestras tarda ~0.55 s; asi, ~0.17 s. Mismo resultado (error relativo ~3e-7)."""
    N = len(x)
    N1 = _divisor(N) if N >= 1 << 20 else None
    if N1 is None or N1 < 256:
        return F.fft(x, workers=_W)
    N2 = N // N1
    if N not in _TW:
        _TW.clear()
        k1 = np.arange(N1, dtype=np.int64)[:, None]
        n2 = np.arange(N2, dtype=np.int64)[None, :]
        _TW[N] = np.exp(-2j * np.pi * ((k1 * n2) % N) / N).astype(np.complex64)
    B = F.fft(x.reshape(N1, N2), axis=0, workers=_W)      # x[N2*n1 + n2] -> B[k1, n2]
    B *= _TW[N]
    C = F.fft(B, axis=1, workers=_W, overwrite_x=True)      # -> C[k1, k2] = X[k1 + N1*k2]
    return np.ascontiguousarray(C.T).reshape(-1)


def espectrograma(x, fs, filas=4, nfft=2048, prom=8, bins=512):
    """Cascada: `filas` espectros por bloque (cada 1/filas s) de todo lo recibido, en dB, `bins` puntos
    (de -fs/2 a fs/2; nfft debe ser multiplo de bins). Cada fila promedia `prom` FFT de nfft repartidas en su
    intervalo (barato: ~2 ms por bloque)."""
    n = len(x) // filas
    ven = np.hanning(nfft).astype(np.float32)
    out = []
    for i in range(filas):
        ini = i * n + (np.arange(prom) * ((n - nfft) // prom))
        S = x[ini[:, None] + np.arange(nfft)] * ven
        P = (np.abs(np.fft.fftshift(F.fft(S, axis=1, workers=_W), axes=1)) ** 2).mean(0)
        P = P.reshape(bins, nfft // bins).mean(1)          # nfft multiplo de bins: todo el ancho
        out.append(10 * np.log10(P / (nfft * float((ven ** 2).sum())) + 1e-20))
    return out


def piso_re_dbfs(filas, fs, nfft=2048, pct=10):
    """Piso de ruido por RE (dBFS, misma escala que el RSRP) desde la cascada de todo lo recibido: percentil bajo
    de los bins (las partes sin portadoras). Sirve cuando el canal esta lleno por una celda fuerte (terrestre).
    Fila en dB = PSD * fs/nfft; por RE = PSD * 15 kHz * 128."""
    m = np.mean(np.asarray(filas, dtype=float), axis=0)
    return float(np.percentile(m, pct) + 10 * np.log10(nfft * 15e3 * 128 / fs))


_IDX = {}


def _k(M):
    """Indices fftfreq enteros (cacheados)."""
    if M not in _IDX:
        if len(_IDX) > 6:
            _IDX.clear()
        _IDX[M] = np.fft.fftfreq(M, 1.0 / M).astype(np.int64)
    return _IDX[M]


def extraer(X, fs_x, fc_x, f, fs_out, parcial=False):
    """Banda de fs_out (Hz) centrada en f, desde la FFT X (largo = fs_x, 1 s) de una senal centrada en fc_x.
    Devuelve el espectro de la banda (orden fftfreq, largo fs_out). parcial=True: lo que caiga fuera de lo
    recibido queda en cero (p. ej. un canal de 10 MHz en una grabacion que corta su borde)."""
    N = len(X)
    M = int(round(fs_out * N / fs_x))
    s = int(round((f - fc_x) * N / fs_x))
    k = _k(M)
    if abs(s) + M / 2 > N / 2:
        if not parcial or abs(s) >= N / 2:
            raise ValueError("la banda pedida no cabe en lo recibido")
        i = s + k
        return np.where(np.abs(i) < N // 2, X[i % N], 0).astype(np.complex64) * np.float32(M / N)
    return X[(s + k) % N] * np.float32(M / N)


def a_tiempo(Y):
    return F.ifft(Y, workers=_W).astype(np.complex64)


def centro_192(Y, fs):
    """Desde el espectro del canal (tasa fs, orden fftfreq, bins de 1 Hz) a 1.92 Msps: bins centrales
    +-0.96 MHz (diezmado exacto)."""
    M = len(Y)
    m = int(round(1.92e6 * M / fs))
    k = _k(m)
    Yc = Y[k % M] * np.float32(m / M)
    # bordes suaves (+-0.93..0.96 MHz) para no crear ecos
    f = np.abs(k) * (fs / M)
    Yc = Yc * np.clip((0.96e6 - f) / 30e3, 0, 1).astype(np.float32)
    return F.ifft(Yc, workers=_W).astype(np.complex64)


class FiltroAdaptativo:
    def __init__(self, fs, ocupado, umbral_db=8.0, memoria=0.7, margen=30e3, manual=None, proteger_centro=True,
                 activo=True):
        self.fs = fs
        self.ocupado = ocupado          # mitad del ancho ocupado (PRB * 90 kHz)
        self.activo = activo            # False: solo mide (no borra nada)
        self.umbral = umbral_db
        self.memoria = memoria
        self.margen = margen
        self.manual = manual            # lista [(f_lo, f_hi)] Hz a borrar siempre (opcional)
        self.proteger = proteger_centro
        self.psd = None                 # 256 puntos (dB lineal) para mostrar
        self.sub = None                 # potencia por subbanda (lineal, con memoria)
        self.mascara = None
        self.cortes = []
        self.ref_db = None

    def actualizar(self, Y):
        """Y: espectro del canal (orden fftfreq, largo = fs con bins de 1 Hz)."""
        M = len(Y)
        P = np.fft.fftshift(np.abs(Y) ** 2)
        f = (np.arange(M) - M // 2) * (self.fs / M)
        # PSD para mostrar (256 puntos)
        k = M // 256
        ps = P[: 256 * k].reshape(256, k).mean(1)
        self.f_psd = f[: 256 * k].reshape(256, k).mean(1)
        self.psd = ps if self.psd is None else self.memoria * self.psd + (1 - self.memoria) * ps
        bordes = np.arange(-self.ocupado, self.ocupado + 1, SUB)
        i0 = ((bordes[:-1] + self.fs / 2) * M / self.fs).astype(int)
        w = int(SUB * M / self.fs)
        sub = np.array([P[i:i + w].mean() for i in i0])
        self.sub = sub if self.sub is None else self.memoria * self.sub + (1 - self.memoria) * sub
        pdb = 10 * np.log10(self.sub + 1e-30)
        # subbandas sin datos (fuera de lo recibido: canal cortado por la grabacion): no cuentan ni se cortan
        hay = sub > 0
        ref = float(np.percentile(pdb[hay], 25)) if hay.any() else -300.0   # nivel tipico del canal: percentil 25
        self.ref_db = ref if hay.any() else None
        malo = (pdb > ref + self.umbral) & hay & self.activo
        if self.mascara is not None and len(self.mascara) == len(malo):
            malo = malo | (self.mascara & (pdb > ref + self.umbral - 3) & hay & self.activo)
        if self.proteger:   # el centro (+-0.54 MHz: PSS/SSS/PBCH) solo si esta MUY pisado
            c = (bordes[:-1] + SUB / 2 > -540e3) & (bordes[:-1] + SUB / 2 < 540e3)
            malo[c] = malo[c] & (pdb[c] > ref + self.umbral + 10)
        self.mascara = malo
        cortes, i = [], 0
        while i < len(malo):
            if malo[i]:
                j = i
                while j + 1 < len(malo) and malo[j + 1]:
                    j += 1
                lo, hi = bordes[i] - self.margen, bordes[j + 1] + self.margen
                if j + 1 == len(malo):
                    hi = self.fs / 2
                if i == 0:
                    lo = -self.fs / 2
                cortes.append((float(lo), float(hi)))
                i = j + 1
            else:
                i += 1
        if self.manual:
            cortes += [tuple(map(float, c)) for c in self.manual]
        self.cortes = cortes
        return cortes

    def aplicar(self, Y):
        """Pone a cero las bandas marcadas (bordes suaves de 10 kHz). Y en orden fftfreq."""
        if not self.cortes:
            return Y
        M = len(Y)
        f = _k(M) * (self.fs / M)
        H = np.ones(M, np.float32)
        for lo, hi in self.cortes:
            d = np.minimum(f - lo, hi - f)                  # >0 dentro de la banda a borrar
            H *= np.clip(0.5 - d / 10e3, 0, 1).astype(np.float32)
        return Y * H

    def resumen(self):
        if self.psd is None:
            return None
        return dict(f_mhz=[round(v / 1e6, 4) for v in self.f_psd],
                    db=[round(float(v), 1) for v in 10 * np.log10(self.psd + 1e-30)],
                    cortes_mhz=[[round(a / 1e6, 3), round(b / 1e6, 3)] for a, b in self.cortes],
                    ref_db=None if self.ref_db is None else round(self.ref_db, 1))

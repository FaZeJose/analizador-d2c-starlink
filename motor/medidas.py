"""Medidas sobre la senal limpia a 1.92 Msps (centro del canal: PSS/SSS/PBCH).

- Busqueda (buscar): N_id2, CFO y posicion de las celdas presentes, maximizando la PSR de la PSS plegada.
- PCI: SSS de los 168 N_id1 justo antes de cada PSS (y si es subtrama 0 o 5).
- CFO absoluto: fase SSS->PSS (sin ambiguedad en +-7 kHz); CFO fino: fase entre PSS (cada 5 ms).
- Lazo de seguimiento con estado entre bloques: temporizacion sub-muestra, CFO, deriva.
- RSRP y SNR por RE a partir de la PSS (dBFS; analizador.py los pasa a dBm con el piso de ruido).
"""
import collections
import os

import numpy as np
from scipy import fft as F

_W = os.cpu_count() or 4
FS = 1.92e6
MT = 9600               # media trama (5 ms) a 1.92 Msps
SIMB = 137              # simbolo (CP normal, simbolos 1..6) a 1.92 Msps
_K62 = np.r_[np.arange(-31, 0), np.arange(1, 32)]


def _a_tiempo(d):
    X = np.zeros(128, complex)
    X[_K62 % 128] = d
    return (np.fft.ifft(X) * np.sqrt(128)).astype(np.complex64)     # energia = 62


def pss_t(nid2):
    u = (25, 29, 34)[nid2]
    n = np.arange(62)
    d = np.where(n < 31, np.exp(-1j * np.pi * u * n * (n + 1) / 63), np.exp(-1j * np.pi * u * (n + 1) * (n + 2) / 63))
    return _a_tiempo(d)


def _mseq(taps, n=31):
    x = [0, 0, 0, 0, 1]
    for i in range(n - 5):
        x.append(sum(x[i + t] for t in taps) % 2)
    return 1 - 2 * np.array(x[:n])


_ST, _CT, _ZT = _mseq([0, 2]), _mseq([0, 3]), _mseq([0, 1, 2, 4])


def sss_d(pci, sf5=False):
    n1, n2 = pci // 3, pci % 3
    qp = n1 // 30
    q = (n1 + qp * (qp + 1) // 2) // 30
    mp = n1 + q * (q + 1) // 2
    m0 = mp % 31
    m1 = (m0 + mp // 31 + 1) % 31
    n = np.arange(31)
    s0, s1 = _ST[(n + m0) % 31], _ST[(n + m1) % 31]
    c0, c1 = _CT[(n + n2) % 31], _CT[(n + n2 + 3) % 31]
    z0, z1 = _ZT[(n + m0 % 8) % 31], _ZT[(n + m1 % 8) % 31]
    d = np.zeros(62)
    if not sf5:
        d[0::2], d[1::2] = s0 * c0, s1 * c1 * z0
    else:
        d[0::2], d[1::2] = s1 * c0, s0 * c1 * z1
    return d


def sss_t(pci, sf5=False):
    return _a_tiempo(sss_d(pci, sf5))


_PSS = [pss_t(i) for i in range(3)]
_SSS_TAB = {}


def tabla_sss(nid2):
    """Matriz (168*2, 128) conj de las SSS de todos los N_id1 para un N_id2 (fila 2*n1+sf5)."""
    if nid2 not in _SSS_TAB:
        m = np.zeros((336, 128), np.complex64)
        for n1 in range(168):
            m[2 * n1] = np.conj(sss_t(3 * n1 + nid2, False))
            m[2 * n1 + 1] = np.conj(sss_t(3 * n1 + nid2, True))
        _SSS_TAB[nid2] = m
    return _SSS_TAB[nid2]


def desrotar(x, cfo, n0=0):
    n = np.arange(len(x), dtype=np.float64) + n0
    return x * np.exp(-2j * np.pi * ((cfo / FS) * n % 1.0)).astype(np.complex64)


_PF = {}


def _pss_f(n, nid2):
    if (n, nid2) not in _PF:
        if len(_PF) > 12:
            _PF.clear()
        P = np.zeros(n, np.complex64)
        P[:128] = _PSS[nid2]
        _PF[(n, nid2)] = np.conj(F.fft(P, workers=_W))
    return _PF[(n, nid2)]


def correlar(y, nid2, circular=False):
    """Correlacion de y (ya desrotado) con la PSS; c[k] = sum y[k+m] conj(p[m]).
    circular=False rellena hasta un largo de FFT rapido (y recorta al largo de y)."""
    n = len(y) if circular else F.next_fast_len(len(y) + 128)
    Y = F.fft(y, n, workers=_W)
    return F.ifft(Y * _pss_f(n, nid2), workers=_W)[:len(y)]


def ventanas(x, n0, inicios, cfo, largo=128):
    """Trozos x[k:k+largo] (k relativo al bloque) ya desrotados con el CFO (fase absoluta, n0 = muestra
    absoluta del inicio del bloque). inicios: array de enteros de cualquier forma."""
    ini = np.clip(np.asarray(inicios, dtype=np.int64), 0, len(x) - largo)
    idx = ini[..., None] + np.arange(largo)
    # rotacion separable: exp(-j2pi f (n0 + ini + m)/FS) = A(ini) * B(m)
    A = np.exp(-2j * np.pi * (((cfo / FS) * (ini + n0).astype(np.float64)) % 1.0)).astype(np.complex64)
    B = np.exp(-2j * np.pi * (((cfo / FS) * np.arange(largo)) % 1.0)).astype(np.complex64)
    return x[idx] * (A[..., None] * B)


def buscar(x, rango=15000, paso=2000, psr_min=7.0, max_nid2=3, excluir=(), ventana=MT * 40):
    """Busca TODAS las celdas (PSS) en x (1.92 Msps): lista de dict(nid2, cfo, k0, psr), de mayor a menor.
    excluir: [(nid2, k0)] ya seguidas (no se repiten)."""
    seg = x[:ventana]
    cfos = np.arange(-rango, rango + 1, paso, dtype=float)
    M = np.zeros((3, len(cfos), MT))
    Y0 = F.fft(seg, workers=_W)
    df = FS / len(seg)
    for i, c in enumerate(cfos):
        Y = np.roll(Y0, -int(round(c / df)))          # desrotar = desplazar el espectro (correlacion circular)
        for nid2 in range(3):
            e = np.abs(F.ifft(Y * _pss_f(len(seg), nid2), workers=_W)) ** 2
            M[nid2, i] = e.reshape(-1, MT).sum(0)
    M /= np.median(M, axis=2, keepdims=True)
    cand = []
    for nid2 in range(3):
        A = M[nid2].copy()
        for nx, kx in excluir:
            if nx == nid2:
                idx = (np.arange(-40, 41) + int(kx)) % MT
                A[:, idx] = 0
        for _ in range(max_nid2):
            i, k = np.unravel_index(A.argmax(), A.shape)
            if A[i, k] < psr_min:
                break
            cand.append(dict(nid2=nid2, cfo=float(cfos[i]), k0=int(k), psr=float(A[i, k])))
            A[:, (np.arange(-40, 41) + k) % MT] = 0
    # afinar CFO y posicion de cada candidata (solo alrededor del pico: ventanas, sin FFT)
    lags = np.arange(-40, 41)
    for cd in cand:
        k0 = cd["k0"]
        base = (k0 + 40 + MT * np.arange(len(seg) // MT - 1)) % len(seg)
        base = base[base + 128 + 40 < len(seg)]
        mejor = (-1.0, cd["cfo"], k0)
        ini = base[:, None] - 40 + lags[None, :]
        R = seg[np.clip(ini[..., None] + np.arange(128), 0, len(seg) - 1)]          # sin desrotar
        for c in np.arange(cd["cfo"] - paso, cd["cfo"] + paso + 1, 250.0):
            # rotacion separable: exp(-j2pi c (ini + m)/FS) = A(ini) * B(m)
            A = np.exp(-2j * np.pi * ((c / FS) * ini % 1.0)).astype(np.complex64)
            B = np.exp(-2j * np.pi * ((c / FS) * np.arange(128) % 1.0)).astype(np.complex64)
            e = (np.abs(A * (R @ (B * np.conj(_PSS[cd["nid2"]])))) ** 2).sum(0)
            j = int(e.argmax())
            if e[j] > mejor[0]:
                mejor = (float(e[j]), float(c), int((k0 + lags[j]) % MT))
        cd["cfo"], cd["k0"] = mejor[1], mejor[2]
    # fuera las del borde del barrido (artefactos) y las repetidas tras afinar
    cand = [c for c in cand if abs(c["cfo"]) < rango - paso / 2]
    cand.sort(key=lambda d: -d["psr"])
    final = []
    for c in cand:
        if not any(o["nid2"] == c["nid2"] and min(abs(o["k0"] - c["k0"]), MT - abs(o["k0"] - c["k0"])) < 4 for o in final):
            final.append(c)
    return final


class Lazo:
    """Seguimiento de una celda (PSS conocida) entre bloques consecutivos de la misma fuente.
    Solo correlaciona en las posiciones previstas (barato: no hace FFT del bloque)."""

    def __init__(self, nid2, cfo, pos_abs):
        self.nid2 = nid2
        self.cfo = cfo              # Hz
        self.pos = float(pos_abs)   # muestra absoluta (1.92 Msps) de una PSS
        self.deriva = 0.0           # muestras por media trama (ajuste lento)
        self.malos = 0
        self.pci = None
        self.alias = []             # diferencias CFO(SSS) - CFO(lazo) para corregir el alias de 200 Hz
        self.alias_ok = False
        self.sss_cfo = None         # ultimo CFO absoluto medido con la SSS (Hz)
        self.psr_min = 3.0          # PSR (pico / media del piso) por 100 ms para seguir enganchado

    def _prev(self, n0, a, b):
        primero = self.pos + np.ceil((n0 + a - self.pos) / (MT + self.deriva)) * (MT + self.deriva)
        return np.arange(primero, n0 + b, MT + self.deriva) - n0

    def procesar(self, x, n0, sub=MT * 20, busq=8):
        """x: bloque a 1.92 Msps que empieza en la muestra absoluta n0. Medidas cada 100 ms."""
        out = []
        p_conj = np.conj(_PSS[self.nid2])
        off = np.arange(-busq, busq + 1)
        lejos = np.arange(60, 60 + 48, 3)              # retardos sin PSS para el piso de ruido
        for s in range(0, len(x) - 256, sub):
            fin = min(len(x) - 256, s + sub)
            prev = self._prev(n0, s, fin)
            prev = prev[(prev >= busq + 1) & (prev < len(x) - 128 - 120)]
            if len(prev) < 2:
                continue
            base = np.round(prev).astype(np.int64)
            W = ventanas(x, n0, base[:, None] + off[None, :], self.cfo)        # (nP, 17, 128)
            c = W @ p_conj                                                        # (nP, 17)
            e = np.abs(c) ** 2
            Wn = ventanas(x, n0, base[:, None] + lejos[None, :], self.cfo)
            piso = float(np.mean(np.abs(Wn @ p_conj) ** 2))                     # media sin senal = 62*N0
            acum = e.sum(0)
            k = int(acum.argmax())
            d = 0.0
            if 0 < k < len(acum) - 1:
                y0, y1, y2 = acum[k - 1], acum[k], acum[k + 1]
                den = y0 - 2 * y1 + y2
                d = 0.5 * (y0 - y2) / den if den != 0 else 0.0
            corr = off[k] + d - (base[0] - prev[0])
            psr = float(acum[k] / (len(prev) * piso))
            amp2 = float(e[:, k].mean())
            ok = psr > self.psr_min
            if ok:
                self.malos = 0
                self.pos = n0 + prev[0] + corr
                self.deriva = 0.9 * self.deriva + 0.1 * corr / max(1, len(prev))
                ph = np.unwrap(np.angle(c[:, k]))
                if len(ph) > 3:
                    pend = np.polyfit(np.arange(len(ph)) * (MT + self.deriva) / FS, ph, 1)[0] / (2 * np.pi)
                    self.cfo += 0.5 * pend
            else:
                self.malos += 1
            senal = max(amp2 - piso, 1e-30)
            p_t = float(np.mean(np.abs(x[s:fin:7]) ** 2))
            out.append(dict(n=n0 + s, pos=self.pos, cfo=self.cfo, psr=psr, ok=ok,
                            rsrp_dbfs=float(10 * np.log10(senal / 62.0 ** 2)), p_centro=p_t,
                            snr_db=float(10 * np.log10(senal / piso / 62.0))))   # SNR por RE
        return out

    def posiciones(self, n0, n, maximo=200):
        """Posiciones (relativas a n0) de las PSS previstas en un bloque de n muestras."""
        p = self._prev(n0, 0, n - 200)
        return p[p >= SIMB + 4][:maximo]

    def identificar(self, x, n0, pos, desvio=2):
        """PCI por la SSS (suma no coherente) y CFO absoluto (fase SSS->PSS) en las posiciones dadas."""
        T = tabla_sss(self.nid2)
        if desvio <= 1:
            pos = pos[:100]          # PCI ya fijo: basta medio segundo para confirmarlo
        base = np.round(pos).astype(np.int64)
        mejor = None
        for d in range(-desvio, desvio + 1):
            S = ventanas(x, n0, base + d - SIMB, self.cfo)                       # (nP, 128)
            C = np.abs(S @ T.T) ** 2
            for par in (0, 1):
                sf5 = (np.arange(len(S)) + par) % 2
                e = C[np.arange(len(S))[:, None], 2 * np.arange(168)[None, :] + sf5[:, None]].sum(0)
                if mejor is None or e.max() > mejor[0].max():
                    mejor = (e, par, d, S)
        e, par, d, S = mejor
        o = np.sort(e)
        pci = int(3 * e.argmax() + self.nid2)
        conf = float(o[-1] / max(o[-2], 1e-30))
        # CFO absoluto (sin ambiguedad en +-7 kHz): fase entre SSS y PSS (137 muestras)
        P = ventanas(x, n0, base + d, self.cfo) @ np.conj(_PSS[self.nid2])
        s_ref = np.array([np.conj(sss_t(pci, False)), np.conj(sss_t(pci, True))])
        cs = np.einsum("ij,ij->i", S, s_ref[(np.arange(len(S)) + par) % 2])
        acc = np.sum(np.conj(cs) * P)
        self.sss_cfo = float(self.cfo + np.angle(acc) / (2 * np.pi * SIMB / FS))
        return pci, conf, float(np.angle(acc) / (2 * np.pi * SIMB / FS))

    def corregir_alias(self, dif, n_min=5, mad_max=80):
        """dif = CFO(SSS) - CFO(lazo). El lazo (fase entre PSS cada 5 ms) es ambiguo en multiplos de
        200 Hz: cuando varias medidas coinciden, se corrige el lazo una vez."""
        self.alias.append(dif)
        self.alias = self.alias[-9:]
        if len(self.alias) >= n_min:
            m = float(np.median(self.alias))
            mad = float(np.median(np.abs(np.array(self.alias) - m)))
            k = int(np.round(m / 200.0))
            if mad < mad_max:
                if k != 0:
                    self.cfo += 200.0 * k
                    self.alias = [v - 200.0 * k for v in self.alias]
                self.alias_ok = True

    @property
    def perdido(self):
        return self.malos >= 6


class Celda:
    """Una celda (PSS) seguida: lazo + historial de medidas acotado."""
    _sig = 0

    def __init__(self, nid2, cfo, pos, psr, t):
        Celda._sig += 1
        self.id = Celda._sig
        self.lazo = Lazo(nid2, cfo, pos)
        self.psr0 = psr
        self.desde = t
        self.pci = None
        self.votos = collections.deque(maxlen=4)
        self.hist = collections.deque(maxlen=900)       # (t, cfo, tau_us) de los ultimos 15 min
        self.ult = {}

    def tau_us(self):
        """Posicion de la PSS dentro de la media trama (us), desenvuelta respecto a la anterior."""
        t = (self.lazo.pos % MT) / FS * 1e6
        if self.hist:
            prev = self.hist[-1][2]
            t += np.round((prev - t) / 5000.0) * 5000.0
        return t

#!/usr/bin/env python3
"""Satélites Starlink Direct-to-Cell (DTC) con los elementos orbitales OFICIALES (CelesTrak, OMM/JSON) y SGP4.

  - catálogo: SOLO los satélites Direct-to-Cell (los que llevan «[DTC]» en el nombre; ~640). CelesTrak no
    tiene un grupo DTC aparte: se descarga el grupo «starlink» (todos los Starlink) y se guardan únicamente los DTC,
    en estado/catalogo/. Se actualiza solo (cada 8 h como mucho; nunca más de una vez cada 2 h, como pide CelesTrak).
    Los DTC nuevos entran solos al descargar; los que reentran salen.
  - historial DTC: de cada descarga se guardan los elementos de los satélites DTC, para que una grabación antigua se
    calcule con los elementos de la fecha más cercana (SGP4 pierde precisión con días de diferencia).
  - posiciones: SGP4 vectorizado (sgp4.api.SatrecArray, ~10 ms para 11 000 satélites) en TEME -> ECEF (GMST) ->
    latitud, longitud, altura; respecto al observador: elevación, azimut, distancia, velocidad radial, Doppler a la
    frecuencia seguida y retardo. Los satélites que SGP4 no puede propagar (reentrados, elementos viejos: el error
    «mean eccentricity is outside the range») se marcan inválidos.
  - pases: próximos pases sobre el observador (subida, culminación, bajada).
  - identificación: para cada eNB de la sesión, qué satélites DTC estaban sobre el observador y cuál explica mejor el
    Doppler residual medido (el satélite precompensa el Doppler hacia el centro de cada haz).

Números NORAD de 6 dígitos (> 339999, los Starlink más nuevos): sgp4 no los admite como etiqueta; se inicializan con
número 0 y el NORAD real se guarda aparte.
"""
import csv
import io
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
from sgp4 import omm  # noqa: E402
from sgp4.api import SatrecArray, Satrec  # noqa: E402
from sgp4.propagation import gstime  # noqa: E402

DIR = os.path.join(RAIZ, "estado", "catalogo")
ACTUAL = os.path.join(DIR, "starlink_actual.json")
META = os.path.join(DIR, "meta.json")
HIST_DTC = os.path.join(DIR, "historial_dtc.json")
# La MISMA dirección que usa Look4Sat (la app de celular), para que las dos trabajen con los mismos elementos. Trae todos
# los satélites activos; aquí se guardan solo los Direct-to-Cell.
URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=csv"
# Respaldo: Space-Track (18th Space Defense Squadron, la fuente de la que bebe CelesTrak). Cuenta gratuita; las
# credenciales se guardan SOLO en estado/catalogo/spacetrack.json (permisos 600, no se versiona).
ST_BASE = "https://www.space-track.org"
# Respaldo sin cuenta: TLE API pública (tle.ivanstanojevic.me), que replica los TLE de CelesTrak cada pocas horas.
# Se usa cuando CelesTrak no responde desde la red.
TLEAPI = "https://tle.ivanstanojevic.me/api/tle/"
ST_CRED = os.path.join(DIR, "spacetrack.json")
MIN_ENTRE_DESCARGAS = 2 * 3600       # CelesTrak limita las descargas del grupo Starlink
AUTO_CADA = 8 * 3600                 # antigüedad a partir de la cual se actualiza solo

C = 299792458.0
WE = 7.2921158553e-5                 # rad/s
A_WGS = 6378.137                     # km
F_WGS = 1 / 298.257223563
E2 = F_WGS * (2 - F_WGS)
MU = 398600.4418                     # km^3/s^2
SIG_F = 150.0                        # Hz: ruido típico del Doppler residual medido en 1 s
ELEV_SERVICIO = 15.0                 # grados: por debajo no se considera que un satélite pueda servir al observador


def leer_json(ruta, defecto=None):
    try:
        with open(ruta) as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta, datos):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(datos, f, separators=(",", ":"))
    os.replace(tmp, ruta)


def limpio(x):
    """NaN/inf -> None (JSON válido). Recorre dicts, listas y tipos numpy."""
    if isinstance(x, dict):
        return {k: limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [limpio(v) for v in x]
    if isinstance(x, (np.floating, float)):
        x = float(x)
        return x if math.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def epoca_unix(rec):
    t = datetime.fromisoformat(str(rec["EPOCH"]).replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


def es_dtc(rec):
    return bool(rec.get("_DTC")) or "DTC" in str(rec.get("OBJECT_NAME", "")).upper()


def csv_a_omm(texto):
    """CSV de CelesTrak (el formato que baja Look4Sat) -> registros OMM. Números como números, igual que en el JSON."""
    out = []
    for f in csv.DictReader(io.StringIO(texto.lstrip("\ufeff"))):
        if not f.get("NORAD_CAT_ID") or not f.get("EPOCH"):
            continue
        for k, v in f.items():
            if k in ("OBJECT_NAME", "OBJECT_ID", "EPOCH", "CLASSIFICATION_TYPE", "DATA_SOURCE") or v in (None, ""):
                continue
            try:
                f[k] = int(v) if k in ("NORAD_CAT_ID", "EPHEMERIS_TYPE", "ELEMENT_SET_NO", "REV_AT_EPOCH") else float(v)
            except (TypeError, ValueError):
                pass
        out.append(f)
    return out


def tle_a_omm(texto):
    """Texto TLE (con o sin línea de nombre) -> registros tipo OMM (los mismos campos que da CelesTrak en JSON)."""
    lineas = [l.rstrip() for l in texto.splitlines() if l.strip()]
    out, nombre = [], None
    k = 0
    while k < len(lineas):
        l = lineas[k]
        if l.startswith("1 ") and k + 1 < len(lineas) and lineas[k + 1].startswith("2 "):
            s = Satrec.twoline2rv(l, lineas[k + 1])
            jd = s.jdsatepoch + s.jdsatepochF
            ep = datetime.fromtimestamp((jd - 2440587.5) * 86400, timezone.utc)
            ano = l[9:11].strip()
            intl = (("19" if ano and int(ano) >= 57 else "20") + ano + "-" + l[11:17].strip()) if ano else ""
            out.append(dict(OBJECT_NAME=(nombre or f"NORAD {l[2:7].strip()}").strip(), OBJECT_ID=intl,
                            EPOCH=ep.strftime("%Y-%m-%dT%H:%M:%S.%f"), MEAN_MOTION=s.no_kozai * 1440 / (2 * math.pi),
                            ECCENTRICITY=s.ecco, INCLINATION=math.degrees(s.inclo), RA_OF_ASC_NODE=math.degrees(s.nodeo),
                            ARG_OF_PERICENTER=math.degrees(s.argpo), MEAN_ANOMALY=math.degrees(s.mo),
                            EPHEMERIS_TYPE=0, CLASSIFICATION_TYPE="U", NORAD_CAT_ID=int(l[2:7].strip() or 0),
                            ELEMENT_SET_NO=0, REV_AT_EPOCH=0, BSTAR=s.bstar, MEAN_MOTION_DOT=s.ndot * 1440 ** 2 / (2 * math.pi),
                            MEAN_MOTION_DDOT=0.0))
            nombre = None
            k += 2
            continue
        nombre = l[2:] if l.startswith("0 ") else l
        k += 1
    return out


def satrec(rec):
    s = Satrec()
    r = dict(rec)
    if int(r.get("NORAD_CAT_ID") or 0) > 339999:
        r["NORAD_CAT_ID"] = 0
    omm.initialize(s, r)
    return s


def jd_fr(t_unix):
    t = np.atleast_1d(np.asarray(t_unix, dtype=float))
    d = t / 86400.0 + 2440587.5
    jd = np.floor(d - 0.5) + 0.5
    return jd, d - jd


def gmst(t_unix):
    jd, fr = jd_fr(t_unix)
    return np.array([gstime(a + b) for a, b in zip(jd, fr)])


def teme_a_ecef(r, v, th):
    """r, v: (..., 3) en TEME; th: GMST (rad) con la forma de r[..., 0]. Devuelve r, v en ECEF (Tierra fija)."""
    c, s = np.cos(th), np.sin(th)
    x = c * r[..., 0] + s * r[..., 1]
    y = -s * r[..., 0] + c * r[..., 1]
    re = np.stack([x, y, r[..., 2]], axis=-1)
    vx = c * v[..., 0] + s * v[..., 1] + WE * y
    vy = -s * v[..., 0] + c * v[..., 1] - WE * x
    ve = np.stack([vx, vy, v[..., 2]], axis=-1)
    return re, ve


def geodesicas(re):
    """ECEF (km) -> latitud, longitud (grados) y altura (km) WGS84 (Bowring, 2 iteraciones)."""
    x, y, z = re[..., 0], re[..., 1], re[..., 2]
    lon = np.degrees(np.arctan2(y, x))
    p = np.hypot(x, y)
    lat = np.arctan2(z, p * (1 - E2))
    for _ in range(3):
        n = A_WGS / np.sqrt(1 - E2 * np.sin(lat) ** 2)
        h = p / np.maximum(np.cos(lat), 1e-12) - n
        lat = np.arctan2(z, p * (1 - E2 * n / (n + h)))
    n = A_WGS / np.sqrt(1 - E2 * np.sin(lat) ** 2)
    h = p / np.maximum(np.cos(lat), 1e-12) - n
    return np.degrees(lat), lon, h


def ecef_obs(lat, lon, alt_m):
    la, lo = math.radians(lat), math.radians(lon)
    n = A_WGS / math.sqrt(1 - E2 * math.sin(la) ** 2)
    h = alt_m / 1000.0
    return np.array([(n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo),
                     (n * (1 - E2) + h) * math.sin(la)])


def enu_base(lat, lon):
    la, lo = math.radians(lat), math.radians(lon)
    e = np.array([-math.sin(lo), math.cos(lo), 0.0])
    n = np.array([-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)])
    u = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    return e, n, u


def mirar(re, ve, obs):
    """Geometría desde el observador: elevación, azimut (grados), distancia (km), velocidad radial (km/s)."""
    o = ecef_obs(obs["lat"], obs["lon"], obs.get("alt") or 0.0)
    e, n, u = enu_base(obs["lat"], obs["lon"])
    d = re - o
    rng = np.linalg.norm(d, axis=-1)
    de, dn, du = d @ e, d @ n, d @ u
    el = np.degrees(np.arcsin(np.clip(du / np.maximum(rng, 1e-9), -1, 1)))
    az = np.degrees(np.arctan2(de, dn)) % 360
    rr = np.sum(d * ve, axis=-1) / np.maximum(rng, 1e-9)
    return el, az, rng, rr


def alt_media_km(rec):
    n = float(rec["MEAN_MOTION"]) * 2 * math.pi / 86400
    return (MU / n ** 2) ** (1 / 3) - A_WGS


class Catalogo:
    def __init__(self):
        self.lock = threading.Lock()
        self.descargando = False
        self.error = None
        self.ver = 0
        self._cache = {}
        self.recs = []
        self.meta = leer_json(META, {}) or {}
        self.hist = leer_json(HIST_DTC, {}) or {}
        self._cargar(leer_json(ACTUAL, []) or [])

    # ---------- carga ----------
    def _cargar(self, recs):
        recs = [r for r in recs if es_dtc(r)]          # solo Direct-to-Cell
        sats, ok = [], []
        for r in recs:
            try:
                sats.append(satrec(r))
                ok.append(r)
            except Exception:
                continue
        with self.lock:
            self.recs = ok
            self.norad = np.array([int(r["NORAD_CAT_ID"]) for r in ok], dtype=np.int64)
            self.nombres = [str(r.get("OBJECT_NAME", "?")) for r in ok]
            self.dtc = np.array([es_dtc(r) for r in ok], dtype=bool)
            self.epocas = np.array([epoca_unix(r) for r in ok]) if ok else np.zeros(0)
            self.sats = sats
            self.arr = SatrecArray(sats) if sats else None
            self.indice = {int(n): i for i, n in enumerate(self.norad)}
            self.ver += 1
            self._cache = {}
            self.errores_carga = len(recs) - len(ok)

    def vacio(self):
        return not self.recs

    # ---------- descarga ----------
    def edad_s(self):
        t = self.meta.get("descargado_unix")
        return time.time() - t if t else None

    def actualizar(self, forzar=False, en_hilo=True):
        """Descarga los satélites activos de CelesTrak (lo mismo que Look4Sat). Respeta 2 h entre descargas aunque se fuerce."""
        e = self.edad_s()
        if e is not None and e < MIN_ENTRE_DESCARGAS:
            falta = int((MIN_ENTRE_DESCARGAS - e) / 60) + 1
            raise ValueError(f"El catálogo se descargó hace {int(e / 60)} min. CelesTrak limita las descargas: "
                             f"espera {falta} min más.")
        # si lo último salió de la copia y no de CelesTrak, se vuelve a intentar antes
        de_celestrak = str(self.meta.get("fuente", "")).startswith("CelesTrak")
        if not forzar and e is not None and e < (AUTO_CADA if de_celestrak else MIN_ENTRE_DESCARGAS):
            return False
        if self.descargando:
            raise ValueError("Ya se está descargando el catálogo.")
        self.descargando = True
        self.error = None
        if en_hilo:
            threading.Thread(target=self._descargar, daemon=True).start()
        else:
            self._descargar()
        return True

    def _descargar(self):
        errores = []
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "AnalizadorD2C/1.0 (catalogo Starlink)"})
            with urllib.request.urlopen(req, timeout=40) as r:
                datos = csv_a_omm(r.read().decode("utf-8"))
            if len(datos) < 1000:
                raise ValueError("respuesta inesperada")
            self.guardar(datos, fuente="CelesTrak (la misma base que Look4Sat)",
                         total=sum("STARLINK" in str(d.get("OBJECT_NAME", "")).upper() for d in datos))
            self.descargando = False
            return
        except urllib.error.HTTPError as e:
            errores.append(f"CelesTrak respondió {e.code}" +
                           (" (demasiadas descargas desde esta IP)" if e.code in (403, 429) else ""))
        except Exception as e:
            errores.append(f"CelesTrak no responde desde esta red ({getattr(e, 'reason', e)})")
        try:
            datos = self._tleapi()
            self.guardar(datos, fuente="TLE API (copia de CelesTrak; CelesTrak no respondió)", total=None)
            self.descargando = False
            return
        except Exception as e:
            errores.append(f"TLE API: {getattr(e, 'reason', e)}")
        cred = leer_json(ST_CRED)
        if cred and cred.get("usuario") and cred.get("clave"):
            try:
                self.guardar(self._spacetrack(cred), fuente="Space-Track (gp, OMM JSON)")
                self.descargando = False
                return
            except urllib.error.HTTPError as e:
                errores.append(f"Space-Track respondió {e.code}" + (" (usuario o clave incorrectos)" if e.code == 401 else ""))
            except Exception as e:
                errores.append(f"Space-Track: {e}")
        else:
            errores.append("Space-Track sin configurar (pon tu usuario para usarlo como respaldo)")
        self.error = "No se pudo actualizar. " + " · ".join(errores) + ". También puedes importar un archivo."
        self.descargando = False

    def _tleapi(self):
        """Todos los «[DTC]» de la TLE API (paginada, 100 por página) -> registros OMM."""
        out, pag = [], 1
        while pag <= 20:
            url = TLEAPI + "?" + urllib.parse.urlencode({"search": "DTC", "sort": "id", "sort-dir": "asc", "page-size": 100, "page": pag})
            req = urllib.request.Request(url, headers={"User-Agent": "AnalizadorD2C/1.0 (catalogo DTC)", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                d = json.loads(r.read().decode("utf-8"))
            for m in d.get("member", []):
                if "DTC" in str(m.get("name", "")).upper():
                    out += tle_a_omm(f"0 {m['name']}\n{m['line1']}\n{m['line2']}")
            if len(d.get("member", [])) < 100 or len(out) >= int(d.get("totalItems") or 0):
                break
            pag += 1
        if len(out) < 100:
            raise ValueError(f"solo trae {len(out)} DTC")
        for r in out:
            r["DATA_SOURCE"] = "TLE API"
        return out

    def _spacetrack(self, cred):
        """Login + dos consultas gp: los nombres con DTC y los NORAD DTC ya conocidos (Space-Track no siempre pone
        «[DTC]» en el nombre). Los conocidos se marcan con _DTC."""
        import http.cookiejar
        from urllib.parse import quote, urlencode
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        op.addheaders = [("User-Agent", "AnalizadorD2C/1.0")]
        r = op.open(ST_BASE + "/ajaxauth/login",
                    urlencode(dict(identity=cred["usuario"], password=cred["clave"])).encode(), timeout=30)
        if b"Failed" in r.read():
            raise ValueError("usuario o clave incorrectos")
        q = "/basicspacedata/query/class/gp/decay_date/null-val/epoch/%3Enow-10"
        datos = json.loads(op.open(ST_BASE + q + "/OBJECT_NAME/" + quote("~~DTC") + "/format/json", timeout=90).read())
        conocidos = sorted({int(n) for n in self.hist} | {int(n) for n in getattr(self, "norad", [])})
        vistos = {int(d["NORAD_CAT_ID"]) for d in datos}
        for k in range(0, len(conocidos), 300):
            lote = [n for n in conocidos[k:k + 300] if n not in vistos]
            if lote:
                datos += json.loads(op.open(ST_BASE + q + "/NORAD_CAT_ID/" + ",".join(map(str, lote)) + "/format/json",
                                            timeout=90).read())
        for d in datos:
            d["_DTC"] = True
        try:
            op.open(ST_BASE + "/ajaxauth/logout", timeout=10)
        except Exception:
            pass
        if not datos:
            raise ValueError("no devolvió satélites")
        return datos

    def poner_spacetrack(self, usuario, clave):
        if not usuario:
            try:
                os.remove(ST_CRED)
            except OSError:
                pass
            return
        os.makedirs(DIR, exist_ok=True)
        fd = os.open(ST_CRED, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(dict(usuario=usuario, clave=clave), f)

    def importar(self, contenido, nombre="archivo"):
        """Importa un CSV o JSON OMM (CelesTrak o Space-Track) o un texto TLE descargado a mano."""
        txt = contenido.decode("utf-8", "replace") if isinstance(contenido, bytes) else contenido
        try:
            datos = json.loads(txt)
            if isinstance(datos, dict):
                datos = [datos]
        except ValueError:
            datos = csv_a_omm(txt) if "NORAD_CAT_ID" in txt[:2000] else tle_a_omm(txt)
        if not datos or not isinstance(datos, list) or "NORAD_CAT_ID" not in datos[0]:
            raise ValueError("No se reconoce el archivo: debe ser CSV o JSON de CelesTrak/Space-Track, o TLE.")
        conocidos = {int(n) for n in self.hist}
        for d in datos:
            if int(d.get("NORAD_CAT_ID") or 0) in conocidos:
                d["_DTC"] = True
        return self.guardar(datos, fuente=f"importado a mano ({nombre})")

    def guardar(self, datos, fuente, descargado_unix=None, total="contar"):
        total_starlink = len(datos) if total == "contar" else total
        datos = [r for r in datos if es_dtc(r)]        # solo Direct-to-Cell
        unicos = {}                                     # un registro por NORAD: el de época más reciente
        for r in datos:
            k = int(r["NORAD_CAT_ID"])
            if k not in unicos or str(r.get("EPOCH")) > str(unicos[k].get("EPOCH")):
                unicos[k] = r
        # Como Look4Sat: nunca cambiar unos elementos por otros más viejos. La copia (TLE API) puede ir por detrás de lo
        # que ya se bajó de CelesTrak.
        for r in self.recs:
            k = int(r["NORAD_CAT_ID"])
            if k in unicos and epoca_unix(r) > epoca_unix(unicos[k]):
                unicos[k] = r
        datos = list(unicos.values())
        # fuera los reentrados: elementos que dejaron de actualizarse (>= 20 días por detrás del más reciente del lote).
        # CelesTrak ya no los publica; la TLE API los conserva.
        if datos:
            ult = max(epoca_unix(r) for r in datos)
            datos = [r for r in datos if ult - epoca_unix(r) < 20 * 86400]
        if not datos:
            raise ValueError("La descarga no trae ningún satélite DTC.")
        antes = set(int(r["NORAD_CAT_ID"]) for r in self.recs)
        ahora = set(int(r["NORAD_CAT_ID"]) for r in datos)
        nombre = {int(r["NORAD_CAT_ID"]): r.get("OBJECT_NAME") for r in list(self.recs) + list(datos)}
        nuevos, retirados = sorted(ahora - antes), sorted(antes - ahora)
        escribir_json(ACTUAL, datos)
        # historial de elementos DTC (para calcular grabaciones antiguas con los elementos de su fecha)
        for r in datos:
            lst = self.hist.setdefault(str(r["NORAD_CAT_ID"]), [])
            if all(x.get("EPOCH") != r.get("EPOCH") for x in lst):
                lst.append(r)
                lst.sort(key=lambda x: x["EPOCH"])
                del lst[:-60]
        escribir_json(HIST_DTC, self.hist)
        t = descargado_unix or time.time()
        reg = dict(t=t, n=len(datos), starlink=total_starlink, nuevos=len(nuevos) if antes else 0,
                   retirados=len(retirados) if antes else 0, fuente=fuente)
        self.meta.update(descargado_unix=t, fuente=fuente, starlink_total=total_starlink,
                         ultimos_nuevos=[[n, nombre.get(n)] for n in nuevos][:300] if antes else [],
                         ultimos_retirados=[[n, nombre.get(n)] for n in retirados][:300] if antes else [])
        self.meta.setdefault("descargas", []).append(reg)
        self.meta["descargas"] = self.meta["descargas"][-50:]
        escribir_json(META, self.meta)
        self._cargar(datos)
        return reg

    # ---------- propagación ----------
    def _arreglo(self, t):
        """(SatrecArray, lista de Satrec, épocas) para el instante t: los DTC con los elementos de época más cercana
        a t (historial de descargas); los demás, con los del catálogo actual."""
        if self.arr is None:
            return None, [], self.epocas
        if not self.hist:
            return self.arr, self.sats, self.epocas
        clave = (self.ver, round(t / 21600))           # cada 6 h
        with self.lock:
            if clave in self._cache:
                return self._cache[clave]
        sats, ep = list(self.sats), self.epocas.copy()
        for i in np.nonzero(self.dtc)[0]:
            h = self.hist.get(str(int(self.norad[i])))
            if not h or len(h) < 2:
                continue
            mejor = min(h, key=lambda r: abs(epoca_unix(r) - t))
            et = epoca_unix(mejor)
            if abs(et - t) + 3600 < abs(ep[i] - t):
                try:
                    sats[i] = satrec(mejor)
                    ep[i] = et
                except Exception:
                    pass
        res = (SatrecArray(sats), sats, ep)
        with self.lock:
            if len(self._cache) > 6:
                self._cache.clear()
            self._cache[clave] = res
        return res

    def propagar(self, tiempos, indices=None):
        """r, v TEME (km, km/s) con forma (n, m, 3); valido (n, m); épocas usadas (n,)."""
        tiempos = np.atleast_1d(np.asarray(tiempos, dtype=float))
        arr, sats, ep = self._arreglo(float(np.median(tiempos)))
        if indices is not None:
            idx = [int(i) for i in indices]
            arr = SatrecArray([sats[i] for i in idx]) if idx and sats else None
            ep = ep[idx] if len(ep) else ep
        if arr is None:
            m = len(tiempos)
            return np.zeros((0, m, 3)), np.zeros((0, m, 3)), np.zeros((0, m), bool), np.zeros(0)
        jd, fr = jd_fr(tiempos)
        e, r, v = arr.sgp4(jd, fr)
        valido = (e == 0) & np.all(np.isfinite(r), axis=-1)
        return r, v, valido, ep

    def ecef(self, tiempos, indices=None):
        r, v, ok, ep = self.propagar(tiempos, indices)
        th = gmst(tiempos)[None, :]
        re, ve = teme_a_ecef(r, v, np.broadcast_to(th, r.shape[:2]))
        return re, ve, ok, ep

    # ---------- consultas para la interfaz ----------
    def info(self):
        e = self.edad_s()
        ep = self.epocas[np.isfinite(self.epocas)] if len(self.epocas) else np.zeros(0)
        return limpio(dict(
            n=len(self.recs), starlink_total=self.meta.get("starlink_total"), ver=self.ver,
            descargado_unix=self.meta.get("descargado_unix"), edad_h=round(e / 3600, 1) if e is not None else None,
            fuente=self.meta.get("fuente"), url=URL, descargando=self.descargando, error=self.error,
            spacetrack=(leer_json(ST_CRED) or {}).get("usuario"),
            epoca_reciente=datetime.fromtimestamp(ep.max(), timezone.utc).isoformat() if len(ep) else None,
            epoca_mediana=datetime.fromtimestamp(float(np.median(ep)), timezone.utc).isoformat() if len(ep) else None,
            errores_carga=getattr(self, "errores_carga", 0),
            historial_dtc=dict(satelites=len(self.hist), elementos=sum(len(v) for v in self.hist.values())),
            nuevos=self.meta.get("ultimos_nuevos", []), retirados=self.meta.get("ultimos_retirados", []),
            descargas=self.meta.get("descargas", [])[-12:],
            puede_actualizar_en_min=(max(0, int((MIN_ENTRE_DESCARGAS - e) / 60) + 1)
                                     if e is not None and e < MIN_ENTRE_DESCARGAS else 0)))

    def lista(self):
        """Una fila por satélite para la interfaz (el orden es el de las posiciones binarias)."""
        filas = []
        for i, r in enumerate(self.recs):
            try:
                am = round(alt_media_km(r))
            except Exception:
                am = None
            filas.append([int(self.norad[i]), self.nombres[i], int(self.dtc[i]), round(float(r["INCLINATION"]), 1), am,
                          str(r.get("EPOCH", ""))[:16], str(r.get("OBJECT_ID", ""))])
        return dict(ver=self.ver, sats=filas)

    def posiciones_bin(self, t, dt):
        """Float32 n x 6: TEME (km) en t y en t+dt; NaN si SGP4 no puede propagar. GMST(t) va aparte."""
        r, _, ok, _ = self.propagar([t, t + dt])
        r = r.astype(np.float32)
        r[~ok] = np.nan
        return np.concatenate([r[:, 0, :], r[:, 1, :]], axis=1).astype("<f4").tobytes(), float(gmst([t])[0])

    def _i(self, norad):
        i = self.indice.get(int(norad))
        if i is None:
            raise ValueError(f"El satélite NORAD {norad} no está en el catálogo.")
        return i

    def detalle(self, norad, t, obs, fc_hz):
        i = self._i(norad)
        re, ve, ok, ep = self.ecef([t, t + 1.0], [i])
        if not ok[0, 0]:
            return limpio(dict(norad=int(norad), nombre=self.nombres[i], valido=False,
                               aviso="SGP4 no puede calcular este satélite en esa fecha (reentró o sus elementos "
                                     "son demasiado viejos). Actualiza el catálogo."))
        lat, lon, h = geodesicas(re[0])
        rec = self.recs[i]
        d = dict(norad=int(norad), nombre=self.nombres[i], dtc=bool(self.dtc[i]), valido=True,
                 id_internacional=rec.get("OBJECT_ID"), t=t, lat=lat[0], lon=lon[0], altura_km=h[0],
                 velocidad_kms=float(np.linalg.norm(ve[0, 0] + np.cross([0, 0, WE], re[0, 0]))),
                 inclinacion=float(rec["INCLINATION"]), periodo_min=1440.0 / float(rec["MEAN_MOTION"]),
                 excentricidad=float(rec["ECCENTRICITY"]), epoca=rec.get("EPOCH"),
                 edad_elementos_dias=(t - ep[0]) / 86400.0, fuente_datos=rec.get("DATA_SOURCE"))
        if obs:
            el, az, rng, rr = mirar(re[0], ve[0], obs)
            d.update(elevacion=el[0], azimut=az[0], distancia_km=rng[0], velocidad_radial_kms=rr[0],
                     doppler_hz=-fc_hz * rr[0] * 1e3 / C, ritmo_doppler_hz_s=-fc_hz * (rr[1] - rr[0]) * 1e3 / C,
                     retardo_ms=rng[0] / C * 1e6, rtt_ms=2 * rng[0] / C * 1e6, fc_mhz=fc_hz / 1e6,
                     estado="acercándose" if rr[0] < 0 else "alejándose", visible=bool(el[0] > 0))
        return limpio(d)

    def traza(self, norad, t, antes_s, despues_s, paso_s, obs=None):
        i = self._i(norad)
        n = int((antes_s + despues_s) / paso_s) + 1
        if n > 20000:
            raise ValueError("Demasiados puntos: aumenta el paso o reduce la duración.")
        ts = t - antes_s + np.arange(n) * paso_s
        re, ve, ok, _ = self.ecef(ts, [i])
        lat, lon, h = geodesicas(re[0])
        el = mirar(re[0], ve[0], obs)[0] if obs else np.full(n, np.nan)
        pts = [[round(float(ts[k] - t), 1), round(float(lat[k]), 4), round(float(lon[k]), 4), round(float(h[k]), 1),
                round(float(el[k]), 2) if np.isfinite(el[k]) else None] for k in range(n) if ok[0, k]]
        return dict(norad=int(norad), nombre=self.nombres[i], t=t, paso_s=paso_s, puntos=pts)

    def visibles(self, t, obs, fc_hz, elev_min=0.0, elev_serv=25.0):
        """Filas: [norad, nombre, dtc, el, az, dist, altura, doppler, ritmo, retardo, lat, lon, edad_dias,
        t_se_pone (cruza 0°), t_fin_servicio (cruza elev_serv; None si ya está por debajo), t_subio (cruzó 0°),
        el_max_restante]. Los instantes se buscan cada 5 s en ±20 min e se interpolan."""
        re, ve, ok, ep = self.ecef([t, t + 1.0])
        if not len(re):
            return []
        el, az, rng, rr = mirar(re[:, 0], ve[:, 0], obs)
        rr1 = mirar(re[:, 1], ve[:, 1], obs)[3]
        lat, lon, h = geodesicas(re[:, 0])
        sel = ok[:, 0] & (el >= elev_min)
        idx = [int(i) for i in np.nonzero(sel)[0]]
        futuro = {}
        if idx:
            ts = t + np.arange(0, 20 * 60 + 1, 5.0)
            tp = t - np.arange(0, 20 * 60 + 1, 5.0)
            r2, v2, ok2, _ = self.ecef(ts, idx)
            e2 = np.where(ok2, mirar(r2, v2, obs)[0], -90.0)
            r3, v3, ok3, _ = self.ecef(tp, idx)
            e3 = np.where(ok3, mirar(r3, v3, obs)[0], -90.0)

            def cruce(fila, tt, umbral):
                k = np.nonzero(fila < umbral)[0]
                if not len(k) or k[0] == 0:
                    return None
                k = k[0]
                a, b = fila[k - 1], fila[k]
                return float(tt[k - 1] + (tt[k] - tt[k - 1]) * (a - umbral) / (a - b))
            for j, i in enumerate(idx):
                futuro[i] = (cruce(e2[j], ts, 0.0), cruce(e2[j], ts, elev_serv), cruce(e3[j], tp, 0.0),
                             round(float(e2[j].max()), 1))
        out = []
        for i in idx:
            out.append([int(self.norad[i]), self.nombres[i], int(self.dtc[i]), round(float(el[i]), 2),
                        round(float(az[i]), 1), round(float(rng[i]), 1), round(float(h[i]), 1),
                        round(float(-fc_hz * rr[i] * 1e3 / C)), round(float(-fc_hz * (rr1[i] - rr[i]) * 1e3 / C), 1),
                        round(float(rng[i] / C * 1e6), 3), round(float(lat[i]), 3), round(float(lon[i]), 3),
                        round(float((t - ep[i]) / 86400), 1)] + list(futuro.get(i, (None, None, None, None))))
        out.sort(key=lambda f: -f[3])
        return out

    def pases(self, t, obs, horas=6.0, elev_min=0.0, norad=None, paso_s=15.0, elev_max_min=0.0):
        """Pases sobre el observador en [t, t + horas]: subida, culminación (máx. elevación), bajada.
        Igual que Look4Sat: subida y bajada en el horizonte (elev_min = 0°) y solo los pases cuya elevación máxima supera
        elev_max_min. Se buscan cada 15 s y se afinan cada 0,5 s."""
        if norad is not None:
            idx = [self._i(norad)]
        else:
            idx = list(range(len(self.recs)))
        if not idx:
            return []
        atras = 20 * 60.0                                # para dar la subida real de los pases ya en curso
        n = int((horas * 3600 + atras) / paso_s) + 1
        ts = t - atras + np.arange(n) * paso_s
        out = []
        for k0 in range(0, len(idx), 400):                # por bloques: memoria acotada
            sub = idx[k0:k0 + 400]
            re, ve, ok, _ = self.ecef(ts, sub)
            el, az, rng, _ = mirar(re, ve, obs)
            el = np.where(ok, el, -90)
            arriba = el >= elev_min
            for j, i in enumerate(sub):
                a = arriba[j]
                if not a.any():
                    continue
                d = np.diff(np.concatenate([[0], a.astype(int), [0]]))
                for s, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]):
                    seg = el[j, s:e]
                    m = s + int(np.argmax(seg))

                    def interp(k0, k1):            # instante en que la elevación cruza elev_min entre dos muestras
                        a, b = el[j, k0], el[j, k1]
                        return float(ts[k0] + (ts[k1] - ts[k0]) * (elev_min - a) / (b - a)) if b != a else float(ts[k0])
                    t_sub = interp(s - 1, s) if s > 0 else float(ts[0])
                    t_baj = interp(e - 1, e) if e < len(ts) else float(ts[-1])
                    out.append(dict(norad=int(self.norad[i]), nombre=self.nombres[i], dtc=bool(self.dtc[i]),
                                    subida=t_sub, culminacion=float(ts[m]), bajada=t_baj,
                                    elev_max=round(float(el[j, m]), 1), az_subida=round(float(az[j, s])),
                                    az_culm=round(float(az[j, m])), az_bajada=round(float(az[j, e - 1])),
                                    dist_min_km=round(float(rng[j, s:e].min())),
                                    duracion_s=t_baj - t_sub, en_curso=bool(t_sub <= t), _i=i))
        # solo los que no terminaron y que pueden llegar a la elevación pedida (la máxima aún está sin afinar)
        out = [p for p in out if p["bajada"] >= t and p["elev_max"] > elev_max_min - 15]
        for p in out:
            self._afinar_pase(p, obs, elev_min, paso_s, (float(ts[0]), float(ts[-1])))
        out = [p for p in out if p["elev_max"] > elev_max_min]
        out.sort(key=lambda p: p["subida"])
        return out

    def _afinar_pase(self, p, obs, elev_min, paso, lim):
        """Subida, culminación y bajada de un pase cada 0,5 s (cerca del cenit el satélite recorre varios grados en 15 s)."""
        d = np.arange(-paso, paso + 0.1, 0.5)
        n = len(d)
        tt = np.concatenate([p["subida"] + d, p["culminacion"] + d, p["bajada"] + d])
        r, v, ok, _ = self.ecef(tt, [p.pop("_i")])
        if not ok.all():
            return
        el, az, rng, _ = mirar(r[0], v[0], obs)
        for k, nom, azn, sube in ((0, "subida", "az_subida", True), (2, "bajada", "az_bajada", False)):
            if p[nom] <= lim[0] or p[nom] >= lim[1]:      # cortado por el borde del intervalo, no es un cruce
                continue
            e, x = el[k * n:(k + 1) * n], tt[k * n:(k + 1) * n]
            c = np.nonzero((e[:-1] < elev_min) & (e[1:] >= elev_min) if sube else (e[:-1] >= elev_min) & (e[1:] < elev_min))[0]
            if len(c):
                c = int(c[0])
                p[nom] = float(x[c] + 0.5 * (elev_min - e[c]) / (e[c + 1] - e[c]))
                p[azn] = round(float(az[k * n + c]))
        m = n + int(np.argmax(el[n:2 * n]))
        p.update(culminacion=float(tt[m]), elev_max=round(float(el[m]), 1), az_culm=round(float(az[m])),
                 dist_min_km=round(float(rng[n:2 * n].min())), duracion_s=p["bajada"] - p["subida"])

    # ---------- identificación eNB <-> satélite ----------
    def identificar(self, medidas, obs, fc_hz, max_candidatos=10):
        """medidas: [dict(t, pci, enb, cfo)] (Doppler residual ya corregido con la referencia terrestre).
        Para cada eNB: candidatos DTC sobre el observador durante su intervalo y, con >= 20 s de medidas, el ajuste del
        Doppler residual f = -(fc/c)(dr_obs/dt - dr_centro/dt) + sesgo, con el centro de cada haz (PCI) libre.

        El eNB ID del SIB1 ES el número del satélite Starlink (eNB 11447 = «STARLINK-11447
        [DTC]»). Comprobado con 8 eNB de una sesión en vivo con el X300: los 8 existen en el catálogo y los 8 estaban
        sobre el observador mientras se recibían. Si ese nombre existe, es la identificación (confianza alta si la
        geometría lo confirma); el Doppler queda como comprobación."""
        from scipy.optimize import least_squares
        por = {}
        for m in medidas:
            if m.get("enb") is None:
                continue
            por.setdefault(int(m["enb"]), []).append(m)
        idx_dtc = list(np.nonzero(self.dtc)[0])
        if not idx_dtc:
            return dict(t=time.time(), enbs=[], aviso="El catálogo no tiene satélites DTC: actualízalo.")
        o = ecef_obs(obs["lat"], obs["lon"], obs.get("alt") or 0.0)
        e_, n_, u_ = enu_base(obs["lat"], obs["lon"])
        por_nombre = {self.nombres[i]: k for k, i in enumerate(idx_dtc)}
        res = []
        for enb, ms in sorted(por.items()):
            ms.sort(key=lambda m: m["t"])
            k_num = por_nombre.get(f"STARLINK-{enb} [DTC]")                       # eNB = número del satélite
            descartadas = 0
            if k_num is not None:
                # registros antiguos: el motor heredaba el eNB cuando un PCI volvía con otro satélite. Fuera los
                # segundos en que STARLINK-<eNB> estaba bajo el horizonte (si queda algo)
                ta = np.array([m["t"] for m in ms])
                r_, v_, ok_, _ = self.ecef(ta, [idx_dtc[k_num]])
                el_ = np.where(ok_[0], mirar(r_[0], v_[0], obs)[0], -90)
                buenas = [m for m, e in zip(ms, el_) if e > -1.0]
                if buenas and len(buenas) < len(ms):
                    descartadas = len(ms) - len(buenas)
                    ms = buenas
            t_ini, t_fin = ms[0]["t"], ms[-1]["t"]
            tsm = np.array(sorted({round(m["t"]) for m in ms}), dtype=float)     # solo cuando se recibía (sin huecos)
            tt = tsm[np.linspace(0, len(tsm) - 1, min(60, len(tsm))).astype(int)] if len(tsm) > 1 else np.array([t_ini, t_ini + 1.0])
            re, ve, ok, ep = self.ecef(tt, idx_dtc)
            el = np.where(ok, mirar(re, ve, obs)[0], -90)
            el_min, el_med, el_max = el.min(axis=1), el.mean(axis=1), el.max(axis=1)
            orden = np.argsort(-el_med)
            cands = [k for k in orden if el_min[k] >= ELEV_SERVICIO][:max_candidatos]
            if not cands:            # nadie sobre el umbral todo el rato: los de mayor elevación media
                cands = [k for k in orden if el_max[k] > 0][:max_candidatos]
            if k_num is not None and k_num not in cands:
                cands = [k_num] + cands[:max_candidatos - 1]
            pcis = sorted({int(m["pci"]) for m in ms})
            md = [m for m in ms if m.get("cfo") is not None]       # solo estas sirven para el ajuste del Doppler
            pcis_d = sorted({int(m["pci"]) for m in md})
            tm = np.array([m["t"] for m in md])
            fm = np.array([float(m["cfo"]) for m in md])
            ki = np.array([pcis_d.index(int(m["pci"])) for m in md], dtype=int)
            filas = []
            for k in cands:
                i = idx_dtc[k]
                az_med = float(np.degrees(np.arctan2(*np.mean(
                    [[math.sin(math.radians(a)), math.cos(math.radians(a))]
                     for a in mirar(re[k], ve[k], obs)[1][ok[k]]] or [[0, 1]], axis=0))) % 360)
                f = dict(norad=int(self.norad[i]), nombre=self.nombres[i], el_min=round(float(el_min[k]), 1),
                         el_media=round(float(el_med[k]), 1), el_max=round(float(el_max[k]), 1),
                         az_media=round(az_med), edad_elementos_dias=round(float((tt.mean() - ep[k]) / 86400), 1))
                if len(md) >= 20:
                    r1, v1, ok1, _ = self.ecef(tm, [i])
                    if ok1.all():
                        r1, v1 = r1[0], v1[0]
                        d_o = r1 - o
                        rr_o = np.sum(d_o * v1, axis=1) / np.linalg.norm(d_o, axis=1)

                        def resid(p):
                            cen = o + p[0:-1:2][ki, None] * e_ + p[1:-1:2][ki, None] * n_
                            d_c = r1 - cen
                            rr_c = np.sum(d_c * v1, axis=1) / np.linalg.norm(d_c, axis=1)
                            mod = -fc_hz * (rr_o - rr_c) * 1e3 / C + p[-1]
                            return np.concatenate([(fm - mod) / SIG_F, p[:-1] / 400.0])   # previa débil: 400 km

                        p0 = np.zeros(2 * len(pcis_d) + 1)
                        p0[-1] = float(np.median(fm))
                        try:
                            sol = least_squares(resid, p0, loss="soft_l1", f_scale=2.0, max_nfev=200)
                            r_ = resid(sol.x)[:len(fm)]
                            gl = max(1, len(fm) - len(p0))
                            f["chi2r"] = round(float(np.sum(r_ ** 2) / gl), 2)
                            f["sesgo_hz"] = round(float(sol.x[-1]))
                            cen = {}
                            for j, pci in enumerate(pcis_d):
                                c = o + sol.x[2 * j] * e_ + sol.x[2 * j + 1] * n_
                                la, lo, _ = geodesicas(c[None, :])
                                cen[str(pci)] = [round(float(la[0]), 3), round(float(lo[0]), 3),
                                                 round(float(math.hypot(sol.x[2 * j], sol.x[2 * j + 1])))]
                            f["centros_haz"] = cen
                        except Exception:
                            pass
                filas.append(f)
            con_chi = [f for f in filas if f.get("chi2r") is not None]
            metodo, confianza, mejor = "geometría", "baja", (filas[0]["norad"] if filas else None)
            if con_chi:
                con_chi.sort(key=lambda f: f["chi2r"])
                filas = con_chi + [f for f in filas if f.get("chi2r") is None]
                mejor = con_chi[0]["norad"]
                metodo = "Doppler residual + geometría"
                gl = max(1, len(fm) - 2 * len(pcis_d) - 1)
                if len(con_chi) == 1:
                    confianza = "media"
                else:
                    dchi = (con_chi[1]["chi2r"] - con_chi[0]["chi2r"]) * gl
                    confianza = "alta" if dchi > 25 else ("media" if dchi > 9 else "baja")
            aviso = None
            if k_num is not None:
                n_num = int(self.norad[idx_dtc[k_num]])
                fn = next(f for f in filas if f["norad"] == n_num)
                rango = [f["norad"] for f in con_chi].index(n_num) + 1 if fn.get("chi2r") is not None else None
                fn["por_numero"] = True
                filas = [fn] + [f for f in filas if f is not fn]
                mejor = n_num
                metodo = f"número: eNB {enb} = STARLINK-{enb}"
                if float(el_max[k_num]) > 0:
                    confianza = "alta"
                    fn["comprobacion"] = (f"Geometría coherente: sobre el horizonte del observador (elevación "
                                          f"{fn['el_min']:.0f}–{fn['el_max']:.0f}°)"
                                          + (f"; su ajuste Doppler es el n.º {rango} de {len(con_chi)}" if rango else "") + ".")
                else:
                    confianza = "media"
                    edad = abs(fn.get("edad_elementos_dias", 0))
                    aviso = (f"STARLINK-{enb} existe, pero visto desde la posición del observador sale BAJO el horizonte "
                             f"(máx. {fn['el_max']:.0f}°). "
                             + (f"Los elementos orbitales más cercanos son de hace {edad:.0f} días: con esa edad la posición "
                                "puede estar a cientos de km (y los Starlink maniobran). " if edad > 3 else "")
                             + "También puede ser que la grabación no se hiciera en la posición puesta del observador.")
            if k_num is None and filas:
                confianza = "baja"
                aviso = (f"No existe ningún «STARLINK-{enb} [DTC]» en el catálogo: si este eNB fuera un satélite D2C su "
                         "número coincidiría con el del satélite. Probablemente es una celda terrestre o el catálogo está "
                         "incompleto; el candidato por Doppler es solo orientativo.")
            if aviso is None and filas and abs(filas[0].get("edad_elementos_dias", 0)) > 3:
                aviso = (f"Los elementos orbitales más cercanos a esta sesión están a {abs(filas[0]['edad_elementos_dias']):.0f} "
                         "días: la posición puede tener decenas de km de error y la identificación es menos fiable.")
            if not filas:
                aviso = "Ningún satélite DTC del catálogo estaba sobre el horizonte en ese intervalo."
            if descartadas:
                aviso = ((aviso + " ") if aviso else "") + (
                    f"Se descartaron {descartadas} s en que STARLINK-{enb} ya estaba bajo el horizonte: el PCI volvió a "
                    "aparecer con otro satélite y el registro antiguo le dejó el eNB anterior (corregido en el motor).")
            res.append(dict(enb=enb, t_ini=t_ini, t_fin=t_fin, n_medidas=len(ms), pcis=pcis, candidatos=filas, descartadas=descartadas,
                            mejor=mejor, confianza=confianza, metodo=metodo, aviso=aviso))
        return limpio(dict(t=time.time(), observador=obs, fc_mhz=fc_hz / 1e6, enbs=res, ver=self.ver))


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Catálogo Starlink (CelesTrak) del Analizador D2C Starlink")
    ap.add_argument("--importar", help="importar un JSON OMM ya descargado (p. ej. de otra herramienta)")
    ap.add_argument("--fecha", help="fecha de descarga del archivo importado (ISO 8601, UTC); por defecto la del archivo")
    ap.add_argument("--actualizar", action="store_true", help="descargar ahora de CelesTrak")
    ap.add_argument("--info", action="store_true")
    a = ap.parse_args()
    cat = Catalogo()
    if a.importar:
        datos = json.load(open(a.importar))
        t = (datetime.fromisoformat(a.fecha.replace("Z", "+00:00")).timestamp() if a.fecha
             else os.path.getmtime(a.importar))
        print(cat.guardar(datos, fuente=f"importado de {os.path.basename(a.importar)}", descargado_unix=t))
    if a.actualizar:
        cat.actualizar(forzar=True, en_hilo=False)
        print(cat.error or "descargado")
    if a.info or not (a.importar or a.actualizar):
        print(json.dumps({k: v for k, v in cat.info().items() if k not in ("nuevos", "retirados")}, indent=1,
                         ensure_ascii=False))


if __name__ == "__main__":
    main()

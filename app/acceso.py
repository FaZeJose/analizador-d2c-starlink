"""Acceso privado: cuentas que pueden usar la parte de grabaciones.

permisos/admins.json   lista de cuentas, FIRMADA (Ed25519) por la cuenta principal. Es lo que se reparte en una
                       actualización. No lleva correos ni contraseñas: del correo, un resumen y una versión tapada; de
                       la contraseña, un derivado scrypt con sal propia.
estado/llave_principal.json  llave para firmar, cifrada (AES-GCM) con la contraseña principal. NO se reparte: sin este
                       archivo y sin la contraseña no se pueden agregar cuentas. Conviene tener una copia de seguridad.

La llave pública está fija en LLAVE_PUBLICA: si alguien edita admins.json a mano, la firma no cuadra y se rechaza.
Límite: el programa es código abierto y corre en la PC de cada uno; quien modifique el código puede saltarse este control.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LISTA = os.path.join(RAIZ, "permisos", "admins.json")
LLAVE = os.path.join(RAIZ, "estado", "llave_principal.json")
LLAVE_PUBLICA = "5PS5Ywoz9PvyGhZVCdDxLODdLb8w7ES2LA6j+qqCnB0="
INACTIVIDAD = 30 * 60        # s sin uso para cerrar la sesión
INTENTOS, CASTIGO = 5, 300   # tras 5 fallos seguidos, 5 min de espera

b64 = lambda b: base64.b64encode(b).decode()       # noqa: E731
d64 = base64.b64decode


class SinPermiso(Exception):
    pass


def _derivar(clave, sal):
    return hashlib.scrypt(clave.encode(), salt=sal, n=2 ** 16, r=8, p=1, maxmem=2 ** 27, dklen=32)


def _correo(c):
    c = (c or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", c):
        raise ValueError("Correo no válido.")
    return c


def _id(correo):
    return hashlib.sha256(b"analizador-d2c:" + correo.encode()).hexdigest()


def _tapado(correo):
    u, d = correo.split("@", 1)
    return u[:2] + "•••@" + d


def _cuenta(correo, clave, principal=False):
    if len(clave or "") < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres.")
    sal = secrets.token_bytes(16)
    return dict(id=_id(correo), correo=_tapado(correo), sal=b64(sal), hash=b64(_derivar(clave, sal)),
                principal=principal, creada=time.strftime("%Y-%m-%d"))


def _bytes(d):
    return json.dumps(dict(version=d["version"], cuentas=d["cuentas"]), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode()


def _guardar(ruta, d, modo=0o644):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, modo)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


def _cifrar_llave(priv, clave):
    sal, n = secrets.token_bytes(16), secrets.token_bytes(12)
    _guardar(LLAVE, dict(sal=b64(sal), nonce=b64(n),
                         llave=b64(AESGCM(_derivar(clave, sal)).encrypt(n, priv.private_bytes_raw(), None))), 0o600)


def _abrir_llave(clave):
    try:
        d = json.load(open(LLAVE))
    except (OSError, ValueError):
        raise ValueError("En esta PC no está la llave principal: las cuentas se administran desde la PC principal.")
    try:
        return Ed25519PrivateKey.from_private_bytes(
            AESGCM(_derivar(clave, d64(d["sal"]))).decrypt(d64(d["nonce"]), d64(d["llave"]), None))
    except InvalidTag:
        raise ValueError("La contraseña principal no es correcta.")


def verificar_lista(d):
    """Cuentas de una lista si la firma es de la cuenta principal; si no, ValueError."""
    try:
        Ed25519PublicKey.from_public_bytes(d64(LLAVE_PUBLICA)).verify(d64(d["firma"]), _bytes(d))
        return d
    except (InvalidSignature, KeyError, TypeError, ValueError):
        raise ValueError("El archivo de permisos no es válido: no lo firmó la cuenta principal.")


class Acceso:
    def __init__(self):
        self.lock = threading.Lock()
        self.sesiones = {}           # ficha -> dict(id, principal, correo, t)
        self.fallos, self.hasta = 0, 0.0

    def _lista(self):
        try:
            return verificar_lista(json.load(open(LISTA)))
        except (OSError, ValueError):
            return dict(version=0, cuentas=[])

    def sesion(self, ficha):
        """Sesión vigente de esa ficha, o None. La cuenta tiene que seguir en la lista."""
        with self.lock:
            s = self.sesiones.get(ficha or "")
            if not s:
                return None
            if time.time() - s["t"] > INACTIVIDAD or not any(c["id"] == s["id"] for c in self._lista()["cuentas"]):
                del self.sesiones[ficha]
                return None
            s["t"] = time.time()
            return s

    def exigir(self, ficha, principal=False):
        s = self.sesion(ficha)
        if not s or (principal and not s["principal"]):
            raise SinPermiso("Acceso privado: inicia sesión." if not s else "Solo la cuenta principal puede hacer esto.")
        return s

    def entrar(self, correo, clave):
        with self.lock:                      # de uno en uno: limita también los intentos en paralelo
            if time.time() < self.hasta:
                raise SinPermiso(f"Demasiados intentos. Espera {int(self.hasta - time.time()) // 60 + 1} min.")
            i = _id((correo or "").strip().lower())
            c = next((c for c in self._lista()["cuentas"] if c["id"] == i), None)
            h = _derivar(clave or "", d64(c["sal"]) if c else b"x" * 16)     # mismo tiempo exista o no la cuenta
            if not c or not hmac.compare_digest(h, d64(c["hash"])):
                self.fallos += 1
                if self.fallos >= INTENTOS:
                    self.fallos, self.hasta = 0, time.time() + CASTIGO
                raise SinPermiso("Correo o contraseña incorrectos.")
            self.fallos = 0
            ficha = secrets.token_urlsafe(32)
            self.sesiones[ficha] = dict(id=i, principal=bool(c["principal"]), correo=c["correo"], t=time.time())
            return dict(ficha=ficha, **self.resumen(self.sesiones[ficha]))

    def resumen(self, s):
        d = dict(correo=s["correo"], principal=s["principal"])
        if s["principal"]:
            l = self._lista()
            d.update(version=l["version"], puede_firmar=os.path.exists(LLAVE),
                     cuentas=[dict(id=c["id"], correo=c["correo"], principal=c["principal"], creada=c["creada"])
                              for c in l["cuentas"]])
        return d

    def _firmar(self, priv, cuentas):
        d = dict(version=self._lista()["version"] + 1, cuentas=cuentas)
        d["firma"] = b64(priv.sign(_bytes(d)))
        verificar_lista(d)
        _guardar(LISTA, d)

    def accion(self, b, ficha):
        a = b.get("accion")
        if a == "entrar":
            return self.entrar(b.get("correo"), b.get("clave"))
        if a == "importar":                  # sin sesión: lo que manda es la firma
            d = verificar_lista(b.get("lista") or {})
            if d["version"] < self._lista()["version"]:
                raise ValueError("Ese archivo de permisos es más antiguo que el que ya tiene esta PC.")
            _guardar(LISTA, d)
            return dict(ok=True, cuentas=len(d["cuentas"]))
        if a == "salir":
            with self.lock:
                self.sesiones.pop(ficha or "", None)
            return dict(ok=True)
        s = self.exigir(ficha, principal=a in ("agregar", "quitar", "clave", "exportar"))
        if a == "estado":
            return self.resumen(s)
        if a == "exportar":
            return verificar_lista(json.load(open(LISTA)))
        with self.lock:
            cuentas = self._lista()["cuentas"]
            if a == "agregar":
                correo = _correo(b.get("correo"))
                nueva = _cuenta(correo, b.get("clave"))
                if any(c["id"] == nueva["id"] and c["principal"] for c in cuentas):
                    raise ValueError("Esa es la cuenta principal.")
                cuentas = [c for c in cuentas if c["id"] != nueva["id"]] + [nueva]      # repetida: cambia su contraseña
                self._firmar(_abrir_llave(b.get("clave_principal") or ""), cuentas)
            elif a == "quitar":
                if any(c["id"] == b.get("id") and c["principal"] for c in cuentas):
                    raise ValueError("La cuenta principal no se puede quitar.")
                self._firmar(_abrir_llave(b.get("clave_principal") or ""), [c for c in cuentas if c["id"] != b.get("id")])
            elif a == "clave":               # cambiar la contraseña principal
                priv = _abrir_llave(b.get("clave_principal") or "")
                nueva = b.get("clave") or ""
                if len(nueva) < 8:
                    raise ValueError("La contraseña debe tener al menos 8 caracteres.")
                sal = secrets.token_bytes(16)
                cuentas = [dict(c, sal=b64(sal), hash=b64(_derivar(nueva, sal))) if c["principal"] else c for c in cuentas]
                _cifrar_llave(priv, nueva)
                self._firmar(priv, cuentas)
            else:
                raise ValueError("Acción no válida.")
        return self.resumen(s)

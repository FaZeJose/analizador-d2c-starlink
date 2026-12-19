#!/usr/bin/env python3
"""Ventana nativa (GTK 3 + WebKitGTK) del Analizador D2C Starlink (solo escucha).

Arranca el servidor local de la herramienta (si no está ya corriendo), lo
muestra en una ventana propia con su nombre y su logo, y al cerrar la ventana
apaga el servidor. Sin WebKitGTK usa el navegador predeterminado.

Uso: ventana.py
"""
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PYTHON = APP_DIR.parent / "entorno" / "python" / "bin" / "python3"      # Python propio, igual en todas las versiones
URL = "http://127.0.0.1:8820/"


def entorno_limpio():
    """Variables del servidor sin restos del sistema que puedan mezclar librerías de otros programas."""
    e = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH")}
    e["PYTHONNOUSERSITE"] = "1"
    return e


def en_navegador():
    """Respaldo si el sistema no tiene GTK/WebKitGTK: la misma interfaz en el navegador predeterminado."""
    try:
        urllib.request.urlopen(URL, timeout=1).close()
        import webbrowser
        webbrowser.open(URL)
    except OSError:
        os.execve(str(PYTHON), [str(PYTHON), str(APP_DIR / "servidor.py")], entorno_limpio())


if os.path.exists("/proc/driver/nvidia/version"):      # WebKitGTK deja la ventana en blanco con algunas NVIDIA
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
try:
    import gi
    gi.require_version("Gtk", "3.0")
    try:
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        gi.require_version("WebKit2", "4.0")
    from gi.repository import GLib, Gtk, WebKit2
except (ImportError, ValueError):
    if "--probar" in sys.argv:
        sys.exit(1)
    en_navegador()
    sys.exit(0)
if "--probar" in sys.argv:
    sys.exit(0)

ICONO = APP_DIR / "icono.svg"

APPS = {
    "analizador_d2c_starlink": ("Analizador D2C Starlink", APP_DIR / "servidor.py", 8820),
}

DATOS = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "analizador-d2c-starlink"


def responde(url):
    try:
        with urllib.request.urlopen(url, timeout=1):
            return True
    except Exception:
        return False


def carpeta_descargas():
    try:
        d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
    except Exception:
        d = None
    return d or str(Path.home())


class App(Gtk.Application):
    def __init__(self, clave):
        self.clave = clave
        self.nombre, self.script, self.puerto = APPS[clave]
        # El id de la aplicación coincide con el archivo lte-<clave>.desktop:
        # así GNOME muestra en la barra el logo y el nombre de esta app.
        super().__init__(application_id=f"lte.{clave}")
        GLib.set_prgname(f"lte-{clave}")
        GLib.set_application_name(self.nombre)
        self.servidor = None
        self.ventana = None
        self.url = f"http://127.0.0.1:{self.puerto}/"

    # ---------- servidor ----------
    def arrancar_servidor(self):
        if responde(self.url):
            return True
        DATOS.mkdir(parents=True, exist_ok=True)
        log = open(DATOS / f"{self.clave}.log", "w")
        self.servidor = subprocess.Popen(
            [str(PYTHON), str(self.script), "--port", str(self.puerto), "--no-browser"],
            cwd=self.script.parent, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True, env=entorno_limpio())
        for _ in range(60):
            if responde(self.url):
                return True
            if self.servidor.poll() is not None:
                break
            time.sleep(0.2)
        # quizá tomó otro puerto porque el normal estaba ocupado
        try:
            import re
            m = re.search(r"http://127\.0\.0\.1:\d+/", (DATOS / f"{self.clave}.log").read_text())
            if m and responde(m.group(0)):
                self.url = m.group(0)
                return True
        except Exception:
            pass
        return False

    def apagar_servidor(self):
        p = self.servidor
        if not p or p.poll() is not None:
            return
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    # ---------- ventana ----------
    def do_activate(self):
        if self.ventana:
            self.ventana.present()
            return
        # la interfaz es clara: menús desplegables (los <select>) y diálogos en tema claro aunque Ubuntu esté en oscuro
        ajustes = Gtk.Settings.get_default()
        if ajustes is not None:
            ajustes.set_property("gtk-application-prefer-dark-theme", False)
            if "dark" in (ajustes.get_property("gtk-theme-name") or "").lower():
                ajustes.set_property("gtk-theme-name", ajustes.get_property("gtk-theme-name").replace("-dark", "").replace("-Dark", ""))
        self.ventana = Gtk.ApplicationWindow(application=self, title=self.nombre)
        self.ventana.set_default_size(1400, 900)
        self.ventana.set_icon_from_file(str(ICONO))
        self.ventana.maximize()

        if not self.arrancar_servidor():
            self.error(f"No se pudo iniciar {self.nombre}.\n\nRevisa el registro:\n{DATOS / (self.clave + '.log')}")
            return

        perfil = DATOS / f"ventana-{self.clave}"
        gestor = WebKit2.WebsiteDataManager(
            base_data_directory=str(perfil / "datos"),
            base_cache_directory=str(perfil / "cache"))
        contexto = WebKit2.WebContext.new_with_website_data_manager(gestor)
        contexto.connect("download-started", self.descarga)

        vista = WebKit2.WebView.new_with_context(contexto)
        ajustes = vista.get_settings()
        ajustes.set_enable_developer_extras(False)
        ajustes.set_javascript_can_open_windows_automatically(False)
        vista.connect("context-menu", lambda *a: True)  # sin menú "Recargar/Inspeccionar"
        vista.connect("decide-policy", self.politica)
        vista.connect("load-failed", self.fallo_carga)
        vista.load_uri(self.url)

        self.ventana.add(vista)
        self.ventana.show_all()
        self.gesto_pellizco(vista)

    def gesto_pellizco(self, vista):
        """El pellizco del panel tactil: WebKit lo usaria para agrandar TODA la pagina (y se desordena). Se captura
        aqui, antes que WebKit, y se manda a la pagina (window.gestoZoom), que solo lo usa para el mapa."""
        def js(codigo):
            try:
                vista.evaluate_javascript(codigo, -1, None, None, None, None, None)
            except (AttributeError, TypeError):
                vista.run_javascript(codigo, None, None, None)

        g = Gtk.GestureZoom.new(self.ventana)
        g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def inicio(gesto, _seq):
            gesto.set_state(Gtk.EventSequenceState.CLAIMED)
            js("window.gestoZoom&&gestoZoom(1,'inicio')")

        g.connect("begin", inicio)
        g.connect("scale-changed", lambda _g, e: js(f"window.gestoZoom&&gestoZoom({e:.4f},'cambio')"))
        g.connect("end", lambda *_: js("window.gestoZoom&&gestoZoom(1,'fin')"))
        self._gesto = g      # que no lo recoja el recolector

    def politica(self, vista, decision, tipo):
        # Enlaces externos (si los hubiera) se abren en el navegador del sistema.
        if tipo in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
                    WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if uri.startswith(("http://", "https://")) and not uri.startswith(self.url):
                Gtk.show_uri_on_window(self.ventana, uri, Gtk.get_current_event_time())
                decision.ignore()
                return True
        return False

    def fallo_carga(self, vista, evento, uri, err):
        # el servidor puede tardar un poco más: reintentar
        GLib.timeout_add(800, lambda: (vista.load_uri(self.url), False)[1])
        return True

    def descarga(self, contexto, descarga):
        def decidir(d, nombre_sugerido):
            dlg = Gtk.FileChooserNative.new("Guardar archivo", self.ventana,
                                            Gtk.FileChooserAction.SAVE, "_Guardar", "_Cancelar")
            dlg.set_do_overwrite_confirmation(True)
            dlg.set_current_folder(carpeta_descargas())
            dlg.set_current_name(nombre_sugerido or "datos.csv")
            if dlg.run() == Gtk.ResponseType.ACCEPT:
                d.set_destination(dlg.get_uri())
            else:
                d.cancel()
            return True
        descarga.connect("decide-destination", decidir)

    def error(self, texto):
        dlg = Gtk.MessageDialog(transient_for=self.ventana, modal=True,
                                message_type=Gtk.MessageType.ERROR,
                                buttons=Gtk.ButtonsType.CLOSE, text=texto)
        dlg.run()
        dlg.destroy()
        self.quit()

    def do_shutdown(self):
        self.apagar_servidor()
        Gtk.Application.do_shutdown(self)


def main():
    clave = "analizador_d2c_starlink"
    app = App(clave)
    signal.signal(signal.SIGTERM, lambda *a: GLib.idle_add(app.quit))
    sys.exit(app.run([sys.argv[0]]))


if __name__ == "__main__":
    main()

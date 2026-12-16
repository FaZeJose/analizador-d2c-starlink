#!/usr/bin/env bash
# Desinstala el Analizador D2C Starlink de esta PC.
#   ./uninstall.sh              pregunta si también se borran tus datos
#   ./uninstall.sh --conservar  quita el programa y conserva tus datos
#   ./uninstall.sh --todo       quita el programa y borra tus datos
# No toca los paquetes de Ubuntu, la carpeta clonada ni las grabaciones guardadas fuera del programa.
set -uo pipefail
main(){
  local destino datos acceso modo="${1:-}" r x
  destino="${DESTINO:-$HOME/.local/opt/analizador-d2c-starlink}"
  datos="${XDG_DATA_HOME:-$HOME/.local/share}"
  acceso="$datos/applications/lte.analizador_d2c_starlink.desktop"
  case "$modo" in ""|--conservar|--todo) ;; *) sed -n '2,6p' "$0" | sed 's/^# \?//'; exit 1 ;; esac
  [ "$(id -u)" -ne 0 ] || { echo "✖ Ejecútalo con tu usuario, sin sudo." >&2; exit 1; }
  [ -f "$destino/app/servidor.py" ] || [ -f "$destino/.instalado" ] || [ -d "$destino/estado" ] || { echo "No está instalado en $destino."; exit 0; }
  if pgrep -u "$(id -u)" -f "$destino/(app|motor)/[a-z_]+\.py" >/dev/null || pgrep -u "$(id -u)" -f "$destino/entorno/uhd/bin/" >/dev/null; then
    echo "✖ Cierra el programa antes de desinstalarlo." >&2; exit 1; fi
  if [ -z "$modo" ]; then
    read -r -p "¿Desinstalar el Analizador D2C Starlink? [s/N] " r || r=; [[ $r =~ ^[sSyY] ]] || { echo "No se cambió nada."; exit 0; }
    read -r -p "¿Borrar también tus datos (registros, cuentas, catálogo y ajustes)? No se pueden recuperar. [s/N] " r || r=
    if [[ $r =~ ^[sSyY] ]]; then modo=--todo; else modo=--conservar; fi
  fi
  cd / || exit 1
  if grep -qF "$destino/app/" "$acceso" 2>/dev/null; then rm -f "$acceso"; fi
  for x in app motor herramientas licencias LICENSE LICENCIAS.md README.md VERSION actualizar.sh uninstall.sh .origen .instalado entorno entorno.nuevo; do rm -rf "${destino:?}/$x"; done
  if [ "$modo" = --todo ]; then
    for x in estado registros logs permisos config.json; do rm -rf "${destino:?}/$x"; done
    rm -rf "${datos:?}/analizador-d2c-starlink"
  fi
  rmdir "$destino" 2>/dev/null
  if [ -d "$destino" ]; then echo "✔ Desinstalado. Tus datos siguen en $destino"; else echo "✔ Desinstalado por completo."; fi
  if [ -f /etc/sysctl.d/91-d2c-usrp.conf ]; then
    echo "  Queda la configuración de red del USRP, por si otro programa la usa. Para quitarla:"
    echo "    sudo nmcli con delete x300; sudo rm /etc/sysctl.d/91-d2c-usrp.conf"; fi
  exit 0
}
main "$@"

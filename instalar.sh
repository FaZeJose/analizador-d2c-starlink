#!/usr/bin/env bash
# Instalador del Analizador D2C Starlink (Ubuntu 22.04 o posterior, 64 bits).
#   ./instalar.sh              instala o actualiza (conserva tus datos)
#   ./instalar.sh --verificar  comprueba la instalación
#   ./instalar.sh --quitar     desinstala (conserva tus datos)
# No compila nada: usa los programas ya preparados de paquete/. Pide la contraseña solo si falta algún paquete de Ubuntu.
set -uo pipefail
ORIGEN="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DESTINO="${DESTINO:-$HOME/.local/opt/analizador-d2c-starlink}"
DATOS_APP="${XDG_DATA_HOME:-$HOME/.local/share}"
ACCESO="$DATOS_APP/applications/lte.analizador_d2c_starlink.desktop"
PROGRAMA=(app motor herramientas licencias LICENSE LICENCIAS.md README.md VERSION actualizar.sh uninstall.sh)
ok(){ echo "  ✔ $*"; }; mal(){ echo "  ✖ $*"; }; falla(){ echo; echo "✖ $*" >&2; exit 1; }

en_uso(){ pgrep -u "$(id -u)" -f "$DESTINO/(app|motor)/[a-z_]+\.py" >/dev/null || pgrep -u "$(id -u)" -f "$DESTINO/entorno/uhd/bin/" >/dev/null; }

verificar(){
  local r=0 P="$DESTINO/entorno/python/bin/python3"
  env -u PYTHONPATH -u PYTHONHOME PYTHONNOUSERSITE=1 "$P" -c 'import numpy, scipy.fft, scipy.optimize, sgp4, cryptography' 2>/dev/null && ok "Motor de cálculo" || { mal "Motor de cálculo"; r=1; }
  env -u PYTHONPATH -u PYTHONHOME -u LD_LIBRARY_PATH PYTHONNOUSERSITE=1 "$P" -c 'import sys, uhd; sys.exit(not uhd.get_version_string().startswith("4.10.0"))' 2>/dev/null && ok "Soporte del USRP (UHD 4.10)" || { mal "Soporte del USRP (UHD 4.10)"; r=1; }
  if [ -x "$DESTINO/entorno/mib_sib" ] && ! ldd "$DESTINO/entorno/mib_sib" 2>&1 | grep -q "not found"; then ok "Decodificador LTE"; else mal "Decodificador LTE"; r=1; fi
  (cd "$DESTINO/entorno/uhd/images" 2>/dev/null && sha256sum --status -c SHA256SUMS) && ok "Imágenes de FPGA del X300/X310" || { mal "Imágenes de FPGA del X300/X310"; r=1; }
  if /usr/bin/python3 "$DESTINO/app/ventana.py" --probar >/dev/null 2>&1; then ok "Ventana propia"; else echo "  • Sin ventana propia: se abrirá en el navegador predeterminado"; fi
  [ -f "$ACCESO" ] && ok "Icono en el menú de aplicaciones" || { mal "Icono en el menú de aplicaciones"; r=1; }
  return $r
}

case "${1:-}" in
  "") ;;
  --verificar) [ -d "$DESTINO" ] || falla "No está instalado."; verificar; exit ;;
  --quitar) exec "$ORIGEN/uninstall.sh" --conservar ;;
  *) sed -n '2,5p' "$0" | sed 's/^# \?//'; exit 1 ;;
esac

echo "Analizador D2C Starlink"; echo
echo "1/4  Revisando el equipo"
[ "$(id -u)" -ne 0 ] || falla "Ejecútalo con tu usuario, sin sudo. La contraseña se pide solo si hace falta."
[ "$(uname -m)" = x86_64 ] || falla "Solo funciona en PC de 64 bits Intel/AMD."
grep -qw avx2 /proc/cpuinfo && grep -qw fma /proc/cpuinfo || falla "Este procesador no tiene AVX2/FMA (hace falta uno de 2013 en adelante)."
command -v apt-get >/dev/null || falla "Este instalador es para Ubuntu."
. /etc/os-release
if [ "${ID:-}" = ubuntu ] && dpkg --compare-versions "${VERSION_ID:-0}" lt 22.04; then falla "Hace falta Ubuntu 22.04 o posterior (tienes $VERSION_ID)."; fi
en_uso && falla "El programa está abierto: ciérralo y vuelve a ejecutar el instalador."
mkdir -p "$DESTINO" || falla "No se puede escribir en $DESTINO"
[ "$(df -Pk "$DESTINO" | awk 'NR==2{print $4}')" -gt 1000000 ] || falla "Hace falta 1 GB libre en el disco."
(cd "$ORIGEN/paquete" 2>/dev/null && sha256sum --status -c SHA256SUMS) || falla "La descarga está incompleta o dañada: vuelve a clonar el repositorio."
ok "${PRETTY_NAME:-Linux}"

echo "2/4  Paquetes de Ubuntu"
BASE=(ca-certificates xz-utils iputils-ping python3 python3-gi gir1.2-gtk-3.0 librsvg2-common)
f=(); for p in "${BASE[@]}"; do dpkg-query -W -f '${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || f+=("$p"); done
web=1; /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_version("WebKit2","4.1")' 2>/dev/null || web=0
if [ ${#f[@]} -gt 0 ] || [ $web = 0 ]; then
  echo "  Instalando lo que falta (puede pedir tu contraseña)…"
  sudo apt-get update -qq || echo "  • No se pudo actualizar la lista de paquetes; se intenta con la actual."
  if [ ${#f[@]} -gt 0 ]; then sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${f[@]}" >/dev/null || falla "No se pudieron instalar: ${f[*]}"; fi
  # Muestra la interfaz en una ventana propia. Si una versión futura de Ubuntu no lo trae, se usa el navegador.
  [ $web = 1 ] || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends gir1.2-webkit2-4.1 >/dev/null ||
    echo "  • No está el componente de ventana: la interfaz se abrirá en el navegador."
fi
ok "Listos"

echo "3/4  Copiando el programa"
marca="$(sha256sum "$ORIGEN/paquete/SHA256SUMS" | cut -d' ' -f1)"
if [ "$(cat "$DESTINO/entorno/.paquete" 2>/dev/null)" != "$marca" ]; then
  rm -rf "$DESTINO/entorno.nuevo"; mkdir "$DESTINO/entorno.nuevo"
  for t in motor fpga; do tar -xJf "$ORIGEN/paquete/$t.tar.xz" -C "$DESTINO/entorno.nuevo" --strip-components=1 || falla "No se pudo descomprimir $t.tar.xz"; done
  echo "$marca" > "$DESTINO/entorno.nuevo/.paquete"
  rm -rf "$DESTINO/entorno"; mv "$DESTINO/entorno.nuevo" "$DESTINO/entorno"
fi
for x in "${PROGRAMA[@]}"; do rm -rf "${DESTINO:?}/$x"; cp -r "$ORIGEN/$x" "$DESTINO/$x" || falla "No se pudo copiar $x"; done
# Permisos: no reemplazar una lista más nueva que ya se haya cargado en esta PC
version(){ /usr/bin/python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["version"]))' "$1" 2>/dev/null || echo -1; }
mkdir -p "$DESTINO"/{permisos,estado,registros,logs}
if [ "$(version "$ORIGEN/permisos/admins.json")" -gt "$(version "$DESTINO/permisos/admins.json")" ]; then cp "$ORIGEN/permisos/admins.json" "$DESTINO/permisos/"; fi
echo "$ORIGEN" > "$DESTINO/.origen"
ok "$DESTINO"

echo "4/4  Icono y comprobación"
bash "$DESTINO/app/instalar_app.sh" >/dev/null || falla "No se pudo crear el icono del menú"
verificar || falla "La instalación no quedó completa (ver arriba)."
git -C "$ORIGEN" rev-parse HEAD > "$DESTINO/.instalado" 2>/dev/null   # para saber si hay una versión nueva
echo; echo "✔ Instalada la versión $(cat "$DESTINO/VERSION"). Ábrela desde el menú de aplicaciones: «Analizador D2C Starlink»."
echo "  Para actualizar más adelante:  $DESTINO/actualizar.sh"
echo "  Para usar el USRP X300 por cable de red, una sola vez:  $DESTINO/herramientas/configurar_red_usrp.sh"

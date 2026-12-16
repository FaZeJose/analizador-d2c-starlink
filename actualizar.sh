#!/usr/bin/env bash
# Actualiza el Analizador D2C Starlink a la última versión publicada, sin volver a clonar. Conserva tus datos.
#   ./actualizar.sh              descarga los cambios e instala
#   ./actualizar.sh --comprobar  solo dice si hay una versión nueva
set -uo pipefail
main(){
  local aqui destino url rama=main nueva actual instalada
  aqui="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
  destino="${DESTINO:-$HOME/.local/opt/analizador-d2c-starlink}"
  url=https://github.com/FaZeJose/analizador-d2c-starlink.git
  falla(){ echo "✖ $*" >&2; exit 1; }
  [ "$(id -u)" -ne 0 ] || falla "Ejecútalo con tu usuario, sin sudo."
  command -v git >/dev/null || falla "Falta git: sudo apt install git"
  # La carpeta clonada: esta misma, o la que se usó para instalar. Si ya no existe, se descarga de nuevo.
  if [ ! -d "$aqui/.git" ]; then
    aqui="$(cat "$destino/.origen" 2>/dev/null)"
    if [ ! -d "$aqui/.git" ]; then
      [ "${1:-}" != --comprobar ] || falla "No encuentro la carpeta clonada. Ejecuta la actualización sin --comprobar."
      aqui="${XDG_DATA_HOME:-$HOME/.local/share}/analizador-d2c-starlink/repositorio"
      [ -d "$aqui/.git" ] || git clone --depth 1 -b $rama "$url" "$aqui" || falla "No se pudo descargar. Revisa tu internet."
    fi
  fi
  cd "$aqui" || exit 1
  echo "Buscando una versión nueva…"
  git fetch -q origin $rama || falla "No se pudo conectar con GitHub. Revisa tu internet."
  nueva="$(git rev-parse FETCH_HEAD)"; actual="$(git rev-parse HEAD)"; instalada="$(cat "$destino/.instalado" 2>/dev/null)"
  if [ "$instalada" = "$nueva" ]; then echo "✔ Ya tienes la última versión ($(cat "$destino/VERSION" 2>/dev/null))."; exit 0; fi
  echo "Hay una versión nueva: $(git show FETCH_HEAD:VERSION 2>/dev/null)  (instalada: $(cat "$destino/VERSION" 2>/dev/null || echo "anterior a la 1.1 o ninguna"))"
  [ "${1:-}" != --comprobar ] || exit 0
  if pgrep -u "$(id -u)" -f "$destino/(app|motor)/[a-z_]+\.py" >/dev/null; then falla "El programa está abierto: ciérralo y vuelve a ejecutar la actualización."; fi
  if [ "$actual" != "$nueva" ]; then
    git merge -q --ff-only FETCH_HEAD || falla "Hay archivos cambiados a mano en $aqui. Deshazlos con «git -C '$aqui' checkout .» o vuelve a clonar."
  fi
  exec ./instalar.sh
}
main "$@"

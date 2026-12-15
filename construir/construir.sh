#!/usr/bin/env bash
# Regenera paquete/ (motor.tar.xz y fpga.tar.xz). Necesita Docker; tarda bastante porque compila UHD y srsRAN_4G.
set -euo pipefail
D="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"; cd "$D"
docker build ${ESPEJO:+--build-arg ESPEJO="$ESPEJO"} -f construir/Dockerfile -t analizador-d2c-construir .
mkdir -p paquete; c=$(docker create analizador-d2c-construir); T="$(mktemp -d)"; trap 'docker rm "$c" >/dev/null; rm -rf "$T"' EXIT
docker cp "$c:/e" "$T/entorno"
tar -C "$T" --sort=name --owner=0 --group=0 --exclude=entorno/uhd/images -cf - entorno | xz -T0 -8 > paquete/motor.tar.xz
tar -C "$T" --sort=name --owner=0 --group=0 -cf - entorno/uhd/images | xz -T0 -8 > paquete/fpga.tar.xz
(cd paquete && sha256sum motor.tar.xz fpga.tar.xz > SHA256SUMS); ls -lh paquete

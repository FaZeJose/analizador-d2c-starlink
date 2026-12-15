#!/usr/bin/env bash
# Compila mib_sib contra las librerías de srsRAN_4G oficial (base/srsRAN_4G, sin modificar).
set -e
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; S="$D/../base/srsRAN_4G"; B="$D/../base/srsRAN_build"
JOBS="${JOBS:-$(( $(nproc) > 2 ? $(nproc) - 2 : 1 ))}"
# x86-64-v3 = AVX2 + FMA: sirve en cualquier PC de 2013 en adelante (no se ata a la CPU donde se compila)
cmake -S "$S" -B "$B" -DCMAKE_BUILD_TYPE=Release -DGCC_ARCH=x86-64-v3 -DENABLE_WERROR=OFF -DENABLE_SRSUE=OFF \
  -DENABLE_SRSENB=OFF -DENABLE_SRSEPC=OFF -DENABLE_UHD=OFF -DENABLE_BLADERF=OFF -DENABLE_SOAPYSDR=OFF \
  -DENABLE_SKIQ=OFF -DENABLE_ZEROMQ=OFF -DENABLE_GUI=OFF -DENABLE_HARDSIM=OFF
cmake --build "$B" -j "$JOBS" --target srsran_phy srsran_common rrc_asn1
"$D/enlazar.sh"

#!/usr/bin/env bash
# Compila mib_sib.cc y lo enlaza con las librerías estáticas de srsRAN_4G ya compiladas (base/srsRAN_build).
set -e
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; S="$D/../base/srsRAN_4G"; L="$D/../base/srsRAN_build/lib"
# mismas opciones de C++ que usa srsRAN para x86 con AVX2
g++ -std=c++17 -O3 -DNDEBUG -march=x86-64-v3 -mfpmath=sse -mavx2 -DLV_HAVE_AVX2 -DLV_HAVE_AVX -DLV_HAVE_SSE \
  -fno-strict-aliasing -fno-trapping-math -fno-math-errno -Wall -Wno-comment -Wno-reorder -Wno-unused-variable \
  -Wno-unused-but-set-variable -Wno-maybe-uninitialized -I"$S/lib/include" -I"$L/include" "$D/mib_sib.cc" -o "$D/mib_sib.nuevo" \
  -Wl,--start-group "$L/src/phy/libsrsran_phy.a" "$L/src/asn1/librrc_asn1.a" "$L/src/asn1/libasn1_utils.a" \
  "$L/src/common/libsrsran_common.a" "$L/src/support/libsupport.a" "$L/src/srslog/libsrslog.a" -Wl,--end-group \
  -static-libstdc++ -static-libgcc -l:libfftw3f.a -l:libmbedcrypto.a -lpthread -lm
strip "$D/mib_sib.nuevo"; mv "$D/mib_sib.nuevo" "$D/mib_sib"
echo "✔ $D/mib_sib"

#!/usr/bin/env bash
# Dentro del contenedor: junta en /e solo lo que el programa usa y lo deja reubicable ($ORIGIN).
set -euo pipefail
E=/e; I=/uhd/inst; SP="$($E/python/bin/python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
mkdir -p $E/uhd/{bin,lib,images}
cp -L $I/lib/libuhd.so.4.10.0 $E/uhd/lib/
cp $I/bin/{uhd_find_devices,uhd_usrp_probe,uhd_image_loader} $E/uhd/bin/
cp -r "$(find /uhd/inst /uhd/e -type d -path '*-packages/uhd' 2>/dev/null | head -n 1)" "$SP/uhd"
# librerías de Boost que no trae Ubuntu de serie
for f in $E/uhd/lib/libuhd.so.4.10.0 $E/uhd/bin/* "$SP"/uhd/libpyuhd*.so; do
  ldd "$f" | awk '/libboost/{print $3}'
done | sort -u | xargs -r cp -Lt $E/uhd/lib/
PYLIB="$(cd $E/python/lib && ls libpython3.*.so.1.0)"
strip --strip-unneeded $E/uhd/lib/* $E/uhd/bin/* "$SP"/uhd/*.so
patchelf --set-rpath '$ORIGIN:$ORIGIN/../../python/lib' $E/uhd/lib/*
patchelf --set-rpath '$ORIGIN/../lib:$ORIGIN/../../python/lib' $E/uhd/bin/*
patchelf --set-rpath '$ORIGIN/../../../../../uhd/lib:$ORIGIN/../../..' "$SP"/uhd/libpyuhd*.so
echo "libpython: $PYLIB"
# imágenes de FPGA oficiales de esa versión
mkdir -p /img
$E/python/bin/python3 "$(find $I -name 'uhd_images_downloader*' | head -n 1)" -t 'x3.*fpga' -i /img || true
find /img -name 'usrp_x3*_fpga_[HX]G.bit' -exec cp {} $E/uhd/images/ \;
cp /construir/fpga.sha256 $E/uhd/images/SHA256SUMS; (cd $E/uhd/images && sha256sum -c SHA256SUMS)
# fuera lo que no se usa al ejecutar
cd $E/python; rm -rf include share lib/pkgconfig lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* bin/idle* bin/pip* bin/pydoc* bin/2to3*
P=lib/python3.12; rm -rf $P/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,config-*} $P/lib-dynload/_tkinter* "$SP"/pip "$SP"/pip-*
rm -rf "$SP"/uhd/rfnoc_utils; rm -rf "$SP"/numpy/f2py/tests
find $E -type d \( -name tests -o -name __pycache__ \) -prune -exec rm -rf {} +
find $E \( -name '*.pyi' -o -name '*.a' \) -delete
# comprobación final: todo lo que el programa importa y ejecuta
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 $E/python/bin/python3 -c 'import numpy, scipy.fft, scipy.optimize, sgp4, cryptography, uhd; print(uhd.get_version_string()); uhd.usrp.MultiUSRP, uhd.usrp.StreamArgs'

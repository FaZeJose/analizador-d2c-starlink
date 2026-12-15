#!/usr/bin/env bash
# Crea el acceso «Analizador D2C Starlink» en el menú de aplicaciones (solo para tu usuario).
# Desinstalar: ./app/instalar_app.sh --quitar
set -e
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/applications/lte.analizador_d2c_starlink.desktop"
if [ "${1:-}" = "--quitar" ]; then rm -f "$DEST"; echo "Acceso eliminado."; exit 0; fi
mkdir -p "$(dirname "$DEST")"
cat > "$DEST" <<DESK
[Desktop Entry]
Type=Application
Version=1.0
Name=Analizador D2C Starlink
GenericName=Analizador de satélite Direct-to-Cell
Comment=Se sincroniza como un celular con la señal Starlink Direct-to-Cell (solo escucha): PCI, MIB/SIB1, RSRP, SNR, Doppler y satélite
Exec=/usr/bin/python3 $D/ventana.py
Icon=$D/icono.svg
Terminal=false
Categories=Science;Electronics;
Keywords=lte;d2c;starlink;satelite;celular;doppler;usrp;fpga;
StartupNotify=true
StartupWMClass=lte-analizador_d2c_starlink
DESK
chmod +x "$DEST" "$D/ventana.py" "$D/servidor.py"
command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$DEST")" 2>/dev/null || true
echo "Listo: busca «Analizador D2C Starlink» en el menú de aplicaciones."

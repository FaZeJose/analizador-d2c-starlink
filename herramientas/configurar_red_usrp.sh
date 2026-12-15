#!/usr/bin/env bash
# Configura la tarjeta de red cableada de la PC para hablar con el USRP X300 (puerto 1 GbE, 192.168.10.2)
# y los búferes de red que pide UHD. NO transmite nada. Pide sudo.
#   herramientas/configurar_red_usrp.sh                 # elige la interfaz cableada sola (si hay una)
#   herramientas/configurar_red_usrp.sh eno1            # interfaz concreta
#   herramientas/configurar_red_usrp.sh eno1 192.168.10.1/24 9000   # IP/máscara y MTU (9000 solo para 10 GbE)
#   herramientas/configurar_red_usrp.sh --quitar        # borra la conexión «x300»
set -u
CON=x300
if [ "${1:-}" = "--quitar" ]; then sudo nmcli con delete "$CON" && echo "✔ Conexión $CON borrada"; exit $?; fi
command -v nmcli >/dev/null || { echo "✖ Falta NetworkManager (nmcli). Configura la IP 192.168.10.1/24 a mano."; exit 1; }
IF="${1:-}"; IP="${2:-192.168.10.1/24}"; MTU="${3:-1500}"
if [ -z "$IF" ]; then
  mapfile -t cab < <(nmcli -t -f DEVICE,TYPE device | awk -F: '$2=="ethernet"{print $1}')
  if [ ${#cab[@]} -eq 1 ]; then IF=${cab[0]}
  elif [ ${#cab[@]} -eq 0 ]; then echo "✖ No hay interfaz cableada (¿adaptador USB-Ethernet conectado?)"; exit 1
  else echo "Hay varias interfaces cableadas: ${cab[*]}. Indica cuál:  $0 <interfaz>"; exit 1; fi
fi
echo "Interfaz: $IF  ·  IP: $IP  ·  MTU: $MTU  (el X300 queda en 192.168.10.2)"
read -r -p "¿Aplicar? [s/N] " r; [[ $r =~ ^[sSyY] ]] || exit 0
sudo nmcli con delete "$CON" >/dev/null 2>&1
sudo nmcli con add type ethernet ifname "$IF" con-name "$CON" ipv4.method manual ipv4.addresses "$IP" \
     ipv4.never-default yes ipv6.method disabled 802-3-ethernet.mtu "$MTU" connection.autoconnect yes || exit 1
sudo nmcli con up "$CON" || echo "⚠ La conexión se activará cuando conectes el cable al X300"
printf 'net.core.rmem_max=33554432\nnet.core.wmem_max=33554432\n' | sudo tee /etc/sysctl.d/91-d2c-usrp.conf >/dev/null
sudo sysctl -q -p /etc/sysctl.d/91-d2c-usrp.conf
echo "✔ Listo. Comprueba con:  ping -c2 192.168.10.2   y la pestaña «USRP» de la app"

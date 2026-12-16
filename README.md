# Analizador D2C Starlink

Recibe la señal LTE **Starlink Direct-to-Cell** con un USRP X300/X310, se sincroniza como un celular e identifica el
satélite de cada haz. Solo escucha: no transmite. También sirve para celdas LTE FDD terrestres.

## Requisitos

- Ubuntu 22.04, 24.04 o posterior, de escritorio y 64 bits.
- Procesador Intel o AMD con AVX2 (2013 en adelante) y 1 GB libre en el disco.
- USRP X300 o X310 conectado por cable de red.
- Internet, para descargar los elementos orbitales de los satélites.

## Instalar

```bash
git clone https://github.com/FaZeJose/analizador-d2c-starlink.git
cd analizador-d2c-starlink
./instalar.sh
```

No compila nada. Al terminar aparece **Analizador D2C Starlink** en el menú de aplicaciones. El programa queda en
`~/.local/opt/analizador-d2c-starlink`.

## Actualizar

No hace falta volver a clonar. Cierra el programa y, en la carpeta que clonaste, ejecuta:

```bash
./actualizar.sh
```

Descarga solo los cambios, los instala y conserva tus datos. `./actualizar.sh --comprobar` solo dice si hay una versión
nueva. Si ya borraste la carpeta, usa `~/.local/opt/analizador-d2c-starlink/actualizar.sh`.

Si tienes la versión 1.0, que no trae esta orden, la primera vez usa `git pull && ./instalar.sh`.

## Desinstalar

```bash
./uninstall.sh
```

Pregunta antes de borrar y te deja elegir si conservas tus datos. También está en
`~/.local/opt/analizador-d2c-starlink/uninstall.sh`. Para comprobar una instalación: `./instalar.sh --verificar`.

## Conectar el USRP

1. Conecta el X300 por cable de red (puerto SFP+ 0, 1 GbE).
2. Configura la tarjeta de red, una sola vez:
   `~/.local/opt/analizador-d2c-starlink/herramientas/configurar_red_usrp.sh`
3. En la pestaña **USRP** pulsa «Comprobar». Si la FPGA es de otra versión de UHD, la app guía la actualización.

## Usar

| Pestaña | Contenido |
|---|---|
| Seguimiento | celdas recibidas, potencia, SNR, Doppler, PLMN, TAC y Cell ID |
| Constelación DTC | posición y próximos pases de los satélites Direct-to-Cell |
| Satélites | satélites identificados y su historial |
| Registro | eventos de la sesión |
| USRP | comprobación del equipo y de su FPGA |

Pon tu posición en «Observador»: con ella se calcula qué satélites tienes encima. El menú ⋮ explica cada medida.

## Si algo falla

- **El X300 no responde:** comprueba con `ping 192.168.10.2` y repite el paso 2 de «Conectar el USRP».
- **La ventana no abre:** mira `~/.local/share/analizador-d2c-starlink/analizador_d2c_starlink.log`.

## Licencia

AGPL-3.0. Componentes y sus licencias en [LICENCIAS.md](LICENCIAS.md). Los binarios de `paquete/` se regeneran con
`construir/construir.sh` (necesita Docker). Proyecto independiente, sin relación con SpaceX.

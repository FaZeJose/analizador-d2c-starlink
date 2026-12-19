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

## Cómo usarlo, paso a paso

Antes de empezar, conecta el X300 por cable de red (puerto SFP+ 0, 1 GbE) y configura la tarjeta de red **una sola vez**:

```bash
~/.local/opt/analizador-d2c-starlink/herramientas/configurar_red_usrp.sh
```

### Paso 1 · Comprobar el USRP

Abre la pestaña **USRP** y pulsa **Comprobar el USRP** (1). Si todo está bien, a la derecha aparecen el modelo, la IP
y la versión de la FPGA (2). Si la FPGA es de otra versión de UHD, la misma pestaña guía la actualización.

![Paso 1: comprobar el USRP](capturas/1_usrp.png)

### Paso 2 · Elegir la celda que se va a seguir

En la pestaña **Seguimiento**, recuadro **Celda a seguir**, deja marcado **Satelital (D2C)** y pulsa el botón
**Starlink D2C Entel · B2 950** (1). Con eso quedan la **banda 2** (2) y el **EARFCN 950** (3). Debajo debe salir el
mensaje en verde «✓ Bajada 1965,0 MHz…». Si sale en rojo, la banda o el EARFCN están mal.

![Paso 2: banda 2, EARFCN 950](capturas/2_celda.png)

### Paso 3 · Iniciar el seguimiento

En **Señal en vivo**, los **argumentos del X300** (1) ya vienen escritos: `type=x300,addr=192.168.10.2`. Solo cámbialos
si tu X300 tiene otra IP. Pulsa **Iniciar seguimiento** (2). Si el X300 no responde, aparece un aviso rojo que dice qué
revisar.

![Paso 3: iniciar el seguimiento](capturas/3_iniciar.png)

### Paso 4 · Ver los satélites recibidos

En **Celdas vistas en esta sesión** aparece cada haz recibido. Cuando se decodifica su SIB1 salen el **eNB y el
satélite** (1) y el **PLMN** (2). El número del eNB es el del satélite: eNB 11447 = STARLINK-11447.

![Paso 4: celdas y satélites](capturas/4_celdas.png)

### Paso 5 · Constelación DTC

En **Constelación DTC** se ven los satélites Direct-to-Cell en el mapa, en hora de Perú. Busca uno por nombre o número
(1) y a la derecha salen su elevación, cuánto le queda sobre el horizonte y su Doppler (2). En «Próximos pases» están
las horas de aparición y puesta, igual que en Look4Sat.

![Paso 5: constelación](capturas/5_constelacion.png)

Pon tu posición en «Observador»: con ella se calcula qué satélites tienes encima. El menú ⋮ explica cada medida.

| Pestaña | Contenido |
|---|---|
| Seguimiento | celdas recibidas, potencia, SNR, Doppler, PLMN, TAC y Cell ID |
| Constelación DTC | posición y próximos pases de los satélites Direct-to-Cell |
| Satélites | satélites identificados y su historial |
| Registro | eventos de la sesión y sesiones anteriores |
| USRP | comprobación del equipo y de su FPGA |

## Si algo falla

- **El X300 no responde:** comprueba con `ping 192.168.10.2` y repite el paso 2 de «Conectar el USRP».
- **La ventana no abre:** mira `~/.local/share/analizador-d2c-starlink/analizador_d2c_starlink.log`.

## Licencia

AGPL-3.0. Componentes y sus licencias en [LICENCIAS.md](LICENCIAS.md). Los binarios de `paquete/` se regeneran con
`construir/construir.sh` (necesita Docker). Proyecto independiente, sin relación con SpaceX.

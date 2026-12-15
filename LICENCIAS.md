# Licencias

El **Analizador D2C Starlink** se distribuye bajo **AGPL-3.0** (`LICENSE`), porque su decodificador se enlaza con las
librerías de srsRAN_4G, que tienen esa licencia.

| Base | Versión | Licencia | Para qué | Dónde está |
|---|---|---|---|---|
| srsRAN_4G (Software Radio Systems) | 26.10, commit `cc8f48a78`, sin modificar | AGPL-3.0 | cadena LTE: PSS/SSS, PBCH, PDCCH, PDSCH, ASN.1 | `entorno/mib_sib` |
| UHD (Ettus Research / NI) | 4.10.0.0, sin modificar | GPL-3.0 (o posterior) | recepción con el X300, imágenes y grabador de la FPGA | `entorno/uhd` |
| SGP4 (Brandon Rhodes) | 2.27 | MIT | órbitas | `entorno/python` |
| Outfit | — | OFL 1.1 | letra de la interfaz | `app/fuentes` |
| Natural Earth (world-atlas 2.0.2) | — | dominio público | mapa | `app/mundo.json` |
| FFTW | 3.3 (Ubuntu 22.04) | GPL-2.0 (o posterior) | transformadas del decodificador | `entorno/mib_sib` |
| Mbed TLS | 2.28 (Ubuntu 22.04) | Apache-2.0 | dependencia de srsRAN_4G | `entorno/mib_sib` |
| Boost | 1.74 (Ubuntu 22.04) | BSL-1.0 | dependencia de UHD | `entorno/uhd/lib` |
| Python (python-build-standalone) | 3.12 | PSF-2.0 | ejecutar el motor | `entorno/python` |
| NumPy, SciPy, cryptography | ver `*.dist-info` | BSD-3-Clause; Apache-2.0 / BSD | cálculo y firma de permisos | `entorno/python` |

`entorno/` se crea al instalar, a partir de `paquete/`. GTK y WebKitGTK son los de Ubuntu. Los textos completos están en
`licencias/` y, los de Python y sus módulos, dentro de `entorno/python`.

**Código fuente de los binarios:** `decodificador/` en este repositorio, srsRAN_4G (github.com/srsran/srsRAN_4G, commit
`cc8f48a78`) y UHD (github.com/EttusResearch/uhd, etiqueta `v4.10.0.0`), ambos sin modificar. `construir/` contiene las
instrucciones exactas para volver a compilarlos.

Los elementos orbitales se descargan de CelesTrak, la TLE API o Space-Track y tienen sus propias condiciones de uso.
«Starlink» es marca de SpaceX: este programa es independiente y no tiene relación con esa empresa.

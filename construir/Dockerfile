# Compila las partes pesadas sobre Ubuntu 22.04 (glibc 2.35), para que sirvan ahí y en todas las versiones posteriores.
# No hace falta para instalar el programa: solo para regenerar paquete/ (ver construir.sh).
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
ARG ESPEJO=http://archive.ubuntu.com/ubuntu
RUN sed -i -E "s#http://(archive|security).ubuntu.com/ubuntu/?#${ESPEJO}/#" /etc/apt/sources.list \
 && printf 'Acquire::Retries "5";\nAcquire::http::Timeout "20";\nAcquire::http::Pipeline-Depth "0";\n' > /etc/apt/apt.conf.d/80red \
 && apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git build-essential cmake \
    pkg-config patchelf xz-utils unzip libfftw3-dev libmbedtls-dev libboost-chrono-dev libboost-date-time-dev \
    libboost-filesystem-dev libboost-program-options-dev libboost-serialization-dev libboost-system-dev libboost-thread-dev \
    libboost-test-dev libsctp-dev libconfig++-dev
ARG PY_FECHA=20261211
ARG PY_VER=3.12.16
ARG PY_SHA=cd332a11067f6b347839bc5f88a350b0bc00437a1e1db7629d66e03a7d4fba56
RUN curl -fsSL -o /py.tgz "https://github.com/astral-sh/python-build-standalone/releases/download/${PY_FECHA}/cpython-${PY_VER}%2B${PY_FECHA}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz" \
 && echo "${PY_SHA}  /py.tgz" | sha256sum -c && mkdir -p /e && tar xzf /py.tgz -C /e && rm /py.tgz
RUN /e/python/bin/python3 -m pip install -q --no-cache-dir --target /constr mako ruamel.yaml requests setuptools \
 && /e/python/bin/python3 -m pip install -q --no-cache-dir --only-binary :all: numpy scipy cryptography sgp4==2.27
# ---- srsRAN_4G oficial, sin modificar
ARG SRS_SHA=cc8f48a78464c4f1ac70201073279296caa827fd
RUN git init -q /base/srsRAN_4G && cd /base/srsRAN_4G && git fetch -q --depth 1 https://github.com/srsran/srsRAN_4G.git ${SRS_SHA} \
 && git -c advice.detachedHead=false checkout -q FETCH_HEAD
COPY decodificador /decodificador
RUN JOBS=6 bash /decodificador/compilar.sh && cp /decodificador/mib_sib /e/mib_sib
# ---- UHD oficial, sin modificar, solo para la serie X300
ARG UHD_TAG=v4.10.0.0
RUN git clone -q --depth 1 --branch ${UHD_TAG} https://github.com/EttusResearch/uhd.git /uhd
RUN PYTHONPATH=/constr cmake -S /uhd/host -B /uhd/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/uhd/inst \
      -DPYTHON_LIBRARIES=/e/python/lib/libpython3.12.so \
      "-DPYTHON_INCLUDE_DIRS=/e/python/include/python3.12;/e/python/lib/python3.12/site-packages/numpy/_core/include" \
      -DENABLE_PYTHON_API=ON -DPYTHON_EXECUTABLE=/e/python/bin/python3 -DENABLE_X300=ON -DENABLE_USB=OFF -DENABLE_B200=OFF \
      -DENABLE_B100=OFF -DENABLE_USRP1=OFF -DENABLE_USRP2=OFF -DENABLE_N300=OFF -DENABLE_E300=OFF -DENABLE_E320=OFF \
      -DENABLE_X400=OFF -DENABLE_MPMD=OFF -DENABLE_OCTOCLOCK=OFF -DENABLE_DPDK=OFF -DENABLE_SIM=OFF -DENABLE_EXAMPLES=OFF \
      -DENABLE_TESTS=OFF -DENABLE_MANUAL=OFF -DENABLE_DOXYGEN=OFF -DENABLE_MAN_PAGES=OFF
RUN PYTHONPATH=/constr cmake --build /uhd/build -j6 && cmake --install /uhd/build
COPY construir/fpga.sha256 construir/reunir.sh /construir/
RUN PYTHONPATH=/constr bash /construir/reunir.sh

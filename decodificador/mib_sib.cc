// SPDX-License-Identifier: AGPL-3.0-or-later
//
// mib_sib.cc - Lectura de MIB y SIB1 para el Analizador D2C Starlink.
//
// Trabaja DIRECTAMENTE con las librerías de srsRAN_4G oficial (github.com/srsran/srsRAN_4G, sin modificar, en
// ../base/srsRAN_4G): toda la cadena LTE es de srsRAN. Este archivo solo las llama en el orden en que lo hace un
// teléfono al encenderse y escribe el resultado como JSON. No depende de ningún otro programa.
//
// Qué función de srsRAN hace cada paso:
//   PSS/SSS -> PCI ............ srsran_ue_cellsearch_*
//   sincronía (tiempo, CFO) ... srsran_ue_sync_*
//   PBCH -> MIB ............... srsran_ue_mib_*, srsran_pbch_mib_unpack
//   PCFICH/PDCCH -> DCI ....... srsran_pdcch_extract_llr, srsran_ue_dl_find_dl_dci
//   PDSCH -> bits ............. srsran_ue_dl_dci_to_pdsch_grant, srsran_ue_dl_decode_pdsch
//   bits -> PLMN, TAC, ECI .... asn1::rrc::bcch_dl_sch_msg_s (ASN.1 de srsRAN)
//
// Uso (muestras complejas float32 a la tasa de srsRAN para cada ancho de banda):
//   mib_sib mib  --archivo x.cf32                         (1,92 Msps, centro del canal)
//   mib_sib sib1 --archivo x.cf32 --pci N --prb N [--puertos N] [--cfo HZ] [--intentos N] [--max-l N]
//                [--sub-si N] [--sin-ciegas]
// Cada resultado sale en una línea «RESULTADO {json}»; las líneas «DIAG» son de diagnóstico.

#include <getopt.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>
#include <string>
#include <vector>

// srsran.h primero: declara la API C con extern "C"
#include "srsran/srsran.h"
#include "srsran/asn1/rrc/bcch_msg.h"

// ------------------------------------------------------------------ opciones
static const char* g_file       = NULL;
static int         g_pci        = -1;
static uint32_t    g_prb        = 0;
static uint32_t    g_ports      = 1;
static bool        g_cp_ext     = false;
static float       g_cfo_hz     = 0.0f;
static uint32_t    g_sib1_max   = 60;    // ocasiones de SIB1 a probar
static uint32_t    g_blind_maxL = 10;    // PRB máximos de la asignación en la búsqueda a ciegas
static bool        g_blind      = true;  // búsqueda a ciegas del DCI si el PDCCH no decodifica
static uint32_t    g_si_sf_max  = 120;   // subtramas SI (SIB2...) a probar tras el SIB1

static const double   g_psr_min     = 1.5;
static const uint32_t g_max_pss     = 200;  // tramas máximas buscando la PSS (5 ms cada una)
static const uint32_t g_max_pbch    = 60;   // tramas máximas buscando el MIB
static const bool     g_blind_dist  = false;
static const uint32_t g_comb_max    = 64;   // repeticiones del SIB1 combinadas como mucho
static const uint32_t g_si_mcs_max  = 10;
static const uint32_t g_si_cfi      = 0;    // 0 = probar 3, 2 y 1
static const uint32_t g_si_formatos = 7;    // 1 = 1A localizada, 2 = 1A distribuida, 4 = 1C

static volatile sig_atomic_t go_exit = 0;
static void                  sig_int_handler(int) { go_exit = 1; }

// ------------------------------------------------------------------ JSON
static std::string jesc(const char* s)
{
  std::string o;
  for (; s && *s; ++s) {
    if (*s == '"' || *s == '\\') {
      o += '\\';
      o += *s;
    } else if ((unsigned char)*s < 0x20) {
      o += ' ';
    } else {
      o += *s;
    }
  }
  return o;
}

// ------------------------------------------------------------------ lectura de archivo
struct fuente_t {
  FILE*    f;
  uint64_t leidas;
  bool     eof;
};

static int leer(fuente_t* src, cf_t* dst, uint32_t n)
{
  if (src->eof) {
    return -1;
  }
  size_t r = fread(dst, sizeof(cf_t), n, src->f);
  src->leidas += r;
  if (r < n) {
    src->eof = true;
    return -1; // fin del archivo: termina la busqueda
  }
  return (int)n;
}

static int recv_cb(void* h, void* data, uint32_t n, srsran_timestamp_t* t)
{
  return leer((fuente_t*)h, (cf_t*)data, n);
}

static int recv_cb_multi(void* h, cf_t* data[SRSRAN_MAX_CHANNELS], uint32_t n, srsran_timestamp_t* t)
{
  return leer((fuente_t*)h, data[0], n);
}

static bool abrir(fuente_t* src)
{
  src->f      = fopen(g_file, "rb");
  src->leidas = 0;
  src->eof    = false;
  if (!src->f) {
    fprintf(stderr, "No se puede abrir %s\n", g_file);
    return false;
  }
  return true;
}

// ------------------------------------------------------------------ MIB: busca celdas y lee el PBCH
static int leer_mib()
{
  fuente_t src;
  if (!abrir(&src)) {
    return -1;
  }
  srsran_ue_cellsearch_t        cs;
  srsran_ue_cellsearch_result_t found[3];
  bzero(found, sizeof(found));

  if (srsran_ue_cellsearch_init(&cs, g_max_pss, recv_cb, (void*)&src)) {
    fprintf(stderr, "Error iniciando cell search\n");
    return -1;
  }
  srsran_ue_cellsearch_set_nof_valid_frames(&cs, 4);
  int n = srsran_ue_cellsearch_scan(&cs, found, NULL);
  srsran_ue_cellsearch_free(&cs);
  fclose(src.f);

  int nres = 0;
  for (int i = 0; i < 3 && !go_exit; ++i) {
    if (found[i].psr <= 0 || found[i].psr <= g_psr_min) {
      continue;
    }
    // PCI repetido (misma celda vista con varios N_id_2): ya informado
    bool repetido = false;
    for (int j = 0; j < i; ++j) {
      if (found[j].cell_id == found[i].cell_id && found[j].psr > g_psr_min) {
        repetido = true;
      }
    }
    if (repetido) {
      continue;
    }

    srsran_cell_t cell = {};
    cell.id            = found[i].cell_id;
    cell.cp            = found[i].cp;
    cell.nof_prb       = SRSRAN_UE_MIB_NOF_PRB;
    cell.nof_ports     = 0;
    float    cfo       = found[i].cfo;
    uint32_t sfn       = 0;
    int      sfn_off   = 0;
    bool     mib_ok    = false;

    // Volver al inicio del archivo para decodificar el MIB de esta celda
    fuente_t s2;
    if (abrir(&s2)) {
      srsran_ue_mib_sync_t ue_mib;
      uint8_t              bch[SRSRAN_BCH_PAYLOAD_LEN] = {};
      if (srsran_ue_mib_sync_init_multi(&ue_mib, recv_cb_multi, 1, (void*)&s2) == 0 &&
          srsran_ue_mib_sync_set_cell(&ue_mib, cell) == 0) {
        ue_mib.ue_sync.cfo_current_value       = cfo / 15000;
        ue_mib.ue_sync.cfo_is_copied           = true;
        ue_mib.ue_sync.cfo_correct_enable_find = true;
        srsran_sync_set_cfo_cp_enable(&ue_mib.ue_sync.sfind, false, 0);
        int r = srsran_ue_mib_sync_decode(&ue_mib, g_max_pbch, bch, &cell.nof_ports, &sfn_off);
        if (r == 1) {
          srsran_pbch_mib_unpack(bch, &cell, &sfn);
          sfn    = (sfn + sfn_off + 1024) % 1024;
          mib_ok = true;
        }
        cfo = srsran_ue_sync_get_cfo(&ue_mib.ue_sync);
        srsran_ue_mib_sync_free(&ue_mib);
      }
      fclose(s2.f);
    }

    printf("RESULTADO {\"fase\":\"mib\",\"pci\":%u,\"psr\":%.3f,\"cfo_hz\":%.1f,\"cp\":\"%s\","
           "\"mib_ok\":%s,\"prb\":%u,\"ports\":%u,\"sfn\":%u,\"phich\":\"%s\"}\n",
           cell.id,
           found[i].psr,
           cfo,
           cell.cp == SRSRAN_CP_EXT ? "ext" : "norm",
           mib_ok ? "true" : "false",
           mib_ok ? cell.nof_prb : 0,
           mib_ok ? cell.nof_ports : 0,
           sfn,
           mib_ok ? (cell.phich_resources == SRSRAN_PHICH_R_1_6   ? "1/6"
                     : cell.phich_resources == SRSRAN_PHICH_R_1_2 ? "1/2"
                     : cell.phich_resources == SRSRAN_PHICH_R_1   ? "1"
                                                                  : "2")
                  : "");
    fflush(stdout);
    nres++;
  }
  if (nres == 0) {
    printf("RESULTADO {\"fase\":\"mib\",\"pci\":-1,\"psr\":%.3f,\"mib_ok\":false,\"busqueda\":%d}\n",
           found[0].psr,
           n);
  }
  return 0;
}

// ------------------------------------------------------------------ SIB1/SIB2: mensaje BCCH-DL-SCH -> JSON
static std::string g_si_tipos;
// Parsea un BCCH-DL-SCH (SIB1 / SI con SIB2) y rellena los campos JSON
static void parse_bcch(uint8_t* d, uint32_t nbytes, bool& sib1_ok, bool& sib2_ok, std::string& j1, std::string& j2,
                       uint32_t sib1_try)
{
  uint8_t* data[1] = {d};
          asn1::rrc::bcch_dl_sch_msg_s msg;
          asn1::cbit_ref               bref(data[0], nbytes * 8);
          if (msg.unpack(bref) == asn1::SRSASN_SUCCESS &&
              msg.msg.type() == asn1::rrc::bcch_dl_sch_msg_type_c::types_opts::c1) {
            auto& c1 = msg.msg.c1();
            if (c1.type() == asn1::rrc::bcch_dl_sch_msg_type_c::c1_c_::types::sib_type1 && !sib1_ok) {
              sib1_ok          = true;
              const auto& sib1 = c1.sib_type1();
              const auto& acc  = sib1.cell_access_related_info;
              char        buf[512];
              std::string plmns = "[";
              char        prev_mcc[4] = "";
              for (uint32_t i = 0; i < acc.plmn_id_list.size(); ++i) {
                const auto& p      = acc.plmn_id_list[i].plmn_id;
                char        mcc[4] = "", mnc[4] = "";
                if (p.mcc_present) {
                  for (int k = 0; k < 3; ++k)
                    mcc[k] = (char)('0' + p.mcc[k]);
                  mcc[3] = 0;
                  memcpy(prev_mcc, mcc, 4);
                } else {
                  memcpy(mcc, prev_mcc, 4);
                }
                size_t nm = 0;
                for (uint32_t k = 0; k < p.mnc.size() && nm < 3; ++k)
                  mnc[nm++] = (char)('0' + p.mnc[k]);
                mnc[nm] = 0;
                snprintf(buf, sizeof(buf), "%s{\"mcc\":\"%s\",\"mnc\":\"%s\"}", i ? "," : "", mcc, mnc);
                plmns += buf;
              }
              plmns += "]";
              std::string sched;
              for (uint32_t i = 0; i < sib1.sched_info_list.size(); ++i) {
                sched += (i ? " " : "") + std::string("SI-") + std::to_string(i + 1) + ":" +
                         sib1.sched_info_list[i].si_periodicity.to_string() + "[";
                for (uint32_t k = 0; k < sib1.sched_info_list[i].sib_map_info.size(); ++k)
                  sched += (k ? "," : "") + std::string(sib1.sched_info_list[i].sib_map_info[k].to_string());
                sched += "]";
              }
              snprintf(buf,
                       sizeof(buf),
                       ",\"plmn\":%s,\"tac\":%u,\"eci\":%u,\"cell_barred\":\"%s\",\"intra_freq_resel\":\"%s\","
                       "\"q_rx_lev_min_dbm\":%d,\"p_max\":%s,\"freq_band\":%u,\"si_win_ms\":%u,\"si_tag\":%u,",
                       plmns.c_str(),
                       (uint32_t)acc.tac.to_number(),
                       (uint32_t)acc.cell_id.to_number(),
                       acc.cell_barred.to_string(),
                       acc.intra_freq_resel.to_string(),
                       (int)sib1.cell_sel_info.q_rx_lev_min * 2,
                       sib1.p_max_present ? std::to_string((int)sib1.p_max).c_str() : "null",
                       (uint32_t)sib1.freq_band_ind,
                       (uint32_t)sib1.si_win_len.to_number(),
                       (uint32_t)sib1.sys_info_value_tag);
              j1 = std::string(buf) + "\"sched\":\"" + jesc(sched.c_str()) + "\",\"sib1_intentos\":" +
                   std::to_string(sib1_try);
            } else if (c1.type() == asn1::rrc::bcch_dl_sch_msg_type_c::c1_c_::types::sys_info) {
              const auto& si = c1.sys_info();
              if (si.crit_exts.type() == asn1::rrc::sys_info_s::crit_exts_c_::types_opts::sys_info_r8) {
                for (const auto& it : si.crit_exts.sys_info_r8().sib_type_and_info) {
                  g_si_tipos += std::string(g_si_tipos.empty() ? "" : ",") + it.type().to_string();
                  if (it.type() == asn1::rrc::sib_info_item_c::types_opts::sib2) {
                    const auto& s2 = it.sib2();
                    char        buf[300];
                    snprintf(buf,
                             sizeof(buf),
                             ",\"ac_barring\":%s,\"mbsfn\":%s,\"ul_earfcn\":%s,\"ul_bw_prb\":%u,"
                             "\"add_spec_emission\":%u,\"time_align\":\"%s\"",
                             s2.ac_barr_info_present ? "true" : "false",
                             s2.mbsfn_sf_cfg_list_present ? "true" : "false",
                             s2.freq_info.ul_carrier_freq_present
                                 ? std::to_string((uint32_t)s2.freq_info.ul_carrier_freq).c_str()
                                 : "null",
                             s2.freq_info.ul_bw_present ? (uint32_t)s2.freq_info.ul_bw.to_number() : 0,
                             (uint32_t)s2.freq_info.add_spec_emission,
                             s2.time_align_timer_common.to_string());
                    j2      = buf;
                    sib2_ok = true;
                    break;
                  }
                }
              }
            }
          }
}

// ------------------------------------------------------------------ SIB1 con señal muy débil o pisada
// - PHICH y puertos tomados del MIB (no fijos)
// - CFI forzado 1..3 si el PCFICH falla
// - si se encuentra el DCI: combinación suave de las repeticiones del SIB1 (RV según el SFN)
// - si no: búsqueda a ciegas de asignaciones DCI 1A (posición, L, MCS, N_PRB1A, CFI), validada por CRC y ASN.1
static int leer_sib1()
{
  if (g_pci < 0 || g_prb == 0) {
    fprintf(stderr, "«sib1» necesita --pci y --prb\n");
    return -1;
  }
  fuente_t src;
  if (!abrir(&src)) {
    return -1;
  }
  srsran_cell_t cell   = {};
  cell.id              = (uint32_t)g_pci;
  cell.nof_prb         = g_prb;
  cell.nof_ports       = g_ports;
  cell.cp              = g_cp_ext ? SRSRAN_CP_EXT : SRSRAN_CP_NORM;
  cell.phich_length    = SRSRAN_PHICH_NORM;
  cell.phich_resources = SRSRAN_PHICH_R_1;
  cell.frame_type      = SRSRAN_FDD;

  srsran_ue_sync_t       ue_sync = {};
  srsran_ue_dl_t         ue_dl   = {};
  srsran_ue_mib_t        ue_mib  = {};
  srsran_softbuffer_rx_t sb_uno = {}, sb_comb = {}, sb_dummy = {};
  cf_t*                  sf_buffer[SRSRAN_MAX_PORTS] = {};
  uint8_t*               data                         = (uint8_t*)calloc(2000 * 8, 1);
  const uint32_t         max_samples                  = 3 * SRSRAN_SF_LEN_PRB(cell.nof_prb);
  sf_buffer[0]                                        = srsran_vec_cf_malloc(max_samples);

  if (srsran_ue_sync_init_multi_decim(&ue_sync, cell.nof_prb, false, recv_cb_multi, 1, (void*)&src, 0) ||
      srsran_ue_sync_set_cell(&ue_sync, cell) || srsran_ue_mib_init(&ue_mib, sf_buffer[0], cell.nof_prb) ||
      srsran_ue_mib_set_cell(&ue_mib, cell) || srsran_ue_dl_init(&ue_dl, sf_buffer, cell.nof_prb, 1) ||
      srsran_ue_dl_set_cell(&ue_dl, cell)) {
    fprintf(stderr, "Error inicializando la cadena de recepcion\n");
    return -1;
  }
  ue_sync.cfo_current_value        = g_cfo_hz / 15000.0f;
  ue_sync.cfo_is_copied            = true;
  ue_sync.cfo_correct_enable_find  = true;
  ue_sync.cfo_correct_enable_track = true;
  srsran_sync_set_cfo_cp_enable(&ue_sync.sfind, false, 0);
  srsran_softbuffer_rx_init(&sb_uno, cell.nof_prb);
  srsran_softbuffer_rx_init(&sb_comb, cell.nof_prb);
  srsran_softbuffer_rx_init(&sb_dummy, cell.nof_prb);

  srsran_ue_dl_cfg_t ue_dl_cfg                = {};
  srsran_dl_sf_cfg_t dl_sf                    = {};
  srsran_pdsch_cfg_t pdsch_cfg                = {};
  pdsch_cfg.rnti                              = SRSRAN_SIRNTI;
  pdsch_cfg.max_nof_iterations                = 8;
  ue_dl_cfg.chest_cfg.estimator_alg           = SRSRAN_ESTIMATOR_ALG_INTERPOLATE;
  ue_dl_cfg.chest_cfg.sync_error_enable       = true;
  ue_dl_cfg.chest_cfg.cfo_estimate_enable     = false;
  ue_dl_cfg.chest_cfg.cfo_estimate_sf_mask    = 1023;
  ue_dl_cfg.chest_cfg.noise_alg               = SRSRAN_NOISE_ALG_REFS;
  ue_dl_cfg.cfg.dci_common_ss                 = true;
  ue_dl_cfg.cfg.pdsch.use_tbs_index_alt       = false;
  pdsch_cfg.softbuffers.rx[0]                 = &sb_uno;
  pdsch_cfg.softbuffers.rx[1]                 = &sb_dummy;

  bool        mib_ok = false, sib1_ok = false, sib2_ok = false;
  uint32_t    sfn = 0, mib_try = 0, occ = 0, n_dci = 0, n_comb = 0, comb_tbs = 0;
  bool        tengo_dci = false;
  srsran_dci_dl_t dci_conocido = {};
  uint32_t    cfi_conocido = 0;
  std::string j1, j2;
  std::string via;
  uint64_t    n_hip = 0;

  auto decodificar = [&](srsran_dci_dl_t dci, uint32_t cfi, uint32_t rv, srsran_softbuffer_rx_t* sb, bool reset) -> bool {
    dl_sf.cfi = cfi;
    srsran_pdsch_grant_t g = {};
    if (srsran_ue_dl_dci_to_pdsch_grant(&ue_dl, &dl_sf, &ue_dl_cfg, &dci, &g)) {
      return false;
    }
    if (!g.tb[0].enabled || g.tb[0].tbs == 0) {
      return false;
    }
    g.tb[0].rv          = (int)rv;
    pdsch_cfg.grant     = g;
    pdsch_cfg.softbuffers.rx[0] = sb;
    if (reset) {
      srsran_softbuffer_rx_reset_tbs(sb, (uint32_t)g.tb[0].tbs);
    }
    srsran_pdsch_res_t res[SRSRAN_MAX_CODEWORDS] = {};
    res[0].payload                               = data;
    if (srsran_ue_dl_decode_pdsch(&ue_dl, &dl_sf, &pdsch_cfg, res)) {
      return false;
    }
    n_hip++;
    if (!res[0].crc) {
      return false;
    }
    {
      uint32_t nb = (g.tb[0].tbs + 7) / 8, nz = 0;
      for (uint32_t i = 0; i < nb; ++i)
        nz += data[i] != 0;
      if (nz == 0) {
        return false; // CRC de una carga de ceros: falso positivo
      }
    }
    bool s1 = sib1_ok, s2 = sib2_ok;
    parse_bcch(data, (g.tb[0].tbs + 7) / 8, sib1_ok, sib2_ok, j1, j2, occ);
    {
      char str[256];
      srsran_dci_dl_info(&dci, str, sizeof(str));
      printf("DIAG CRC OK tti=%u cfi=%u rv=%u tbs=%d -> %s | %s\n", dl_sf.tti, cfi, rv, g.tb[0].tbs,
             (sib1_ok && !s1) ? "SIB1" : ((sib2_ok && !s2) ? "SI(SIB2)" : "otro/no parsea"), str);
      fflush(stdout);
    }
    return sib1_ok && !s1;
  };

  uint32_t si_sf = 0;
  std::vector<srsran_dci_dl_t> hip_si;
  {
    auto base = []() {
      srsran_dci_dl_t d   = {};
      d.rnti              = SRSRAN_SIRNTI;
      d.alloc_type        = SRSRAN_RA_ALLOC_TYPE2;
      d.type2_alloc.n_gap = srsran_ra_type2_t::SRSRAN_RA_TYPE2_NG1;
      d.tb[1].rv          = 1;
      return d;
    };
    uint32_t N = cell.nof_prb;
    if (g_si_formatos & 1) // 1A localizada
      for (uint32_t L = 1; L <= std::min(g_blind_maxL, N); ++L)
        for (uint32_t st = 0; st + L <= N; ++st)
          for (uint32_t np = 0; np < 2; ++np)
            for (uint32_t mcs = 0; mcs < g_si_mcs_max; ++mcs) {
              srsran_dci_dl_t d   = base();
              d.format            = SRSRAN_DCI_FORMAT1A;
              d.type2_alloc.mode  = srsran_ra_type2_t::SRSRAN_RA_TYPE2_LOC;
              d.type2_alloc.n_prb1a = np ? srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_3 : srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_2;
              d.type2_alloc.riv   = srsran_ra_type2_to_riv(L, st, N);
              d.tb[0].mcs_idx     = mcs;
              hip_si.push_back(d);
            }
    if (g_si_formatos & 2) { // 1A distribuida (gap 1)
      uint32_t nv = srsran_ra_type2_n_vrb_dl(N, true);
      for (uint32_t L = 1; L <= std::min(g_blind_maxL, nv); ++L)
        for (uint32_t st = 0; st + L <= nv; ++st)
          for (uint32_t np = 0; np < 2; ++np)
            for (uint32_t mcs = 0; mcs < g_si_mcs_max; ++mcs) {
              srsran_dci_dl_t d   = base();
              d.format            = SRSRAN_DCI_FORMAT1A;
              d.type2_alloc.mode  = srsran_ra_type2_t::SRSRAN_RA_TYPE2_DIST;
              d.type2_alloc.n_prb1a = np ? srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_3 : srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_2;
              d.type2_alloc.riv   = srsran_ra_type2_to_riv(L, st, N);
              d.tb[0].mcs_idx     = mcs;
              hip_si.push_back(d);
            }
    }
    if (g_si_formatos & 4) { // 1C (siempre distribuida, pasos de N_step PRB)
      uint32_t step = srsran_ra_type2_n_rb_step(N);
      uint32_t nv   = srsran_ra_type2_n_vrb_dl(N, true) / step;
      for (uint32_t L = 1; L <= nv; ++L)
        for (uint32_t st = 0; st + L <= nv; ++st)
          for (uint32_t tbs = 0; tbs < 32; ++tbs) {
            srsran_dci_dl_t d  = base();
            d.format           = SRSRAN_DCI_FORMAT1C;
            d.type2_alloc.mode = srsran_ra_type2_t::SRSRAN_RA_TYPE2_DIST;
            d.type2_alloc.riv  = srsran_ra_type2_to_riv(L, st, nv);
            d.tb[0].mcs_idx    = tbs;
            hip_si.push_back(d);
          }
    }
    printf("DIAG hipotesis SI por subtrama y CFI: %zu\n", hip_si.size());
  }
  for (uint32_t count = 0; count < 200000 && !go_exit && !(sib1_ok && sib2_ok) && si_sf < g_si_sf_max; ++count) {
    cf_t* buffers[SRSRAN_MAX_CHANNELS] = {};
    buffers[0]                         = sf_buffer[0];
    int r                              = srsran_ue_sync_zerocopy(&ue_sync, buffers, max_samples);
    if (r < 0) {
      break;
    }
    if (r != 1) {
      continue;
    }
    uint32_t sf_idx = srsran_ue_sync_get_sfidx(&ue_sync);
    if (sf_idx == 0 && !mib_ok) {
      uint8_t  bch[SRSRAN_BCH_PAYLOAD_LEN] = {};
      int      sfn_off                     = 0;
      uint32_t nports                      = 0;
      mib_try++;
      if (srsran_ue_mib_decode(&ue_mib, bch, &nports, &sfn_off) == SRSRAN_UE_MIB_FOUND) {
        srsran_cell_t c = cell;
        srsran_pbch_mib_unpack(bch, &c, &sfn);
        sfn                  = (sfn + sfn_off + 1024) % 1024;
        cell.phich_length    = c.phich_length;
        cell.phich_resources = c.phich_resources;
        if (nports > 0) {
          cell.nof_ports = nports;
        }
        srsran_ue_dl_set_cell(&ue_dl, cell);
        mib_ok = true;
        printf("DIAG MIB ok: prb=%u puertos=%u phich_len=%s phich_res=%d sfn=%u\n", c.nof_prb, cell.nof_ports,
               cell.phich_length == SRSRAN_PHICH_EXT ? "ext" : "norm", (int)cell.phich_resources, sfn);
        fflush(stdout);
      }
    }
    // ventanas SI-1 / SI-2 (periodo 32 tramas, ventana 20 ms) una vez decodificado el SIB1
    if (mib_ok && sib1_ok && !sib2_ok) {
      uint32_t pos = (sfn % 32) * 10 + sf_idx;
      bool     es_sib1 = (sf_idx == 5 && (sfn % 2) == 0);
      if (pos < 40 && !es_sib1) {
        si_sf++;
        uint32_t i  = pos % 20;
        uint32_t rv = ((uint32_t)ceilf(1.5f * (i % 4))) % 4;
        dl_sf.tti     = sfn * 10 + sf_idx;
        dl_sf.sf_type = SRSRAN_SF_NORM;
        ue_dl_cfg.cfg.tm = cell.nof_ports == 1 ? SRSRAN_TM1 : SRSRAN_TM2;
        if (srsran_ue_dl_decode_fft_estimate(&ue_dl, &dl_sf, &ue_dl_cfg) >= 0) {
          uint32_t antes = (uint32_t)g_si_tipos.size();
          uint32_t cfis[3] = {3, 2, 1};
          if (g_si_cfi) cfis[0] = g_si_cfi;
          for (uint32_t ci = 0; ci < (g_si_cfi ? 1u : 3u) && g_si_tipos.size() == antes; ++ci) {
            for (size_t h = 0; h < hip_si.size() && g_si_tipos.size() == antes; ++h) {
              srsran_dci_dl_t d = hip_si[h];
              d.tb[0].rv        = (int)rv;
              decodificar(d, cfis[ci], rv, &sb_uno, true);
            }
          }
          printf("DIAG SI sfn=%u sf=%u (ventana SI-%u, rv=%u): %s\n", sfn, sf_idx, pos / 20 + 1, rv,
                 g_si_tipos.size() == antes ? "nada" : g_si_tipos.c_str());
          fflush(stdout);
        }
      }
    }
    if (mib_ok && !sib1_ok && sf_idx == 5 && (sfn % 2) == 0) {
      occ++;
      dl_sf.tti     = sfn * 10 + sf_idx;
      dl_sf.sf_type = SRSRAN_SF_NORM;
      ue_dl_cfg.cfg.tm = cell.nof_ports == 1 ? SRSRAN_TM1 : SRSRAN_TM2;
      uint32_t k  = (sfn / 2) % 4;
      uint32_t rv = ((uint32_t)ceilf(1.5f * k)) % 4;
      if (srsran_ue_dl_decode_fft_estimate(&ue_dl, &dl_sf, &ue_dl_cfg) < 0) {
        continue;
      }
      uint32_t cfi_est = dl_sf.cfi;
      float    snr     = ue_dl.chest_res.snr_db;
      // 1) DCI con CFI estimado y forzado
      srsran_dci_dl_t dci[SRSRAN_MAX_DCI_MSG] = {};
      int             nd                      = 0;
      uint32_t        cfi_ok                  = 0;
      uint32_t        orden[4]                = {cfi_est, 1, 2, 3};
      for (int i = 0; i < 4 && nd <= 0; ++i) {
        if (i > 0 && orden[i] == cfi_est) {
          continue;
        }
        dl_sf.cfi = orden[i];
        if (srsran_pdcch_extract_llr(&ue_dl.pdcch, &dl_sf, &ue_dl.chest_res, ue_dl.sf_symbols)) {
          continue;
        }
        nd = srsran_ue_dl_find_dl_dci(&ue_dl, &dl_sf, &ue_dl_cfg, SRSRAN_SIRNTI, dci);
        if (nd > 0) {
          cfi_ok = orden[i];
        }
      }
      if (nd > 0) {
        n_dci++;
        char str[256];
        srsran_dci_dl_info(&dci[0], str, sizeof(str));
        printf("DIAG occ=%u sfn=%u snr=%.1f cfi_est=%u DCI con cfi=%u: %s\n", occ, sfn, snr, cfi_est, cfi_ok, str);
        if (decodificar(dci[0], cfi_ok, rv, &sb_uno, true)) {
          via = "dci";
        }
        if (!tengo_dci) {
          tengo_dci    = true;
          dci_conocido = dci[0];
          cfi_conocido = cfi_ok;
        }
      } else {
        printf("DIAG occ=%u sfn=%u snr=%.1f cfi_est=%u sin DCI\n", occ, sfn, snr, cfi_est);
      }
      fflush(stdout);
      // 2) combinacion con el DCI conocido
      if (!sib1_ok && tengo_dci) {
        srsran_dci_dl_t d = dci_conocido;
        bool reset = (n_comb == 0) || (n_comb >= g_comb_max);
        if (reset) {
          n_comb = 0;
        }
        if (decodificar(d, cfi_conocido, rv, &sb_comb, reset)) {
          via = "combinacion(" + std::to_string(n_comb + 1) + ")";
        }
        comb_tbs = pdsch_cfg.grant.tb[0].tbs;
        n_comb++;
      }
      // 3) busqueda a ciegas (solo si nunca hubo DCI)
      if (!sib1_ok && !tengo_dci && g_blind) {
        for (uint32_t cfi = 1; cfi <= 3 && !sib1_ok; ++cfi) {
          for (int dist = 0; dist <= (g_blind_dist ? 1 : 0) && !sib1_ok; ++dist) {
            for (uint32_t L = 1; L <= g_blind_maxL && !sib1_ok; ++L) {
              for (uint32_t st = 0; st + L <= cell.nof_prb && !sib1_ok; ++st) {
                for (uint32_t nprb = 0; nprb < 2 && !sib1_ok; ++nprb) {
                  for (uint32_t mcs = 0; mcs < 10 && !sib1_ok; ++mcs) {
                    srsran_dci_dl_t d       = {};
                    d.rnti                  = SRSRAN_SIRNTI;
                    d.format                = SRSRAN_DCI_FORMAT1A;
                    d.alloc_type            = SRSRAN_RA_ALLOC_TYPE2;
                    d.type2_alloc.mode      = dist ? srsran_ra_type2_t::SRSRAN_RA_TYPE2_DIST : srsran_ra_type2_t::SRSRAN_RA_TYPE2_LOC;
                    d.type2_alloc.n_gap     = srsran_ra_type2_t::SRSRAN_RA_TYPE2_NG1;
                    d.type2_alloc.n_prb1a   = nprb ? srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_3 : srsran_ra_type2_t::SRSRAN_RA_TYPE2_NPRB1A_2;
                    d.type2_alloc.riv       = srsran_ra_type2_to_riv(L, st, cell.nof_prb);
                    d.tb[0].mcs_idx         = mcs;
                    d.tb[0].rv              = (int)rv;
                    d.tb[1].mcs_idx         = 0;
                    d.tb[1].rv              = 1; // TB2 desactivado
                    if (decodificar(d, cfi, rv, &sb_uno, true)) {
                      char b[160];
                      snprintf(b, sizeof(b), "ciegas(cfi=%u,%s,L=%u,ini=%u,mcs=%u,nprb1a=%u)", cfi, dist ? "dist" : "loc", L, st, mcs, nprb ? 3 : 2);
                      via = b;
                    }
                  }
                }
              }
            }
          }
        }
        printf("DIAG occ=%u ciegas: %llu hipotesis probadas en total\n", occ, (unsigned long long)n_hip);
        fflush(stdout);
      }
      if (occ >= g_sib1_max) {
        break;
      }
    }
    if (sf_idx == 9 && mib_ok) {
      sfn = (sfn + 1) % 1024;
    }
  }
  float snr = ue_dl.chest_res.snr_db;
  printf("RESULTADO {\"fase\":\"sib1\",\"pci\":%u,\"prb\":%u,\"mib_ok\":%s,\"sib1_ok\":%s,\"sib2_ok\":%s,\"via\":\"%s\","
         "\"ocasiones\":%u,\"dci_encontrados\":%u,\"tbs_comb\":%u,\"si_tipos\":\"%s\",\"cfo_hz\":%.1f,\"snr_db\":%.1f%s%s}\n",
         cell.id, cell.nof_prb, mib_ok ? "true" : "false", sib1_ok ? "true" : "false", sib2_ok ? "true" : "false",
         jesc(via.c_str()).c_str(), occ, n_dci, comb_tbs, g_si_tipos.c_str(), srsran_ue_sync_get_cfo(&ue_sync), isfinite(snr) ? snr : -99.0f,
         j1.empty() ? "" : j1.c_str(), j2.c_str());
  fflush(stdout);
  srsran_ue_mib_free(&ue_mib);
  srsran_ue_dl_free(&ue_dl);
  srsran_ue_sync_free(&ue_sync);
  srsran_softbuffer_rx_free(&sb_uno);
  srsran_softbuffer_rx_free(&sb_comb);
  srsran_softbuffer_rx_free(&sb_dummy);
  free(data);
  free(sf_buffer[0]);
  fclose(src.f);
  return 0;
}

static void uso(const char* p)
{
  fprintf(stderr,
          "Uso:\n  %s mib  --archivo x.cf32\n"
          "  %s sib1 --archivo x.cf32 --pci N --prb N [--puertos N] [--cfo HZ] [--intentos N] [--max-l N] "
          "[--sub-si N] [--sin-ciegas] [--cp-ext]\n",
          p,
          p);
}

int main(int argc, char** argv)
{
  static const struct option ops[] = {{"archivo", required_argument, 0, 'f'},
                                      {"pci", required_argument, 0, 'c'},
                                      {"prb", required_argument, 0, 'r'},
                                      {"puertos", required_argument, 0, 't'},
                                      {"cfo", required_argument, 0, 'o'},
                                      {"intentos", required_argument, 0, 's'},
                                      {"max-l", required_argument, 0, 'L'},
                                      {"sub-si", required_argument, 0, 'S'},
                                      {"sin-ciegas", no_argument, 0, 'B'},
                                      {"cp-ext", no_argument, 0, 'e'},
                                      {0, 0, 0, 0}};
  if (argc < 2) {
    uso(argv[0]);
    return 1;
  }
  const std::string orden = argv[1];
  int               opt;
  optind = 2;
  while ((opt = getopt_long(argc, argv, "", ops, NULL)) != -1) {
    switch (opt) {
      case 'f': g_file = optarg; break;
      case 'c': g_pci = (int)strtol(optarg, NULL, 10); break;
      case 'r': g_prb = (uint32_t)strtoul(optarg, NULL, 10); break;
      case 't': g_ports = (uint32_t)strtoul(optarg, NULL, 10); break;
      case 'o': g_cfo_hz = strtof(optarg, NULL); break;
      case 's': g_sib1_max = (uint32_t)strtoul(optarg, NULL, 10); break;
      case 'L': g_blind_maxL = (uint32_t)strtoul(optarg, NULL, 10); break;
      case 'S': g_si_sf_max = (uint32_t)strtoul(optarg, NULL, 10); break;
      case 'B': g_blind = false; break;
      case 'e': g_cp_ext = true; break;
      default: uso(argv[0]); return 1;
    }
  }
  if (!g_file || (orden != "mib" && orden != "sib1")) {
    uso(argv[0]);
    return 1;
  }
  signal(SIGINT, sig_int_handler);
  signal(SIGTERM, sig_int_handler);
  return (orden == "mib" ? leer_mib() : leer_sib1()) < 0 ? 1 : 0;
}

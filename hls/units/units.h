// units.h: configuration and top-level signatures for the per-component unit builds.
// Each unit top is a thin wrapper that instantiates one component for one configuration,
// so a component can be C-simulated, synthesised and co-simulated on its own.

#ifndef UNITS_H
#define UNITS_H

#include "hca_spec.h"

#ifndef HCA_CFG
#define HCA_CFG CfgLandslide16
#endif

#define HCA_STR2(x) #x
#define HCA_STR(x) HCA_STR2(x)

#ifdef HCA_ND_PIPE
typedef hca::HcaCfg<hca::HCA_CFG::W_ND, hca::HCA_CFG::DIR, hca::HCA_CFG::HARM_EN, HCA_ND_PIPE> Cfg;
#else
typedef hca::HCA_CFG Cfg;
#endif

static const char *const CFG_NAME = HCA_STR(HCA_CFG);  // vectors/<CFG_NAME>/<case>/

void u_top(hls::stream<hca::scl_t> &in, hls::stream<hca::scl_t> &out);

void c1_top(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
            hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
            hca::l2a_off_t off_t1, hca::l2a_off_t off_t2,
            hls::stream<Cfg::band_px_t> &out);

void c2_top(hls::stream<Cfg::band_px_t> &in,
            const hca::gain_t gain[2][2], const hca::boff_t offset[2][2],
            hls::stream<Cfg::band_px_t> &out);

void c3_top(hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
            hca::clsmask_t invalid_classes, hls::stream<Cfg::mask_px_t> &out);

void c4_top(hls::stream<Cfg::band_px_t> &in, hls::stream<Cfg::nd_px_t> &out);

void c5_top(hls::stream<Cfg::nd_px_t> &in, Cfg::thr_t T, hls::stream<Cfg::chg_px_t> &out);

void c6_top(hls::stream<Cfg::chg_px_t> &chg, hls::stream<Cfg::mask_px_t> &mask,
            hca::frac_t P, hca::cnt_t V_min, hls::stream<Cfg::tile_result_t> &result);

#endif
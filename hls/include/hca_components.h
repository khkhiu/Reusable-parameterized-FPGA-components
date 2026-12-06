// hca_components.h: component signatures (spec section 6). Pixel streams carry
// TILE_PIX values, SCL streams LR_PIX.
#ifndef HCA_COMPONENTS_H
#define HCA_COMPONENTS_H

#include <hls_stream.h>
#include "hca_config.h"

namespace hca {

// 6 - Component signatures
// Reads LR_PIX values, writes TILE_PIX values.
void u_upsample_scl(hls::stream<scl_t> &in, hls::stream<scl_t> &out);
 
// C1: band stream synchronization + L2A offset. Each input carries TILE_PIX values.
template <class Cfg>
void c1_band_sync(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
				  hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
				  l2a_off_t off_t1, l2a_off_t off_t2,
				  hls::stream<typename Cfg::band_px_t> &out);
 
// C2: radiometric harmonisation. Instantiated only when Cfg::HARM_EN.
template <class Cfg>
void c2_harmonise(hls::stream<typename Cfg::band_px_t> &in,
                  const gain_t gain[2][2], const boff_t offset[2][2],
                  hls::stream<typename Cfg::band_px_t> &out);
 
// C3: validity mask. Each SCL input carries LR_PIX values; C3 instantiates one U per date internally.
template <class Cfg>
void c3_mask(hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
             clsmask_t invalid_classes,
             hls::stream<typename Cfg::mask_px_t> &out);
 
// C4: normalized difference, both dates.
template <class Cfg>
void c4_nd(hls::stream<typename Cfg::band_px_t> &in,
           hls::stream<typename Cfg::nd_px_t> &out);
 
// C5: temporal comparison, index only (no mask input).
template <class Cfg>
void c5_temporal(hls::stream<typename Cfg::nd_px_t> &in,
                 typename Cfg::thr_t T,
                 hls::stream<typename Cfg::chg_px_t> &out);
 
// C6: mask combination, tile accumulation and decision. The result leaves
// through a one-element stream, which is legal inside a dataflow region on
// every tool version, unlike scalar outputs.
template <class Cfg>
void c6_tile(hls::stream<typename Cfg::chg_px_t> &chg,
             hls::stream<typename Cfg::mask_px_t> &mask,
             frac_t P, cnt_t V_min,
             hls::stream<typename Cfg::tile_result_t> &result);

} // namespace hca
#endif

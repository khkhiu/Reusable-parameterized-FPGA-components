// hca_hazards.h: band routing and default registers per hazard (spec section 5).
#ifndef HCA_HAZARDS_H
#define HCA_HAZARDS_H

#include "hca_config.h"

namespace hca {

enum S2Band { S2_B03 = 3, S2_B04 = 4, S2_B08 = 8, S2_B12 = 12 };   // B12 is 20 m, the others 10 m
 
struct Routing { S2Band a, b; };
static const Routing ROUTE_LANDSLIDE = { S2_B08, S2_B04 }; // NDVI
static const Routing ROUTE_FLOOD     = { S2_B03, S2_B08 }; // NDWI
static const Routing ROUTE_BURN      = { S2_B08, S2_B12 }; // NBR
static const unsigned INVALID_LANDSLIDE = INVALID_BASE | (1u << SCL_WATER);
static const unsigned INVALID_FLOOD     = INVALID_BASE;
static const unsigned INVALID_BURN      = INVALID_BASE;
 
template <class Cfg>
inline void common_defaults(typename Cfg::regs_t &r) {
    for (int d = 0; d < 2; d++) {
        r.l2a_offset[d] = 1000; // processing baseline >= 04.00
        for (int s = 0; s < 2; s++) {
            r.gain[d][s]   = 1.0;
            r.offset[d][s] = 0;
        }
    }
    r.V_min = TILE_PIX / 4; // 16,384 pixels
}
 
template <class Cfg>
inline void landslide_defaults(typename Cfg::regs_t &r) {
    common_defaults<Cfg>(r);
    r.invalid_classes = INVALID_LANDSLIDE;
    r.T = 0.2; // PLACEHOLDER
    r.P = 0.001; // PLACEHOLDER; low, because shallow landslides are small
}
 
template <class Cfg>
inline void flood_defaults(typename Cfg::regs_t &r) {
    common_defaults<Cfg>(r);
    r.invalid_classes = INVALID_FLOOD;
    r.T = 0.2; // PLACEHOLDER
    r.P = 0.05; // PLACEHOLDER
}

template <class Cfg>
inline void burn_defaults(typename Cfg::regs_t &r) {
    common_defaults<Cfg>(r);
    r.invalid_classes = INVALID_BURN;
    r.T = 0.2; // PLACEHOLDER; tuned values in model/h3_params.json
    r.P = 0.05; // PLACEHOLDER
}

} // namespace hca
#endif

// hca_config.h: the configuration template, its inter-stage types, and the named
// configurations (spec section 4).
#ifndef HCA_CONFIG_H
#define HCA_CONFIG_H

#include "hca_types.h"

namespace hca {

template <int W_ND_, Dir DIR_, bool HARM_EN_ = true, int ND_PIPE_ = 2>
struct HcaCfg {
	static_assert(W_ND_ >= 6 && W_ND_ <= 18, "W_ND out of supported range");
	static_assert(ND_PIPE_ >= 0 && ND_PIPE_ <= 2, "ND_PIPE must be 0, 1 or 2");

	static const int W_ND = W_ND_;
	static const int F_ND = W_ND_ - 2; //for fractional bits
	static const Dir DIR = DIR_;
	static const bool HARM_EN = HARM_EN_;
	static const int ND_PIPE = ND_PIPE_;

	typedef ap_fixed<W_ND_, 2> nd_t; // C4 output, in [-1, 1]
	typedef ap_fixed<W_ND_ + 1, 3> delta_t; // C5 internal
	typedef ap_ufixed<W_ND_ -1, 1> thr_t; 

	// C1 -> C2 -> C4
	// Offset corrected bands, both dates
	struct band_px_t {
		band_t b[2][2]; // [date][slot]
		bool nodata[2]; // DN == 0 in either of that date
	};

	// C4 -> C5
	// Normalised differece per date
	struct nd_px_t {
		nd_t nd[2]; // [date]
		bool valid[2]; // den > 0 && !nodata
	};

	// C5 -> C6
	// index-only change decision, 2 bits
	struct chg_px_t {
		bool change; // threshold crossed and valid
		bool valid; // both dates' ND computable
	};

	// C3 -> C6
	// SCL valdiity, 1 bit
	struct mask_px_t {
		bool valid; // usable on both dates
	};

	// C6 output, once per tile
	struct tile_result_t {
		flag_t flag;
		cnt_t change_count;
		cnt_t valid_count;
	};

	// Host-side bundle of every runtime refister
	struct regs_t {
		l2a_off_t l2a_offset[2]; // [date]
		gain_t gain[2][2]; // [date][slot]
		boff_t offset[2][2]; // [date][slot]
		clsmask_t invalid_classes;
	        thr_t T;
		frac_t P;
		cnt_t V_min;	
	};
};

// Named configurations. Only R0, R1 and R3 exist in v3; later cases add  when they are implemented.
typedef HcaCfg<16, DIR_LOSS> CfgLandslide16; // R0 base: NDVI loss
typedef HcaCfg<16, DIR_GAIN> CfgFlood16; // R1: NDWI gain
typedef HcaCfg< 8, DIR_LOSS> CfgLandslide8; // R3: precision variant
typedef HcaCfg<16, DIR_LOSS> CfgBurn16; // R2 and H3: NBR loss

// Minimal pipeline (build phase 2): harmonisation compiled out, C3 replaced by an all-valid mask stub in the top.
typedef HcaCfg<16, DIR_LOSS, false> CfgLandslide16Min;

} // namespace hca
#endif

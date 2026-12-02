// hca_spec.h: interface specification for pipeline after tightening the scope of the project
// This header is the single source of turth for the pipeline
// The reference model implements EXACT rules bit-for-bit
// HLS components implements the signatures
//
// This header exists to make reuse per component measurable

#ifndef HCA_SPEC_H
#define HCA_SPEC_H

#include <ap_int.h>
#include <ap_fixed.h>
#include <hls_stream.h>

namespace hca {

static const int SPEC_VERSION = 3;

// 1 - TILE GEOMETRY
// 256 x 256 pixels on a 10 m grid
// 128 x 128 pixels on a 20 m grid

static const int TILE_W = 256;
static const int TILE_H = 256;
static const int TILE_PIX = TILE_W * TILE_H; //65,536
static const int LR_W = TILE_W / 2; //128 on 20 m gird
static const int LR_H = TILE_H / 2; //128
static const int LR_PIX = LR_W * LR_H; // 16,384

// Index names for [date][slot] arrays
static const int T1 = 0, // pre-event
	     	 T2 = 1; // post-event
static const int SLOT_A = 0, //ND = (A - B) / (A + B)
	     	 SLOT_B = 1,

// 2 - BASE TYPES, ordered in pipeline sequence
typedef ap_uint<16> dn_t; // Sentinel-2 L2A digital number
typedef ap_uint<16> l2a_off_t; // L2A offset register, DN units
typedef ap_uint<4> scl_t; // SCL class code, 0 to 11 defined
typedef ap_int<17> band_t; // DN offset, range [-65535 to 65535]
typedef ap_uint<17> cnt_t; // Pixel counter, max of 65535
typedef ap_ufixed<16, 2> gain_t; // C2 gain
typedef ap_int<16> boff_t; // C2 offset
typedef ap_ufixed<16, 0> frac_t; // C6 fraction
typedef ap_uint<12> clsmask_tl; // 1 bit per SCL class, 1 = invalid
typedef ap_uint<2> flag_t; // C6 tile decision

// 3 - Enumverations
enum DIR {
	DIR_LOSS = 0, // change if delta < -T
	DIR_FAIN = 1 // change if delta > t
};

enum TileFlag {
	FLAG_NO_CHANGE = 0,
	FLAG_CHANGE = 1,
	FLAG_INSUFFICIENT = 2 // valid_count < V_min
};

enum SclClass {
	SCL_NO_DATA = 0,
	SCL_SATURATED = 1,
	SCL_DARK = 2,
	SCL_CLOUD_SHADOW = 3,
	SCL_VEGETATION = 4,
	SCL_NOT_VEGETATED = 5,
	SCL_WATER = 6,
	SCL_UNCLASSIFIED = 7,
	SCL_CLOUD_MED = 8,
	SCL_CLOUD_HIGH = 9,
	SCL_CIRRUS = 10,
	SCL_SNOW = 11
};

// in invlid in every configuration - no data, saturated, cloud shadow, medium/hihg cloud, cirrus
// Bits 0, 1, 3, 8, 9, 10
static const unsigned INVALID_BASE = 0x70B;

// 4 - Configuration
template <int W_ND_, DIR DIR, bool HARM_EN_ = true, int ND_PIPE_ = 0>
struct HcaCfg {
	static_assert(W_ND_ >= 6 && W_ND_ <= 18, "W_ND out of supported range");
	static_assert(ND_PIPE_ >= 0, "ND_PIPE must be >= 0");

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
	struct title_result_t {
		flag_t flag;
		cnt_t change_count;
		cnt_t valide_count;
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

// Minimal pipeline (build phase 2): harmonisation compiled out, C3 replaced by an all-valid mask stub in the top.
typedef HcaCfg<16, DIR_LOSS, false> CfgLandslide16Min;


// 5 - Pre-hazard setting

enum S2Band { S2_B03 = 3, S2_B04 = 4, S2_B08 = 8 };   // 10 m bands used in v3
 
struct Routing { S2Band a, b; };
static const Routing ROUTE_LANDSLIDE = { S2_B08, S2_B04 }; // NDVI
static const Routing ROUTE_FLOOD     = { S2_B03, S2_B08 }; // NDWI
static const unsigned INVALID_LANDSLIDE = INVALID_BASE | (1u << SCL_WATER);
static const unsigned INVALID_FLOOD     = INVALID_BASE;
 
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
}

#endif //HCA_SPEC_H

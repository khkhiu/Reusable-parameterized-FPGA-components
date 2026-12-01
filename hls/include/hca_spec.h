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


}

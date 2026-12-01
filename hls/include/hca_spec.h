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

// 2 - BASE TYPES
}

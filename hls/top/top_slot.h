// top_slot.h: variant A with C4 and C5 replaced by a decision slot (H3). One source for every
// variant: HCA_VARIANT names it and SLOT_<name> is defined; run_hls.sh sets both.
//   r1, r3  the threshold rule, T a constant        r2  the rule, T a register
//   m1, m2  the MLP, weights constants              m3  the MLP, weights writable
//
//   bands -> C1 -> C2 -> slot -> C6 -> tile result
//   SCL   -> C3 (with U) --------^
//
// slot_sets.h is generated (model/make_slot_vectors.py) and holds the constants.
#ifndef TOP_SLOT_H
#define TOP_SLOT_H

#include "units.h"
#include "slot_sets.h"

#define JOIN2(a, b) a##b
#define JOIN(a, b) JOIN2(a, b)
#define TOP JOIN(top_, HCA_VARIANT)  // top_r1

// The slot's own register or memory, if it has one
#if defined(SLOT_r2)
#define SLOT_PORT Cfg::thr_t T,
#elif defined(SLOT_m3)
#define SLOT_PORT const ap_int<MLP_WIDTH> w[49],  // order: slot_mlp.h
#else
#define SLOT_PORT
#endif

// Streams and registers as in top_a.h, without T.
void TOP(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
         hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
         hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
         hca::l2a_off_t l2a_offset_t1, hca::l2a_off_t l2a_offset_t2,
         hca::gain_t gain_t1_a, hca::gain_t gain_t1_b, hca::gain_t gain_t2_a, hca::gain_t gain_t2_b,
         hca::boff_t offset_t1_a, hca::boff_t offset_t1_b,
         hca::boff_t offset_t2_a, hca::boff_t offset_t2_b,
         hca::clsmask_t invalid_classes, SLOT_PORT hca::frac_t P, hca::cnt_t V_min,
         hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count);

#endif

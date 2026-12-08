#include "units.h"
#include "c1_band_sync.h"

void c1_top(
		hls::stream<hca::dn_t> &a_t1, 
		hls::stream<hca::dn_t> &b_t1,
            	hls::stream<hca::dn_t> &a_t2, 
		hls::stream<hca::dn_t> &b_t2,
            	hca::l2a_off_t off_t1, 
		hca::l2a_off_t off_t2,
            	hls::stream<Cfg::band_px_t> &out) {
    hca::c1_band_sync<Cfg>(a_t1, b_t1, a_t2, b_t2, off_t1, off_t2, out);
}

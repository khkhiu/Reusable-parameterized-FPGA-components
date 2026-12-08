//  Only builds for configurations with HARM_EN.
#include "units.h"
#include "c2_harmonise.h"

void c2_top(hls::stream<Cfg::band_px_t> &in,
            const hca::gain_t gain[2][2],
	    const hca::boff_t offset[2][2],
            hls::stream<Cfg::band_px_t> &out) {
    hca::c2_harmonise<Cfg>(in, gain, offset, out);
}

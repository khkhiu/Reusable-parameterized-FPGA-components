# Predictions, written before each variant is built

All at `CfgLandslide16`, `ND_PIPE=2` where there is a divider, 6.67 ns, default implementation strategy.

## C
No prediction was recorded before C was built.

## D1 and D2

Starting point: C uses 1,591 LUT, 842 FF, 4 DSP, 0 BRAM.

| | D1 (division-free) | D2 (trimmed widths) |
|---|---|---|
| LUT | 600 to 700 | 480 to 600 |
| FF | 500 to 700 | 450 to 650 |
| DSP | 8 | 7 |
| BRAM | 0 | 0 |

Why:
- C4 takes 1,093 LUT and 447 FF in B (hierarchical report after routing). Most of the LUTs are the two dividers.
- D1 replaces them with two limits, a few adders and a comparison, about 200 LUT.
- D1 adds three multiplications in 4 DSP. D2's narrower operand saves one of them.
- D cannot save many more FF than C4 has, and the multiplications need some for their own pipeline.

Expected for H1, from A to D2, with A as built:
- LUT: the modular interface is the largest source, about two thirds. Registers are 300 and boundaries 258.
- FF: the modular interface is the smallest source. Registers are 571 and boundaries 630.
- DSP: the modular interface saves DSP, so removing it makes the design use more.

## A2

A2 is A with its registers marked stable, so that HLS does not need to copy them. Starting point: A uses 2,149 LUT, 2,043 FF, 5 DSP.

| | A2 |
|---|---|
| LUT | 2,120 to 2,180 |
| FF | 1,700 to 1,850 |
| DSP | 5 |
| BRAM | 0 |

Why: registers cost 571 FF in A (A minus B), but only 222 of them are in the AXI4-Lite adapter. The
second copy at the top level is 211 FF and should go. About 138 more are inside the components, and
some of those may stay. LUT should hardly change.

## Tolerance for D

No tile's flag differs from the spec on any `CfgLandslide16` vector, and at most 1 in 10,000 valid
pixels differs over all of them together. Checked by `model/variant_d.py`. To be confirmed by the supervisors.

## Registers

T = 0.2 and P = 0.001 stay fixed for all of H1. They are representative, not tuned.

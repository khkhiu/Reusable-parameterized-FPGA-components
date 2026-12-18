# Predictions, written before each variant is built

All at `CfgLandslide16`, `ND_PIPE=2` where there is a divider, 6.67 ns, default implementation strategy,
unless a section says otherwise.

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

## 2.5 ns sweep

A, B, C, D1 and D2 at a 2.5 ns target (400 MHz), default strategy. Written with the 6.67, 5, 4 and
3.33 ns results (release `v0.2.1`) known. Starting point at 3.33 ns: critical paths A 3.19, B 2.96,
C 3.12, D1 3.05, D2 2.48 ns; FF A 2,819, B 2,210, C 1,446, D1 686, D2 560.

- Every loop still has II = 1, and every build passes co-simulation.
- Timing: D2 meets 2.5 ns. A, B, C and D1 achieve a critical path between 2.5 and 3.0 ns, and at most
  one of them meets 2.5 ns.
- FF rises from 3.33 ns in every variant, and by more in each of A, B and C (which have the divider)
  than in D2.
- The modular interface stays the largest LUT source, at 55 to 65% of A minus D2.
- FF: the modular interface is the largest FF source (more than the boundaries).
- DSP: the same as at the other clocks (A 5, B 4, C 4, D1 8, D2 7).

Why: tighter targets have so far added pipeline registers mostly where there is a divider (C's FF rose
72% from 6.67 to 3.33 ns, D2's 5%), and at 3.33 ns the interface and the boundaries were already tied
on FF (760 and 764). D2 had 0.85 ns of slack at 3.33 ns.

## Second implementation strategy

A, B, C, D1 and D2 at all five clocks (6.67, 5, 4, 3.33 and 2.5 ns), rebuilt with
`vivado.impl_strategy=Performance_Explore`. A2 is not rebuilt. Same written-before condition as above.

- HLS output is unchanged: the C-synthesis estimates match the default-strategy build at the same clock.
- For each build, against the default strategy at the same clock: LUT within ±60, FF within ±50,
  critical path within ±0.4 ns.
- A meets 4 ns with this strategy (it missed by 0.02 ns with the default).
- Under both strategies, at every clock:
  - the modular interface is the largest LUT source, at 55 to 65% of A minus D2;
  - the boundaries cost more FF than the registers;
  - registers and boundaries differ by less than 70 LUT, so their LUT order is not a finding.
- Speed, estimated as 1 / critical path at the 2.5 ns target: D2 is faster than every other variant
  under both strategies, and A to D1 lie within 0.4 ns of each other, so they cannot be ranked.

Why: A and A2, nearly the same design, differed by up to 22 LUT, 6 FF and 0.4 ns. A strategy change
can move LUT and timing more than that, but FF counts are mostly fixed by HLS before implementation.

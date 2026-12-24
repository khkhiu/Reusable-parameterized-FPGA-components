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

# H3 predictions

Written after the MLP was frozen (`model/h3_params.json`, commit `5ef75cd`) and before any HLS code for the
slot exists. `CfgBurn16`, 6.67 ns, default strategy. Every variant is A with C4 and C5 replaced by the decider.
C2, P, V_min and the other registers stay writable.

| Variant | Decider | Constants |
|---|---|---|
| `r1` | Rule, T fixed | fold 0, T = 5120 (exactly 5/16) |
| `r3` | Rule, T fixed | fold 1, T = 11136 |
| `r2` | Rule, T writable (15 bits) | |
| `m1` | 4-bit MLP, weights fixed | fold 0 |
| `m2` | 4-bit MLP, weights fixed | fold 1 |
| `m3` | 4-bit MLP, 49 weights writable (196 bits) | |

`r3` is new. T = 5/16 needs only a shift and an add, so `r1` alone would overstate what a writable T costs.

## Rule

| | r1 | r3 | r2 |
|---|---|---|---|
| LUT | 1,050 to 1,200 | 1,050 to 1,200 | 1,080 to 1,230 |
| FF | 1,530 to 1,720 | 1,530 to 1,720 | 1,570 to 1,760 |
| DSP | 7 | 9 | 9 |
| BRAM | 0 | 0 | 0 |

`r2 - r3`: 10 to 50 LUT, 30 to 50 FF, 0 DSP.

Why:
- A without C4, C5 and the FIFO between them is about 1,000 LUT, 1,465 FF and 5 DSP.
- The rule adds 110 to 160 LUT and 4 DSP (D1 against C, and a Yosys estimate).
- With T = 5/16, T x s2 needs no DSP, and the next product is narrow enough for one DSP instead of two.
- T costs the same per bit as H1's registers did: 1.3 LUT and 2.6 FF.

## MLP, multipliers forced into LUTs

| | m1 | m2 | m3 |
|---|---|---|---|
| LUT | 1,500 to 1,850 | within 100 of m1 | 2,550 to 3,300 |
| FF | 1,580 to 1,900 | within 100 of m1 | 1,900 to 2,600 |
| DSP | 5 | 5 | 5 |
| BRAM (18 Kb) | 0 | 0 | 2 |

`m3 - m1`: 900 to 1,600 LUT and 300 to 800 FF.

Why:
- `m1` needs about 780 bits of adders and `m2` about 800. Vivado can add three numbers in one LUT row, so
  the slot is 500 to 850 LUT.
- `m3` needs 40 real 4 x 10 multipliers, 25 to 40 LUT each, and the same adders.
- `m3` holds its weights twice, in a memory on AXI4-Lite and in 196 registers.

## MLP, multipliers left to the tool

- DSP: 5 for all three, because 4-bit multipliers are small. Low confidence: if the tool does use DSPs,
  `m3` will be near 45 and the LUT figures above do not apply.
- If DSP is 5, LUT and FF are within 5% of the LUT-only builds.

## Expected for H3

- Writable costs more per bit for the MLP than for the rule: at least 4 LUT per writable bit (`m3 - m1`),
  against 1.3 in H1 (A minus B). Fixing a weight removes a multiplier; fixing T removes little.
- The fixed MLP costs 300 to 750 more LUT than `r2` and 4 fewer DSP.
- Every build has II = 1, meets 6.67 ns and matches the integer models bit for bit.

Yosys gives only rough numbers: the rule estimate was checked against D1, but nothing built in Vivado
checks the MLP one.

# H3 predictions at 3.33 ns

Written after the 6.67 ns builds (commit `c445fe6`) and before any H3 build at 3.33 ns, but committed only
after those builds (`60be176`), so git does not show the order. Same variants and settings.

| | LUT | FF | DSP | BRAM |
|---|---|---|---|---|
| `r1` | 950 to 1,100 | 1,770 to 1,980 | 8 | 0 |
| `r3` | 950 to 1,080 | 1,840 to 2,050 | 9 | 0 |
| `r2` | 950 to 1,080 | 1,870 to 2,080 | 9 | 0 |
| `m1` | 1,380 to 1,650 | 1,970 to 2,280 | 5 | 0 |
| `m2` | within 120 of m1 | within 120 of m1 | 5 | 0 |
| `m3` | 2,900 to 3,200 | 3,350 to 3,850 | 5 | 2 |
| `m1` `_lut` | 1,400 to 1,750 | 1,970 to 2,350 | 6 | 0 |
| `m2` `_lut` | within 120 of m1 | within 120 of m1 | 5 | 0 |
| `m3` `_lut` | 3,250 to 3,650 | 2,900 to 3,500 | 5 | 2 |

- `r2 - r3`: at most 10 LUT either way, exactly 30 FF, 0 DSP. T costs its storage at any clock.
- `m3 - m1`: at least 6 LUT per writable bit in both settings. The faster clock adds registers, not
  arithmetic.
- Every build has II = 1 and meets 3.33 ns.

Why:
- In A, going from 6.67 to 3.33 ns added about 140 FF outside C4 and C5 (C1, C2 and C6), and took about
  90 to 150 LUT out of C2 and the FIFO after it. The same blocks surround the slot here.
- D1, which holds the rule, gained 95 FF and lost 5 LUT, with the same DSPs.
- The MLP needs more stages. `m3` `_lut` gains the most, because its products (40 of 14 bits) are likely
  to be registered; the tool's choice already has registers there.
- Least certain: the FF of the MLP builds.

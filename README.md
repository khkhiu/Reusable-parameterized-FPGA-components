# Reusable parameterized FPGA components for onboard vegetation loss alerting on satellites

This project was undertaken as part of CDE2605R Undergraduate Research Experience (UREx), offered by the College of Design and Engineering (CDE) at the National University of Singapore (NUS).

## Abstract

Onboard FPGA accelerators let satellites process imagery before downlink, but they are usually built for one task, and changing them is costly. This matters for hazard response, where a small satellite may need to switch between floods, landslides and wildfires. This project tests whether designing onboard accelerators as parameterized, well-specified components reduces the cost of change. The test case is change alerting on Sentinel-2 tiles, flagging tiles where a spectral index shifts sharply between pre- and post-event images, so they are downlinked first. Reuse is measured against a hand-optimized baseline, first across hazards and precisions in a deterministic pipeline, then across two learned tile classifiers of a random forest and a lightweight CNN.

## Research hypotheses

**Overall claim:** designing onboard accelerators as well-specified, parameterized components reduces the engineering effort needed to produce a new configuration.

**H1a.** Pipelined hazard change-alerting components (input conditioning, including radiometric harmonisation and cloud masking, normalized-difference computation, and temporal change decision) will be designed as parameterized, well-specified, reusable modules. This approach is expected to substantially reduce the development and verification effort required for new, same-class configurations. A different hazard at the same band resolution (flood, NDWI gain), a different precision, and, after one component modification, hazards that use 20 m bands (burn scar, NBR loss; flood, MNDWI gain). It should do so without a significant penalty in resource utilization or throughput compared with a hand-optimized, single-purpose design.

**H1b.** The H1a methodology will be applied to two learned tile classifiers for burn-scar alerting, a random forest operating on tile statistics, and a lightweight CNN operating on the tile pair directly. The random forest is expected to reuse H1a components directly (feature extraction and threshold comparison). The CNN is expected to reuse only the input stage and the methodology (interface specifications, template conventions, verification structure). Both are expected to require less development and verification effort than from-scratch designs, with the reduction greater for the random forest.

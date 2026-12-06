// hca_spec.h: interface specification of the HCA pipeline, the single source of truth.
// The reference model (model/reference_model.py) implements its rules bit for bit.
// hca_types.h -> tile geometry, base types, enumerations
// hca_config.h -> configuration template, inter-stage types, named configs
// hca_hazards.h -> per-hazard routing and default registers
// hca_components.h -> component signatures
// Exact rules and rationale: hca_spec.md.
#ifndef HCA_SPEC_H
#define HCA_SPEC_H

#include "hca_types.h"
#include "hca_config.h"
#include "hca_hazards.h"
#include "hca_components.h"

#endif
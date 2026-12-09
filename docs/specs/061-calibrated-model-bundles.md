# Spec 061: versioned calibration in shared model inference

Status: prospective implementation contract; not a quality or capacity result.

Preserve all valid version-one bundles and their numerical prediction paths.
Add version-two bundles with the same checksum-verified native tree, numeric LR
and encoder files, but Spec 059's numeric-only calibration-map schema. There is
no pickle, feature refitting, native model retraining or chained probability map.

The default XGBoost path applies the selected map to the original booster margins.
Version-two raw and calibrated probabilities use float64 margins/probabilities;
the old version-one raw float32-then-float64 convention remains unchanged. Numeric
LR inference is unchanged. All row/encoded/API/worker paths must share the one
native margin and calibration implementation, including existing timing callbacks.

Expose validated `predict_margins_encoded` for offline fitting/evaluation so one
native scoring pass can feed all candidate maps. It is not a public encoded-data
network endpoint; the caller owns feature-encoder identity, as with the existing
encoded probability API. Reject invalid/nonfinite/empty/dimension-mismatched CSR.

Export a calibrated derivative atomically to a new exclusive directory. Copy
encoder/tree/LR bytes exactly, verify them against the original manifest, replace
only calibration/report metadata, checksum every artifact and publish a version-two
manifest last. Retain parent bundle/manifest identity. Invalid input, failed copy
or source-manifest mutation must not publish a partial output or overwrite a run.

Acceptance uses tiny genuinely trained fixtures: all map types agree with direct
margin mapping after reload; singleton/batch/encoded probabilities agree; native
scoring occurs once; immutable base bytes and version-one predictions remain
unchanged; numeric LR is unaffected; invalid/checksum-consistent calibration or
manifest versions fail closed; existing output cannot be replaced. Serving tests
must exercise the same shared bundle path without acquiring any real test data.

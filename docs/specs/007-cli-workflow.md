# Spec 007: reproducible local workflow

Status: implemented and tested; evidence in [development progress](../DEVELOPMENT.md).

The package CLI exposes acquire/audit/train/predict/serve commands. Audit and train consume an explicit split configuration. When source provenance is present, its canonical checksum must match the audited original bytes before any model training. Audit outputs and model experiments must not silently overwrite previous results. Prediction accepts label-free feature dictionaries and uses the same bundle implementation as HTTP. Failures return a nonzero exit code and a concise stderr message.

Acceptance tests invoke the actual CLI with a small synthetic software fixture, then compare saved/loaded and CLI predictions. Also test source hash mismatch, bad split configuration, missing files and output reuse. The real Criteo pilot is documented separately; synthetic test data never supplies research results.

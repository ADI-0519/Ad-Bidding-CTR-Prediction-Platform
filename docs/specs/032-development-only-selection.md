# Spec 032: development-only fitting and shared native export

This phase implements reusable selection code. Real-data acquisition, trial
orchestration and the one-time final-test evaluation are separately owned work.

- DEV-1: `fit_development(fit_records,tune_records,calibration_records,config,
  lr_cs=(0.1,1,10),xgboost_grid=None,cpu_budget_seconds=7200,
  progress_callback=None) -> FittedModels` has no test-data argument. The shared
  three-role validator enforces chronological periods and globally disjoint IDs.
  Every fitting role requires both classes. Encoder fitting sees fit features
  only; future categories are hashed without fitting a new schema.
- DEV-2: LR fits fit labels and selects C by tune log loss. XGBoost fits fit labels,
  uses tune-only early stopping, slices to its best iteration, and selects the
  supplied grid by tune log loss. Ties retain supplied order. `None` preserves the
  existing single-configuration legacy experiment; the expanded protocol supplies
  its declared 12 depth/child-weight/eta combinations explicitly, with max rounds
  400, early stopping 20, one thread and seed 20261206 in `TrainingConfig`.
- DEV-3: Fit the fixed sigmoid calibrator only after LR/XGBoost selections finish,
  using calibration margins/labels only. Changing calibration labels must not
  change the selected grid candidate, LR C or raw booster. There is no final-test
  transform, class count, label or metric in the development report.
- DEV-4: Process-CPU time covers preprocessing, candidate fits/selection and
  calibration. Check before/after trials and cooperatively at each XGBoost
  iteration. LR cannot be preempted internally; check its elapsed CPU immediately
  after return. Exhaustion raises `TimeoutError` and aborts the entire development
  job rather than silently publishing a partial grid winner. Convergence warnings
  are fatal. Candidate failure events are recorded before propagation.
- DEV-5: After each candidate, call the optional callback with a fresh JSON-safe
  dict containing trial ID/family/status/parameters/tune loss and elapsed plus
  cumulative CPU time. Callback failures propagate; do not suppress evidence I/O
  failures. The caller exclusively writes progress artifacts. Calibration is a
  separate report stage, not an additional hyperparameter-selection trial.
- DEV-6: `FittedModels` retains encoder, native booster, fitted linear estimator,
  sigmoid slope/intercept, fit prevalence and development report. `.to_bundle()`
  uses the existing `ModelBundle.predict` implementation with a transient
  `development` identity, never a separate inference formula. `export_bundle`
  writes the existing native/numeric artifact format atomically to a new
  directory and never evaluates or receives test records.
- DEV-7: Legacy `train` delegates development fitting, predicts its test partition
  through the shared bundle, evaluates with shared metrics, and calls shared
  export. Preserve existing report keys and artifact load/parity behaviour.
- METRIC-1: `validate_predictions` requires nonempty equal-length 1D binary integer
  labels and finite numeric probabilities in [0,1], excluding booleans.
  `binary_log_losses` uses explicit float64 epsilon clipping and returns per-row
  losses; `evaluate` uses their exact mean. One-class evaluation slices report null
  ROC-AUC, and null average precision when no positives exist, with sample/class
  counts and calibration-bin support. This permits descriptive day/shard slices,
  not training on unsupported one-class roles.

Tests use tiny synthetic development records, actual fitted models and controlled
budget/warning injections. They verify selection/calibration isolation, callback
ordering, chronological guards, budget aborts, native export/load parity and
shared metric arithmetic. They are not real-data quality or performance evidence.

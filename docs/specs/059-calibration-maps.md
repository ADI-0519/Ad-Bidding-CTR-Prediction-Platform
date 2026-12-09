# Spec 059: numeric monotone calibration maps

Status: implemented after spec-first RED/GREEN synthetic validation. No real-data
fit or confirmation evaluation belongs to this increment.

## Shared prediction boundary

`CalibrationMap(method, parameters=(), x_thresholds=(), y_thresholds=())` is an
immutable numeric object. It accepts nonempty one-dimensional margins representable
as finite float64 values,
rejecting booleans, strings, complex/object arrays and nonfinite values. Predictions
are ordered finite float64 probabilities in `[0,1]`; singleton and batch paths
must agree. Nonrepresentable parametric intermediate arithmetic fails visibly,
not silently saturated: overflow can hide cancellation even with finite inputs
and parameters. Constructor sequences are copied into immutable tuples.

- Raw: `expit(m)` with no fitted parameters.
- Sigmoid: `expit(s*m+t)`, `s >= 1e-8`; identity is `(1,0)`.
- Beta: `expit(a*log(p)-b*log(1-p)+c)`, `a,b >= 0`; identity is `(1,1,0)`.
  Obtain log probabilities stably as `-logaddexp(0,-m)` and
  `-logaddexp(0,m)`, without clipping a rounded probability.
- Isotonic: linear interpolation of exported probability-domain thresholds with
  endpoint clipping, matching scikit-learn. One knot represents a constant map;
  otherwise x must increase strictly and y must not decrease, all within `[0,1]`.
  At most 200,000 knots are accepted. Ties/constant maps and finite-precision
  saturation can change ranking; monotonicity is not an AUC-improvement claim.

Unused method fields must be empty. Serialize only the exact JSON keys
`format_version`, `method`, `parameters`, `x_thresholds`, `y_thresholds`, with
version integer one and fresh numeric lists. No pickle, executable state, unknown
fields or silently ignored parameters. Loading repeats constructor validation.

## Fixed fitting contract

`fit_calibrator(method, margins, labels)` fits sigmoid, beta or isotonic; raw is
a reference constructed without a fitting attempt. Labels must be matching binary
integers, include both classes, and contain no booleans. Invalid inputs fail before
any optimizer call. There is no implicit class balancing, sample weighting,
method selection, retry or fallback.

Sigmoid and beta share one unpenalized mean Bernoulli negative-log-likelihood
objective, evaluated with `logaddexp`, and its analytic gradient. Use SciPy
L-BFGS-B with `maxiter=1000`, `maxfun=15000`, `maxcor=10`, `maxls=50`,
`ftol=1e-12`, `gtol=1e-8`. Initial values are sigmoid `(1,0)` and beta `(1,1,0)`;
only the declared monotonic coefficient bounds apply. Reject nonconvergence or
invalid/nonfinite optimizer results rather than returning a partial fit.
These settings are exposed as a flat immutable `FIT_SETTINGS` mapping for receipts.

Isotonic uses `IsotonicRegression(y_min=0,y_max=1,increasing=True,
out_of_bounds="clip")` on raw float64 probabilities, exporting only its numeric
threshold arrays. Fits and exported interpolation must agree at knots, ties,
between knots and outside observed support.

## Acceptance

Synthetic tests cover identity/extreme margins; monotonicity and constant support;
single/batch and JSON round trips; immutable defensive copies; exact schema and
invalid inputs; reference isotonic parity; analytic-gradient finite differences;
nonconvergence/invalid-result rejection; and fixed bounded optimizer invocation.
Fitted maps must improve training NLL on a deliberately distorted synthetic
sample, but no held-out improvement is inferred from those fixtures.

Primary references: [beta calibration](https://proceedings.mlr.press/v54/kull17a.html),
[SciPy L-BFGS-B](https://docs.scipy.org/doc/scipy/reference/optimize.minimize-lbfgsb.html),
[scikit-learn isotonic](https://scikit-learn.org/stable/modules/generated/sklearn.isotonic.IsotonicRegression.html).
The existing margin-based sigmoid already contains identity; beta is a richer
asymmetric map, not a repair of an identity omission in this project.

## Local checks

The initial acceptance command failed before implementation with the calibration
module missing. The synthetic suite then passed. Root's independent review found
an overflow/cancellation counterexample: finite beta coefficients could produce
an overflowing intermediate and silently return one instead of the exact value
one half. Its regression failed before the fail-closed arithmetic repair.

The final focused suite passed **46 tests**, including reference isotonic parity,
analytic-gradient finite differences and immutable/exact artifact validation.
Ruff check/format passed. Real calibration data and all selection/confirmation
labels remained unopened by this implementation task; synthetic training-loss
improvement is not a research result.

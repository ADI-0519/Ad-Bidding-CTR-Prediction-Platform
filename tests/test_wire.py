"""Transport-boundary acceptance tests for spec 008; no Kafka process needed."""

import base64
import hashlib
import json
import unittest
from unittest.mock import patch

from ctr_platform.accounting import Deadline, ScoreIdentity, reconcile
from ctr_platform.artifacts import canonical_json
from ctr_platform.data import validate_features
from ctr_platform.wire import (
    MAX_WIRE_BYTES,
    PreparedJobFeatures,
    ScoreJob,
    ScoreResult,
    SourcePosition,
    decode_job,
    decode_result,
    encode_job,
    encode_result,
    make_dlq,
)


class WireTests(unittest.TestCase):
    def setUp(self):
        self.identity = ScoreIdentity("run", "event", "bundle")
        self.deadline = Deadline(1_000, 100)
        self.source = SourcePosition("requests", 2, 42)
        self.job = ScoreJob(self.identity, self.deadline, {"I1": 2, "C1": "news", "I2": None})

    def test_job_roundtrip_retains_original_deadline_and_copies_features(self):
        decoded = decode_job(self.job.to_bytes(), expected_bundle_id="bundle")
        self.assertEqual(self.identity, decoded.identity)
        self.assertEqual(self.deadline, decoded.deadline)
        self.assertEqual(dict(self.job.features), dict(decoded.features))
        self.assertEqual(self.job.to_bytes(), encode_job(decoded))
        features = {"site": "before"}
        job = ScoreJob(self.identity, self.deadline, features)
        features["site"] = "after"
        self.assertEqual("before", job.features["site"])
        with self.assertRaises(TypeError):
            job.features["site"] = "bad"

    def test_wrong_bundle_and_strict_job_envelope(self):
        with self.assertRaisesRegex(ValueError, "bundle"):
            decode_job(self.job.to_bytes(), expected_bundle_id="other")
        payload = json.loads(self.job.to_bytes())
        for field, invalid in (
            ("schema_version", True),
            ("schema_version", 2),
            ("emitted_at_ns", True),
            ("emitted_at_ns", -1),
            ("ttl_ns", 0),
            ("ttl_ns", 1.5),
            ("run_id", " "),
            ("features", {"label": 1}),
            ("features", {"x": True}),
            ("features", {"x": float("inf")}),
        ):
            changed = dict(payload, **{field: invalid})
            with (
                self.subTest(field=field, invalid=invalid),
                self.assertRaises((TypeError, ValueError)),
            ):
                decode_job(json.dumps(changed).encode(), expected_bundle_id="bundle")
        for changed in (
            dict(payload, extra=1),
            {key: value for key, value in payload.items() if key != "features"},
        ):
            with self.assertRaises(ValueError):
                decode_job(canonical_json(changed), expected_bundle_id="bundle")

    def test_duplicate_keys_utf8_nonfinite_and_size_rejected(self):
        original = self.job.to_bytes()
        invalid = [
            b"[]",
            b"null",
            b"\xff",
            b'{"schema_version":1,"schema_version":1}',
            original.replace(b'"features":{', b'"features":{"I1":5,'),
            original.replace(b'"I1":2.0', b'"I1":NaN'),
            b" " * (1_048_576 + 1),
        ]
        for payload in invalid:
            with self.subTest(length=len(payload)), self.assertRaises((TypeError, ValueError)):
                decode_job(payload, expected_bundle_id="bundle")

    def result(self, **changes):
        fields = dict(
            identity=self.identity,
            deadline=self.deadline,
            status="scored",
            source=self.source,
            received_at_ns=1_010,
            completed_at_ns=1_050,
            probability=0.25,
            scoring_ns=35,
            batch_size=16,
        )
        fields.update(changes)
        return ScoreResult(**fields)

    def test_result_roundtrip_and_collector_time_is_deadline_evidence(self):
        original = self.result()
        decoded = decode_result(encode_result(original))
        self.assertEqual(original, decoded)
        timely = decoded.to_observation(1_100)
        late = decoded.to_observation(1_101)
        self.assertTrue(reconcile(self.identity, self.deadline, [timely]).on_time)
        self.assertFalse(reconcile(self.identity, self.deadline, [late]).on_time)
        self.assertEqual(1_101, late.observed_at_ns)
        with self.assertRaises(ValueError):
            decoded.to_observation(1_049)

    def test_expired_and_invalid_are_distinct_terminal_statuses(self):
        expired = self.result(
            status="expired", completed_at_ns=1_100, probability=None, reason="deadline"
        )
        self.assertEqual(
            "expired", decode_result(encode_result(expired)).to_observation(1_101).outcome
        )
        invalid = self.result(status="invalid", probability=None, reason="invalid_features")
        self.assertEqual(invalid, decode_result(encode_result(invalid)))
        with self.assertRaises(ValueError):
            invalid.to_observation(1_100)

    def test_result_probability_time_and_source_guards(self):
        invalid_changes = [
            {"probability": True},
            {"probability": float("nan")},
            {"probability": -0.1},
            {"probability": 1.1},
            {"received_at_ns": 999},
            {"completed_at_ns": 1_009},
            {"scoring_ns": -1},
            {"scoring_ns": True},
            {"batch_size": 0},
            {"status": "expired", "probability": None, "reason": "deadline"},
            {"status": "invalid", "probability": None},
            {"reason": "not_for_score"},
        ]
        for changes in invalid_changes:
            with self.subTest(changes=changes), self.assertRaises((TypeError, ValueError)):
                self.result(**changes)
        for values in (("", 0, 0), ("t", True, 0), ("t", -1, 0), ("t", 0, -1), ("t", 0, 2**63)):
            with self.subTest(values=values), self.assertRaises((TypeError, ValueError)):
                SourcePosition(*values)

    def test_result_decoder_rejects_extra_nested_or_boolean_fields(self):
        payload = json.loads(encode_result(self.result()))
        for parent, key, invalid in (
            ("timings", "batch_size", True),
            ("timings", "extra", 1),
            ("source", "offset", True),
            ("source", "extra", 1),
        ):
            changed = json.loads(json.dumps(payload))
            changed[parent][key] = invalid
            with self.subTest(parent=parent, key=key), self.assertRaises((TypeError, ValueError)):
                decode_result(canonical_json(changed))

    def test_dlq_payload_is_bounded_hashed_and_source_routable(self):
        raw = b"poison" * 100_000
        dlq = json.loads(make_dlq(raw, self.source, "invalid_message"))
        self.assertEqual({"topic": "requests", "partition": 2, "offset": 42}, dlq["source"])
        self.assertEqual(len(raw), dlq["payload_bytes"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), dlq["payload_sha256"])
        self.assertEqual(raw[:4096], base64.b64decode(dlq["payload_prefix_b64"]))
        self.assertTrue(dlq["truncated"])
        self.assertLess(len(make_dlq(raw, self.source, "invalid_message")), 6500)
        self.assertNotIn("event_id", dlq)
        tombstone = json.loads(make_dlq(None, self.source, "tombstone"))
        empty = json.loads(make_dlq(b"", self.source, "invalid_message"))
        self.assertIsNone(tombstone["payload_bytes"])
        self.assertEqual(0, empty["payload_bytes"])


class PreparedJobFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.identity = ScoreIdentity("run", "event", "bundle")
        self.deadline = Deadline(1_000, 100)

    def test_exact_canonical_parity_for_normalization_escaping_and_dynamic_context(self):
        feature_rows = (
            {"I1": 2, "I2": None, "C1": "news"},
            {"negative_zero": -0.0, "integer_zero": 0, "small": 1e-300, "large": 1e300},
            {"雪☃": "東京é🏆", "escape": 'quote" slash\\ newline\n nul\x00'},
            {"features": None, "text": 'literal "features":null and {"features":null}'},
        )
        identities = (
            self.identity,
            ScoreIdentity('run "features":null', 'event\\"features":null☃', 'bundle"雪'),
        )
        deadlines = (self.deadline, Deadline(9_007_199_254_740_993, 250_000_000))
        for features in feature_rows:
            prepared = PreparedJobFeatures(features)
            self.assertEqual(prepared.size_bytes, len(canonical_json(validate_features(features))))
            for identity in identities:
                for deadline in deadlines:
                    with self.subTest(features=features, identity=identity, deadline=deadline):
                        expected = encode_job(ScoreJob(identity, deadline, features))
                        encoded = prepared.encode(identity, deadline)
                        self.assertEqual(encoded, expected)
                        decoded = decode_job(encoded, expected_bundle_id=identity.bundle_version)
                        self.assertEqual(decoded.identity, identity)
                        self.assertEqual(decoded.deadline, deadline)

    def test_preparation_owns_immutable_bytes_not_the_original_mapping(self):
        features = {"I1": 2, "C1": "before", "I2": None}
        expected = encode_job(ScoreJob(self.identity, self.deadline, features))
        prepared = PreparedJobFeatures(features)
        original_size = prepared.size_bytes
        features["C1"] = "after"
        features["label"] = 1
        features["I1"] = float("inf")
        self.assertEqual(prepared.encode(self.identity, self.deadline), expected)
        self.assertEqual(prepared.size_bytes, original_size)
        with self.assertRaises((AttributeError, TypeError)):
            prepared.size_bytes = 0

    def test_repeated_encoding_does_not_repeat_feature_validation(self):
        features = {"I1": 2, "C1": "news"}
        identities = [ScoreIdentity("run", f"event-{index}", "bundle") for index in range(3)]
        expected = [
            encode_job(ScoreJob(identity, self.deadline, features)) for identity in identities
        ]
        with patch("ctr_platform.wire.validate_features", wraps=validate_features) as validator:
            prepared = PreparedJobFeatures(features)
            self.assertEqual(validator.call_count, 1)
            for identity, payload in zip(identities, expected, strict=True):
                self.assertEqual(prepared.encode(identity, self.deadline), payload)
            self.assertEqual(validator.call_count, 1)

    def test_bad_features_and_arbitrary_raw_bytes_cannot_enter_preparation(self):
        for features in (
            {},
            {"label": 1},
            {" PayPrice ": 2},
            {"x": True},
            {"x": float("nan")},
            {"x": float("inf")},
            {"x": []},
            b'{"x":1}',
            None,
        ):
            with self.subTest(features=features), self.assertRaises((TypeError, ValueError)):
                PreparedJobFeatures(features)

    def test_dynamic_context_is_checked_on_every_encode(self):
        prepared = PreparedJobFeatures({"x": 1})
        for identity, deadline in (
            (ScoreIdentity("x" * 4097, "event", "bundle"), self.deadline),
            (ScoreIdentity("run", "x" * 4097, "bundle"), self.deadline),
            (ScoreIdentity("run", "event", "x" * 4097), self.deadline),
            (self.identity, Deadline(2**63 - 1, 1)),
            (self.identity, Deadline(0, 2**63)),
            ({"run_id": "run"}, self.deadline),
            (self.identity, {"emitted_at_ns": 1_000, "ttl_ns": 100}),
        ):
            with (
                self.subTest(identity=identity, deadline=deadline),
                self.assertRaises((TypeError, ValueError)),
            ):
                prepared.encode(identity, deadline)
        with self.assertRaises(TypeError):
            PreparedJobFeatures.encode(object(), self.identity, self.deadline)
        largest = Deadline(2**63 - 2, 1)
        self.assertEqual(
            prepared.encode(self.identity, largest),
            encode_job(ScoreJob(self.identity, largest, {"x": 1})),
        )

    def test_full_envelope_limit_includes_changing_identity_not_just_cached_features(self):
        empty = encode_job(ScoreJob(self.identity, self.deadline, {"payload": ""}))
        features = {"payload": "x" * (MAX_WIRE_BYTES - len(empty))}
        prepared = PreparedJobFeatures(features)
        encoded = prepared.encode(self.identity, self.deadline)
        self.assertEqual(len(encoded), MAX_WIRE_BYTES)
        self.assertEqual(encoded, encode_job(ScoreJob(self.identity, self.deadline, features)))
        longer_identity = ScoreIdentity("run-more", "event", "bundle")
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            prepared.encode(longer_identity, self.deadline)
        features["payload"] += "x"
        oversized = PreparedJobFeatures(features)
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            oversized.encode(self.identity, self.deadline)
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            encode_job(ScoreJob(self.identity, self.deadline, features))


if __name__ == "__main__":
    unittest.main()

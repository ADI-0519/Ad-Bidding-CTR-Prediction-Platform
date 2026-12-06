"""Transport-boundary acceptance tests for spec 008; no Kafka process needed."""

import base64
import hashlib
import json
import unittest

from ctr_platform.accounting import Deadline, ScoreIdentity, reconcile
from ctr_platform.artifacts import canonical_json
from ctr_platform.wire import (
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


if __name__ == "__main__":
    unittest.main()

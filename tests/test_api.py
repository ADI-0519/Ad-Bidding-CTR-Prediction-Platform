"""API acceptance tests; controlled scoring proves concurrency, not throughput."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from threading import Event
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from ctr_platform.api import create_app
from ctr_platform.model import load_bundle
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits


class ControlledBundle:
    bundle_id = "bundle-test"
    feature_schema = {"category": "categorical", "numeric": "numeric"}

    def __init__(self) -> None:
        self.calls = 0
        self.block = False
        self.started = Event()
        self.release = Event()
        self.failure: Exception | None = None
        self.invalid_output = False

    def predict(self, rows):
        self.calls += 1
        if self.block:
            self.started.set()
            if not self.release.wait(timeout=5):
                raise RuntimeError("test watchdog: worker was never released")
        if self.failure is not None:
            raise self.failure
        if self.invalid_output:
            return np.asarray([np.nan])
        if any(set(row) != set(self.feature_schema) for row in rows):
            raise ValueError("private model schema details")
        return np.asarray([0.1 if row["category"] != "second" else 0.8 for row in rows])


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bundle = ControlledBundle()
        self.loader = patch("ctr_platform.api.load_bundle", return_value=self.bundle)
        self.load = self.loader.start()
        self.addCleanup(self.loader.stop)
        self.body = {"request_id": "request-1", "features": [{"category": "first", "numeric": 1}]}
        self.bid_body = {
            "request_id": "bid-1",
            "features": self.body["features"][0],
            "value_per_click_micros": 1_000_000,
            "max_bid_cpm_micros": 1_000_000_000,
        }

    def app(self, **kwargs):
        # Functional responses must not depend on a shared host meeting the
        # production 100 ms SLO. Timeout/admission cases set their own budgets.
        kwargs.setdefault("timeout_ms", 2_000)
        return create_app(Path("bundle-under-test"), **kwargs)

    def test_bundle_loads_and_warms_once(self) -> None:
        with TestClient(self.app()) as client:
            self.assertEqual(self.bundle.calls, 1)
            for _ in range(2):
                self.assertEqual(client.post("/predict", json=self.body).status_code, 200)
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(
                health.json(), {"status": "ready", "bundle_id": "bundle-test", "max_in_flight": 2}
            )
        self.load.assert_called_once_with(Path("bundle-under-test"))
        self.assertEqual(self.bundle.calls, 3)

    def test_single_and_batch_order_identity_and_count(self) -> None:
        with TestClient(self.app()) as client:
            single = client.post("/predict", json=self.body).json()
            self.assertEqual(
                single,
                {
                    "request_id": "request-1",
                    "bundle_id": "bundle-test",
                    "probabilities": [0.1],
                    "prediction_count": 1,
                },
            )
            rows = [{"category": "second", "numeric": None}, {"category": None, "numeric": 2.5}]
            response = client.post("/predict", json={"request_id": "batch", "features": rows})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["probabilities"], [0.8, 0.1])
            self.assertEqual(response.json()["prediction_count"], 2)

    def test_request_contract_rejects_invalid_bodies(self) -> None:
        invalid_bodies = [
            {},
            {"request_id": " ", "features": self.body["features"]},
            {"request_id": 1, "features": self.body["features"]},
            {"request_id": "x", "features": []},
            {"request_id": "x", "features": self.body["features"] * 257},
            {**self.body, "unknown": True},
            {**self.body, "request_id": "r" * 257},
            {"request_id": "x", "features": [{f"feature-{index}": 1 for index in range(129)}]},
            {"request_id": "x", "features": [{"n" * 129: 1}]},
            {"request_id": "x", "features": [{"category": "v" * 4097, "numeric": 1}]},
            {"request_id": "x", "features": [{"category": True, "numeric": 1}]},
            {"request_id": "x", "features": [{"category": "first", "numeric": False}]},
            {"request_id": "x", "features": [{"category": ["nested"], "numeric": 1}]},
        ]
        with TestClient(self.app()) as client:
            for body in invalid_bodies:
                with self.subTest(body=body):
                    self.assertEqual(client.post("/predict", json=body).status_code, 422)
            response = client.post(
                "/predict",
                content='{"request_id":"x","features":[{"category":"first","numeric":NaN}]}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(response.status_code, 422)
            self.assertEqual(self.bundle.calls, 1)

    def test_maximum_batch_is_accepted(self) -> None:
        with TestClient(self.app()) as client:
            response = client.post(
                "/predict", json={"request_id": "max", "features": self.body["features"] * 256}
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["prediction_count"], 256)

    def test_feature_error_is_sanitized(self) -> None:
        with TestClient(self.app()) as client:
            response = client.post("/predict", json={"request_id": "x", "features": [{"wrong": 1}]})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private", response.text)

    def test_invalid_configuration_is_rejected(self) -> None:
        for kwargs in (
            {"max_in_flight": 0},
            {"max_in_flight": True},
            {"max_in_flight": 1.5},
            {"timeout_ms": 0},
            {"timeout_ms": True},
            {"timeout_ms": float("nan")},
            {"timeout_ms": float("inf")},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises((ValueError, TypeError)):
                    self.app(**kwargs)

    def test_load_failure_aborts_startup(self) -> None:
        self.load.side_effect = ValueError("invalid artifact")
        with self.assertRaisesRegex(ValueError, "artifact"):
            with TestClient(self.app()):
                pass

    def test_invalid_warmup_output_aborts_startup(self) -> None:
        self.bundle.invalid_output = True
        with self.assertRaises(RuntimeError):
            with TestClient(self.app()):
                pass

    def test_saturation_fails_fast_and_original_finishes(self) -> None:
        with TestClient(self.app(max_in_flight=1, timeout_ms=2_000)) as client:
            self.bundle.block = True
            with ThreadPoolExecutor(max_workers=1) as requests:
                first = requests.submit(client.post, "/predict", json=self.body)
                try:
                    self.assertTrue(self.bundle.started.wait(timeout=2))
                    excess = client.post("/predict", json=self.body)
                    self.assertEqual(excess.status_code, 503)
                    self.assertIn("Retry-After", excess.headers)
                finally:
                    self.bundle.release.set()
                self.assertEqual(first.result(timeout=3).status_code, 200)

    def test_timeout_keeps_admission_until_actual_work_finishes(self) -> None:
        with TestClient(self.app(max_in_flight=1, timeout_ms=20)) as client:
            self.bundle.block = True
            try:
                timed_out = client.post("/predict", json=self.body)
                self.assertTrue(self.bundle.started.is_set())
                self.assertEqual(timed_out.status_code, 504)
                self.assertEqual(client.post("/predict", json=self.body).status_code, 503)
            finally:
                self.bundle.release.set()

    def test_scorer_failure_is_sanitized_and_releases_capacity(self) -> None:
        with TestClient(self.app(max_in_flight=1)) as client:
            self.bundle.failure = RuntimeError("private filesystem and secret detail")
            failure = client.post("/predict", json=self.body)
            self.assertEqual(failure.status_code, 500)
            self.assertNotIn("private", failure.text)
            self.bundle.failure = None
            self.assertEqual(client.post("/predict", json=self.body).status_code, 200)

    def test_invalid_output_is_not_returned_as_prediction(self) -> None:
        with TestClient(self.app()) as client:
            self.bundle.invalid_output = True
            self.assertEqual(client.post("/predict", json=self.body).status_code, 500)

    def test_bid_contract_is_single_candidate_usd_and_strict_integer_money(self) -> None:
        invalid_bodies = [
            {**self.bid_body, "currency": "GBP"},
            {**self.bid_body, "features": self.body["features"]},
            {**self.bid_body, "request_id": " "},
            {**self.bid_body, "features": {"numeric": True}},
            {**self.bid_body, "unknown": 1},
            {**self.bid_body, "features": {f"feature-{index}": 1 for index in range(129)}},
            {**self.bid_body, "features": {"category": "v" * 4097, "numeric": 1}},
        ]
        for name in ("value_per_click_micros", "max_bid_cpm_micros", "floor_cpm_micros"):
            for value in (True, 1.5, -1, 1_000_000_000_001):
                invalid_bodies.append({**self.bid_body, name: value})
        with TestClient(self.app()) as client:
            for body in invalid_bodies:
                with self.subTest(body=body):
                    self.assertEqual(client.post("/bid", json=body).status_code, 422)
            self.assertEqual(self.bundle.calls, 1)

    def test_bid_no_value_and_floor_are_successfully_scored_decisions(self) -> None:
        with TestClient(self.app()) as client:
            for options, reason in (
                ({"value_per_click_micros": 0}, "no_value"),
                ({"max_bid_cpm_micros": 10, "floor_cpm_micros": 11}, "below_floor"),
            ):
                with self.subTest(options=options):
                    response = client.post("/bid", json={**self.bid_body, **options})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["reason"], reason)
                    self.assertEqual(response.json()["bid_cpm_micros"], 0)
                    self.assertEqual(response.json()["prediction_count"], 1)
            self.assertEqual(self.bundle.calls, 3)

    def test_predict_and_bid_share_one_admission_limit(self) -> None:
        for blocked_endpoint, excess_endpoint in (("/predict", "/bid"), ("/bid", "/predict")):
            with self.subTest(blocked_endpoint=blocked_endpoint):
                self.bundle = ControlledBundle()
                self.load.return_value = self.bundle
                bodies = {"/predict": self.body, "/bid": self.bid_body}
                with TestClient(self.app(max_in_flight=1, timeout_ms=2_000)) as client:
                    self.bundle.block = True
                    with ThreadPoolExecutor(max_workers=1) as requests:
                        first = requests.submit(
                            client.post, blocked_endpoint, json=bodies[blocked_endpoint]
                        )
                        try:
                            self.assertTrue(self.bundle.started.wait(timeout=2))
                            self.assertEqual(
                                client.post(
                                    excess_endpoint, json=bodies[excess_endpoint]
                                ).status_code,
                                503,
                            )
                        finally:
                            self.bundle.release.set()
                        self.assertEqual(first.result(timeout=3).status_code, 200)

    def test_bid_timeout_holds_shared_predict_capacity(self) -> None:
        with TestClient(self.app(max_in_flight=1, timeout_ms=20)) as client:
            self.bundle.block = True
            try:
                response = client.post("/bid", json=self.bid_body)
                self.assertEqual(response.status_code, 504)
                self.assertTrue(self.bundle.started.is_set())
                self.assertEqual(client.post("/predict", json=self.body).status_code, 503)
            finally:
                self.bundle.release.set()


class RealBundleApiTests(unittest.TestCase):
    """Small genuine training is parity evidence, not data quality or capacity evidence."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.bundle_path = Path(cls.temporary.name) / "bundle"
        train(
            fixture_splits(records_per_split=40),
            {"source": "synthetic API test fixture, not benchmark evidence"},
            cls.bundle_path,
            TrainingConfig(n_features=128, max_rounds=8, early_stopping_rounds=2),
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_real_bundle_http_batch_and_singleton_match_offline(self) -> None:
        bundle = load_bundle(self.bundle_path)
        rows = [
            {"site": "news", "count": 0.0},
            {"site": "unseen-site", "count": None},
            {"site": None, "count": None},
        ]
        expected = bundle.predict(rows)
        with TestClient(create_app(self.bundle_path, timeout_ms=5_000)) as client:
            response = client.post("/predict", json={"request_id": "real-batch", "features": rows})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["bundle_id"], bundle.bundle_id)
            np.testing.assert_allclose(
                response.json()["probabilities"], expected, rtol=0, atol=1e-7
            )
            for row, probability in zip(rows, expected, strict=True):
                singleton = client.post(
                    "/predict", json={"request_id": "single", "features": [row]}
                )
                self.assertEqual(singleton.status_code, 200)
                self.assertAlmostEqual(singleton.json()["probabilities"][0], probability, places=7)

    def test_real_bundle_feature_type_errors_are_422(self) -> None:
        rows = [{"site": 1, "count": 2.0}, {"site": "news", "count": "not-a-number"}]
        with TestClient(create_app(self.bundle_path, timeout_ms=5_000)) as client:
            for row in rows:
                with self.subTest(row=row):
                    response = client.post(
                        "/predict", json={"request_id": "bad-types", "features": [row]}
                    )
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn("requires", response.text)

    def test_real_bundle_bid_matches_offline_ctr_and_value_arithmetic(self) -> None:
        bundle = load_bundle(self.bundle_path)
        row = {"site": "news", "count": 0.0}
        expected_probability = float(bundle.predict([row])[0])
        value_per_click = 1_000_000
        cap = 1_000_000_000
        expected_bid = min(
            cap,
            int(
                (Decimal(str(expected_probability)) * 1000 * value_per_click).to_integral_value(
                    rounding=ROUND_DOWN
                )
            ),
        )
        with TestClient(create_app(self.bundle_path, timeout_ms=5_000)) as client:
            response = client.post(
                "/bid",
                json={
                    "request_id": "real-bid",
                    "features": row,
                    "value_per_click_micros": value_per_click,
                    "max_bid_cpm_micros": cap,
                },
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["request_id"], "real-bid")
        self.assertEqual(payload["bundle_id"], bundle.bundle_id)
        self.assertAlmostEqual(payload["ctr"], expected_probability, places=7)
        self.assertEqual(payload["bid_cpm_micros"], expected_bid)
        self.assertEqual(payload["reason"], "bid")
        self.assertEqual(payload["currency"], "USD")
        self.assertEqual(payload["prediction_count"], 1)


if __name__ == "__main__":
    unittest.main()

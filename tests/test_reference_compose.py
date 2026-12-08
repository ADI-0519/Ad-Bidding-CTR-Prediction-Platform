"""Resolve the real Compose model without connecting to a container daemon."""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DOCKER = shutil.which("docker")
IMAGE = "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f"


@unittest.skipUnless(DOCKER, "Docker CLI with Compose is required to resolve this profile")
class ReferenceComposeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.default = cls.resolve()
        cls.isolated = cls.resolve(port="9094", project="ctr-clean-reference-config-test")

    @staticmethod
    def resolve(*, port=None, project=None, benchmark=False):
        environment = os.environ.copy()
        environment.pop("CTR_KAFKA_PORT", None)
        environment.pop("COMPOSE_PROJECT_NAME", None)
        if port is not None:
            environment["CTR_KAFKA_PORT"] = port
        with TemporaryDirectory() as temporary:
            # An explicit empty env file prevents a developer's local .env from
            # changing the default-port case. No daemon or namespace is created.
            env_file = Path(temporary) / "empty.env"
            env_file.write_text("", encoding="utf-8")
            command = [
                DOCKER,
                "compose",
                "--env-file",
                str(env_file),
                "--file",
                str(ROOT / "infra" / "compose.yaml"),
            ]
            if benchmark:
                command.extend(["--file", str(ROOT / "infra" / "benchmark-compose.yaml")])
            if project is not None:
                command.extend(["--project-name", project])
            command.extend(["config", "--format", "json"])
            completed = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        if completed.returncode:
            raise AssertionError(f"Compose config failed: {completed.stderr}")
        return json.loads(completed.stdout)

    def assert_client_port(self, model, expected_port):
        kafka = model["services"]["kafka"]
        self.assertEqual(len(kafka["ports"]), 1)
        mapping = kafka["ports"][0]
        self.assertEqual(mapping["host_ip"], "127.0.0.1")
        self.assertEqual(str(mapping["published"]), str(expected_port))
        self.assertEqual(mapping["target"], expected_port)
        environment = kafka["environment"]
        self.assertEqual(
            environment["KAFKA_LISTENERS"],
            f"PLAINTEXT://:{expected_port},CONTROLLER://:9093",
        )
        self.assertEqual(
            environment["KAFKA_ADVERTISED_LISTENERS"],
            f"PLAINTEXT://127.0.0.1:{expected_port}",
        )
        self.assertEqual(
            kafka["healthcheck"]["test"],
            [
                "CMD-SHELL",
                "/opt/kafka/bin/kafka-broker-api-versions.sh "
                f"--bootstrap-server localhost:{expected_port} >/dev/null 2>&1",
            ],
        )

    def test_default_endpoint_and_retained_project_name_are_unchanged(self):
        self.assertEqual(self.default["name"], "ctr-research")
        self.assert_client_port(self.default, 9092)

    def test_override_is_coherent_and_volume_is_project_scoped(self):
        self.assertEqual(self.isolated["name"], "ctr-clean-reference-config-test")
        self.assert_client_port(self.isolated, 9094)
        for model in (self.default, self.isolated):
            with self.subTest(project=model["name"]):
                volume = model["volumes"]["kafka-data"]
                self.assertEqual(volume["name"], f"{model['name']}_kafka-data")
                self.assertFalse(volume.get("external", False))
                for service, target in (
                    ("kafka", "/tmp/kafka-logs"),
                    ("kafka-storage-init", "/var/lib/kafka-data"),
                ):
                    self.assertEqual(
                        [
                            (mount["type"], mount["source"], mount["target"])
                            for mount in model["services"][service]["volumes"]
                        ],
                        [("volume", "kafka-data", target)],
                    )
        self.assertNotEqual(
            self.default["volumes"]["kafka-data"]["name"],
            self.isolated["volumes"]["kafka-data"]["name"],
        )

    def test_reference_preserves_image_resource_and_durability_controls(self):
        for model in (self.default, self.isolated):
            with self.subTest(project=model["name"]):
                kafka = model["services"]["kafka"]
                self.assertEqual(kafka["image"], IMAGE)
                self.assertEqual(model["services"]["kafka-storage-init"]["image"], IMAGE)
                self.assertEqual(kafka["cpus"], 2)
                self.assertEqual(int(kafka["mem_limit"]), 2 * 1024**3)
                environment = kafka["environment"]
                self.assertEqual(environment["KAFKA_HEAP_OPTS"], "-Xms512m -Xmx1024m")
                for key in (
                    "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR",
                    "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR",
                    "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR",
                ):
                    self.assertEqual(environment[key], "1")
                self.assertEqual(environment["KAFKA_CONTROLLER_QUORUM_VOTERS"], "1@localhost:9093")
                self.assertEqual(environment["KAFKA_AUTO_CREATE_TOPICS_ENABLE"], "false")

    def test_benchmark_overlay_changes_only_probe_scheduling(self):
        actual = self.resolve(
            port="9094", project="ctr-clean-reference-config-test", benchmark=True
        )
        expected = json.loads(json.dumps(self.isolated))
        expected["services"]["kafka"]["healthcheck"].update(
            interval="24h0m0s", start_period="1m30s", start_interval="5s"
        )
        self.assertEqual(actual, expected)
        self.assert_client_port(actual, 9094)


class ReferenceStudyConfigTests(unittest.TestCase):
    def test_clean_reference_changes_only_the_bootstrap_endpoint(self):
        original = json.loads((ROOT / "configs" / "kafka-reference-study.json").read_text())
        clean = json.loads((ROOT / "configs" / "kafka-clean-reference-study.json").read_text())
        self.assertEqual(original["bootstrap_servers"], "127.0.0.1:9092")
        original["bootstrap_servers"] = "127.0.0.1:9094"
        self.assertEqual(clean, original)


if __name__ == "__main__":
    unittest.main()

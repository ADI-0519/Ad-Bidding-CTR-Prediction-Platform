"""Resolve reference topology and image inputs; no daemon or performance test."""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DOCKER = shutil.which("docker")
PYTHON_IMAGE = "python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d"
UV_IMAGE = "ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff"
KAFKA_IMAGE = (
    "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f"
)


class ReferenceDockerfileTests(unittest.TestCase):
    def test_dependency_downloads_keep_tls_verification_with_system_certificate_trust(self):
        source = (ROOT / "infra/Dockerfile.reference").read_text(encoding="utf-8")
        text = " ".join(source.replace("\\\n", " ").split())
        self.assertIn("ca-certificates", text)
        self.assertIn("uv --system-certs sync --locked", text)
        self.assertNotIn("--allow-insecure-host", text)
        self.assertNotIn("UV_INSECURE_HOST", text)
        self.assertIn("--mount=type=secret,id=reference_ca", text)
        self.assertIn("if [ -s /run/secrets/reference_ca ]", text)
        self.assertIn("export SSL_CERT_FILE=", text)
        self.assertIn("trap 'rm -f", text)
        self.assertNotIn("ENV SSL_CERT_FILE", text)

    def test_dependency_only_image_is_pinned_and_source_not_copied(self):
        source = (ROOT / "infra/Dockerfile.reference").read_text(encoding="utf-8")
        text = " ".join(source.replace("\\\n", " ").split())
        self.assertIn(f"FROM {UV_IMAGE} AS uv", text)
        self.assertIn(f"FROM {PYTHON_IMAGE}", text)
        for argument in (
            "--locked",
            "--no-install-project",
            "--no-python-downloads",
            "--group dev",
            "--group research",
            "--python /usr/local/bin/python3.12",
        ):
            self.assertIn(argument, text)
        self.assertIn("UV_PROJECT_ENVIRONMENT=/opt/venv", text)
        self.assertIn("PYTHONPATH=/workspace", text)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", text)
        self.assertIn("libgomp1", text)
        self.assertIn("util-linux", text)
        self.assertIn("RUN mkdir -p /output", text)
        copies = [
            line.split()[1:-1]
            for line in source.splitlines()
            if line.startswith("COPY ") and not line.startswith("COPY --from=")
        ]
        self.assertTrue(copies)
        permitted = {"pyproject.toml", "uv.lock", ".python-version", "README.md"}
        self.assertEqual({item for group in copies for item in group}, permitted)
        entry = next(line for line in source.splitlines() if line.startswith("ENTRYPOINT "))
        self.assertEqual(
            json.loads(entry.split(" ", 1)[1]),
            ["taskset", "--cpu-list", "8,10,12,14", "/opt/venv/bin/python"],
        )
        command = next(line for line in source.splitlines() if line.startswith("CMD "))
        self.assertEqual(json.loads(command.split(" ", 1)[1]), ["-m", "ctr_platform", "--help"])


@unittest.skipUnless(DOCKER, "Docker Compose CLI required for model resolution")
class LinuxReferenceComposeTests(unittest.TestCase):
    @staticmethod
    def resolve(*, reference=True, project="ctr-linux-unit"):
        environment = os.environ.copy()
        for key in ("CTR_KAFKA_PORT", "COMPOSE_PROJECT_NAME", "CTR_REFERENCE_OUTPUT"):
            environment.pop(key, None)
        with TemporaryDirectory() as temporary:
            path = Path(temporary)
            env_file = path / "empty.env"
            env_file.write_text("", encoding="utf-8")
            command = [
                DOCKER,
                "compose",
                "--env-file",
                str(env_file),
                "--file",
                str(ROOT / "infra/compose.yaml"),
                "--project-name",
                project,
            ]
            if reference:
                command += [
                    "--file",
                    str(ROOT / "infra/reference-compose.yaml"),
                    "--profile",
                    "reference",
                ]
            command += ["config", "--format", "json"]
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        return result

    @classmethod
    def setUpClass(cls):
        cls.model = cls.resolve()
        if cls.model.returncode:
            raise AssertionError(cls.model.stderr)
        cls.model = json.loads(cls.model.stdout)

    def test_runner_budget_source_mount_and_only_native_output_volume_is_writable(self):
        runner = self.model["services"]["runner"]
        self.assertEqual(runner["profiles"], ["reference"])
        self.assertEqual(runner["platform"], "linux/amd64")
        self.assertEqual(runner["cpuset"], "0,2,4,6,8,10,12,14")
        self.assertEqual(runner["cpus"], 8)
        self.assertEqual(int(runner["mem_limit"]), 16 * 1024**3)
        self.assertTrue(runner["read_only"])
        self.assertEqual(runner["working_dir"], "/workspace")
        self.assertEqual(runner["environment"]["CTR_REFERENCE_CPU_IDS"], "0,2,4,6,8,10,12,14")
        mounts = {mount["target"]: mount for mount in runner["volumes"]}
        self.assertEqual(set(mounts), {"/workspace", "/output"})
        self.assertEqual(mounts["/workspace"]["type"], "bind")
        self.assertIs(mounts["/workspace"]["bind"].get("create_host_path", False), False)
        self.assertTrue(mounts["/workspace"]["read_only"])
        self.assertEqual(Path(mounts["/workspace"]["source"]).resolve(), ROOT)
        self.assertFalse(mounts["/output"].get("read_only", False))
        self.assertEqual(mounts["/output"]["type"], "volume")
        self.assertEqual(mounts["/output"]["source"], "reference-output")
        self.assertTrue(mounts["/output"]["volume"]["nocopy"])
        self.assertEqual(len(runner["tmpfs"]), 1)
        self.assertIn("/tmp:", runner["tmpfs"][0])
        self.assertIn("size=256m", runner["tmpfs"][0])
        self.assertEqual(runner["depends_on"]["kafka"]["condition"], "service_healthy")

    def test_internal_listener_and_host_health_have_no_inherited_9092_mapping(self):
        kafka = self.model["services"]["kafka"]
        self.assertEqual(
            kafka["ports"],
            [
                {
                    "mode": "ingress",
                    "host_ip": "127.0.0.1",
                    "target": 9094,
                    "published": "9094",
                    "protocol": "tcp",
                }
            ],
        )
        environment = kafka["environment"]
        self.assertEqual(
            environment["KAFKA_LISTENERS"], "PLAINTEXT://:9094,INTERNAL://:19092,CONTROLLER://:9093"
        )
        self.assertEqual(
            environment["KAFKA_ADVERTISED_LISTENERS"],
            "PLAINTEXT://127.0.0.1:9094,INTERNAL://kafka:19092",
        )
        self.assertEqual(environment["KAFKA_INTER_BROKER_LISTENER_NAME"], "INTERNAL")
        self.assertEqual(
            set(environment["KAFKA_LISTENER_SECURITY_PROTOCOL_MAP"].split(",")),
            {"CONTROLLER:PLAINTEXT", "PLAINTEXT:PLAINTEXT", "INTERNAL:PLAINTEXT"},
        )
        self.assertIn("--bootstrap-server localhost:9094", kafka["healthcheck"]["test"][1])
        self.assertEqual(environment["KAFKA_CONTROLLER_QUORUM_VOTERS"], "1@localhost:9093")

    def test_broker_resources_durability_and_project_volume_are_preserved(self):
        kafka = self.model["services"]["kafka"]
        self.assertEqual(kafka["image"], KAFKA_IMAGE)
        self.assertEqual(self.model["services"]["kafka-storage-init"]["image"], KAFKA_IMAGE)
        self.assertEqual(kafka["cpus"], 2)
        self.assertEqual(kafka["cpuset"], "16,18")
        self.assertEqual(int(kafka["mem_limit"]), 2 * 1024**3)
        self.assertEqual(kafka["environment"]["KAFKA_HEAP_OPTS"], "-Xms512m -Xmx1024m")
        for name in (
            "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR",
            "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR",
            "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR",
        ):
            self.assertEqual(kafka["environment"][name], "1")
        self.assertEqual(kafka["environment"]["KAFKA_AUTO_CREATE_TOPICS_ENABLE"], "false")
        self.assertEqual(self.model["volumes"]["kafka-data"]["name"], "ctr-linux-unit_kafka-data")
        self.assertFalse(self.model["volumes"]["kafka-data"].get("external", False))

    def test_new_projects_get_distinct_native_output_and_broker_volumes(self):
        result = self.resolve(project="ctr-linux-second")
        self.assertEqual(result.returncode, 0, result.stderr)
        second = json.loads(result.stdout)
        for volume in ("reference-output", "kafka-data"):
            self.assertEqual(self.model["volumes"][volume]["name"], f"ctr-linux-unit_{volume}")
            self.assertEqual(second["volumes"][volume]["name"], f"ctr-linux-second_{volume}")
            self.assertFalse(self.model["volumes"][volume].get("external", False))
            self.assertNotEqual(
                self.model["volumes"][volume]["name"], second["volumes"][volume]["name"]
            )

    def test_base_profile_still_has_only_original_broker_services_and_9092(self):
        result = self.resolve(reference=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        base = json.loads(result.stdout)
        self.assertEqual(set(base["services"]), {"kafka", "kafka-storage-init"})
        self.assertEqual(base["services"]["kafka"]["ports"][0]["target"], 9092)
        self.assertEqual(
            base["services"]["kafka"]["environment"]["KAFKA_ADVERTISED_LISTENERS"],
            "PLAINTEXT://127.0.0.1:9092",
        )


if __name__ == "__main__":
    unittest.main()

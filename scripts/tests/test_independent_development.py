"""Exercise the standalone launcher and package-only qualification entry points."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]


class IndependentDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ("DIOS_SOURCE", "PYTHONPATH")}

    def test_standalone_http_service_restart_keeps_organization(self):
        token = "independent-fixture-" + "x" * 40
        token_file = self.root / "operator.token"
        token_file.write_text(token)
        token_file.chmod(0o600)
        config = self.root / "non1.json"
        config.write_text(json.dumps({"state_dir": str(self.root / "state"),
            "accounts": {}, "templates": {},
            "operators": [{"id": "test-admin", "role": "admin", "token_file": str(token_file)}]}))
        config.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/api/v1"
        # A real subprocess runs the actual launcher while rejecting backend imports.
        bootstrap = ("import runpy,sys; from pathlib import Path; "
            "sys.path.insert(0,str(Path(sys.argv[1]).parent)); "
            "from qualify_application import NoBackendImports; "
            "sys.meta_path.insert(0,NoBackendImports()); "
            "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')")

        def request(path, body=None):
            headers = {"Authorization": "Bearer " + token}
            if body is not None:
                headers["Content-Type"] = "application/json"
            req = Request(url + path, headers=headers, method="PUT" if body else "GET",
                          data=json.dumps(body).encode() if body else None)
            with urlopen(req, timeout=2) as response:
                return json.load(response)

        organization = None
        for restart in (False, True):
            with (self.root / "server.log").open("a") as log:
                process = subprocess.Popen([sys.executable, "-I", "-c", bootstrap,
                    str(ROOT / "scripts/run_non1_development.py"), "--config", str(config),
                    "--port", str(port)], env=self.env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    while True:
                        try:
                            state = request("/state")
                            break
                        except URLError:
                            if process.poll() is not None or time.monotonic() > deadline:
                                self.fail("Standalone service did not start: " + (self.root / "server.log").read_text())
                            time.sleep(0.05)
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(url + "/state", timeout=2)
                    self.assertEqual(denied.exception.code, 401)
                    if restart:
                        self.assertEqual(state["organization_root"], organization)
                    else:
                        self.assertIsNone(state["organization_root"])
                        self.assertEqual(state["employees"], [])
                        organization = request("/organization", {"name": "独立应用", "expected_version": 0})
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
        self.assertFalse((self.root / "runtime.sqlite").exists())

    def test_changed_point_qualifiers_run_without_backend_source(self):
        selections = {
            "workforce_registry": "test_registry.RegistryTests.test_template_snapshot_and_history_survive_restart",
            "directory_bridge": "test_mapping.MappingTests.test_deterministic_union_and_noop_after_publish",
        }
        for script, selected in selections.items():
            with self.subTest(script=script):
                output = self.root / script
                result = subprocess.run([sys.executable, str(ROOT / f"scripts/qualify_{script}.py"),
                    "--output", str(output), "--test", selected], env=self.env,
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                report = json.loads((output / "result.json").read_text())
                self.assertEqual(report["tests_run"], 1)
                self.assertEqual(report["selected_tests"], [selected])
                self.assertEqual(report["suite"], "independent-application")
                self.assertIn("DiOS Worker/E2AG execution enforcement", report["not_qualified"])

    def test_independent_qualifier_rejects_whitebox_selection(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/qualify_workforce_registry.py"),
            "--output", str(self.root / "denied"), "--test", "test_runtime_integration"],
            env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("outside the independent application suite", result.stderr)
        self.assertFalse((self.root / "denied/result.json").exists())


if __name__ == "__main__":
    unittest.main()

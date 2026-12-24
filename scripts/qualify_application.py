"""Installed No.N+1 application tests, without importing a DiOS backend."""
import argparse
import hashlib
from importlib import import_module
from importlib.abc import MetaPathFinder
from importlib.metadata import version
import json
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUITES = {
    "workforce-registry": {
        "module": "dios_workforce.registry",
        "distribution": "dios-workforce-registry",
        "tests": ["test_registry", "test_organization_setup", "test_organization_lifecycle",
                  "test_memberships", "test_employee_preparation", "test_job_assignment",
                  "test_employee_batch", "test_directory",
                  "test_oidc_login", "test_oidc_renewal", "test_workitems", "test_rework",
                  "test_groups", "test_interventions", "test_compensations", "test_work_api", "test_work_operations", "test_intervention_api", "test_authorization", "test_spaces", "test_knowledge"],
    },
    "directory-bridge": {
        "module": "dios_directory.mapping",
        "distribution": "dios-directory-bridge",
        "tests": ["test_mapping", "test_sync"],
    },
}


class NoBackendImports(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "app" or fullname.startswith("app."):
            raise ImportError("Application qualification cannot import the DiOS backend: " + fullname)
        return None


def main(application):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--test", action="append", help="Only run a named test in this application's independent suite")
    args = parser.parse_args()
    config = SUITES[application]
    names = args.test or config["tests"]
    if any(name.split(".")[0] not in config["tests"] for name in names):
        parser.error("Selected test is outside the independent application suite")
    if any(name == "app" or name.startswith("app.") for name in sys.modules):
        raise RuntimeError("DiOS backend was already loaded")
    sys.meta_path.insert(0, NoBackendImports())
    installed = import_module(config["module"])
    module_path = Path(installed.__file__).resolve()
    if module_path.is_relative_to(ROOT / "applications"):
        raise RuntimeError("Install the application package first")
    test_root = ROOT / "applications" / application / "tests"
    sys.path.insert(0, str(test_root))
    suite = unittest.TestLoader().loadTestsFromNames(names)
    cases = []

    class Result(unittest.TextTestResult):
        def addSuccess(self, test):
            super().addSuccess(test)
            cases.append({"test": test.id(), "state": "passed"})

        def addFailure(self, test, error):
            super().addFailure(test, error)
            cases.append({"test": test.id(), "state": "failed"})

        def addError(self, test, error):
            super().addError(test, error)
            cases.append({"test": test.id(), "state": "error"})

        def addSkip(self, test, reason):
            super().addSkip(test, reason)
            cases.append({"test": test.id(), "state": "skipped", "reason": reason})

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with (output / "tests.log").open("w", encoding="utf-8") as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=Result).run(suite)
    sources = [ROOT / "scripts/qualify_application.py"]
    sources += [test_root / (name + ".py") for name in config["tests"]]
    report = {
        "result": "PASS" if result.wasSuccessful() and result.testsRun and not result.skipped else "FAIL",
        "suite": "independent-application",
        "application": config["distribution"] + "==" + version(config["distribution"]),
        "tests_run": result.testsRun, "skipped": len(result.skipped),
        "selected_tests": names, "cases": cases,
        "duration_seconds": round(time.time() - started, 3),
        "installed_module_sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
        "source_hashes": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "conditions": {"storage": "isolated application state",
                       "dependencies": "installed packages and public SDK; backend imports rejected",
                       "external_services": "contract test doubles and local synthetic services"},
        "not_qualified": ["DiOS Worker/E2AG execution enforcement", "live enterprise directory/IdP",
                          "Cross-system qualification (HQIT/DiOS#65 archive)"],
    }
    (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("result", "suite", "tests_run", "skipped", "duration_seconds")}))
    return 0 if report["result"] == "PASS" else 1

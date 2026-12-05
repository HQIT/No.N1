"""Changed-point checks for independent application and public runtime contracts."""
import copy
import json
from pathlib import Path
import unittest

from scripts.check_contract_boundaries import check

ROOT = Path(__file__).resolve().parents[2]


class ContractBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.application = json.loads((ROOT / "contracts/non1/v1/application.schema.json").read_text())
        self.runtime = json.loads((ROOT / "contracts/v1/domain.schema.json").read_text())
        self.upstream = copy.deepcopy(self.runtime)

    def test_application_can_evolve_without_upstream_equality(self):
        self.application["$defs"]["WorkItem"]["properties"]["state"]["enum"].append("execution_failed")
        self.upstream["$defs"]["WorkItem"]["properties"]["state"]["enum"].append("other_state")
        check(self.application, self.runtime, self.upstream)

    def test_public_runtime_field_change_is_rejected(self):
        self.upstream["$defs"]["Run"]["properties"]["id"]["type"] = "integer"
        with self.assertRaisesRegex(ValueError, "runtime baseline differs"):
            check(self.application, self.runtime, self.upstream)

    def test_public_reference_is_checked_even_when_owned_elsewhere(self):
        for schema in (self.runtime, self.upstream):
            schema["$defs"]["Run"]["properties"]["shared"] = {"$ref": "#/$defs/Workspace"}
        self.upstream["$defs"]["Workspace"]["required"].append("new_field")
        with self.assertRaisesRegex(ValueError, "runtime baseline differs"):
            check(self.application, self.runtime, self.upstream)

    def test_application_reference_must_resolve_locally(self):
        self.application["$defs"]["WorkItem"]["properties"]["application_ref"]["$ref"] = "urn:dios:private"
        with self.assertRaisesRegex(ValueError, "resolve locally"):
            check(self.application, self.runtime)

    def test_application_identity_and_ownership_are_independent(self):
        self.application["$id"] = self.runtime["$id"]
        with self.assertRaisesRegex(ValueError, "distinct schema identities"):
            check(self.application, self.runtime)
        self.application["$id"] = "urn:non1:contracts:v1:application"
        self.application["$defs"]["WorkItem"]["x-owner"] = "L1"
        with self.assertRaisesRegex(ValueError, "foreign owner"):
            check(self.application, self.runtime)


if __name__ == "__main__":
    unittest.main()

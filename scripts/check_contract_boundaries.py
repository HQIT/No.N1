"""Check the public runtime baseline separately from No.N+1-owned definitions."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(application, runtime, upstream=None):
    definitions = application["$defs"]
    if application["$id"] == runtime["$id"]:
        raise ValueError("Application and runtime must have distinct schema identities")
    for name, definition in definitions.items():
        if definition.get("x-owner") != "No.N+1":
            raise ValueError(f"Application definition has a foreign owner: {name}")

    def references(value):
        if isinstance(value, dict):
            if "$ref" in value:
                ref = value["$ref"]
                if not ref.startswith("#/$defs/") or ref[len("#/$defs/"):] not in definitions:
                    raise ValueError(f"Application definition must resolve locally: {ref}")
            for child in value.values():
                references(child)
        elif isinstance(value, list):
            for child in value:
                references(child)

    references(definitions)
    if upstream is not None:
        # Compare L1 and every definition its public payloads reference.
        # Unrelated application definitions evolve in their owning products.
        def runtime_definitions(schema):
            all_definitions = schema["$defs"]
            pending = [name for name, value in all_definitions.items()
                       if value.get("x-owner") == "L1"]
            selected = {}

            def collect(value):
                if isinstance(value, dict):
                    if "$ref" in value:
                        ref = value["$ref"]
                        if not ref.startswith("#/$defs/"):
                            raise ValueError(f"Unresolved runtime reference: {ref}")
                        pending.append(ref[len("#/$defs/"):])
                    for child in value.values():
                        collect(child)
                elif isinstance(value, list):
                    for child in value:
                        collect(child)

            while pending:
                name = pending.pop()
                if name in selected:
                    continue
                if name not in all_definitions:
                    raise ValueError(f"Missing runtime definition: {name}")
                selected[name] = all_definitions[name]
                collect(selected[name])
            return selected
        expected = runtime_definitions(runtime)
        if not expected or expected != runtime_definitions(upstream):
            raise ValueError("DiOS runtime baseline differs; review the SDK/contract pin")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dios-schema", type=Path)
    args = parser.parse_args()
    application = json.loads((ROOT / "contracts/non1/v1/application.schema.json").read_text())
    runtime = json.loads((ROOT / "contracts/v1/domain.schema.json").read_text())
    upstream = json.loads(args.dios_schema.read_text()) if args.dios_schema else None
    check(application, runtime, upstream)
    print("No.N+1 application definitions are self-contained; " +
          ("DiOS L1 baseline matches." if upstream else "runtime comparison not requested."))


if __name__ == "__main__":
    main()

"""Validate implementation work-package JSON against the committed schema.

`FND-CICD-001` gate 6. Uses the standard library so the check cannot drift from
an undeclared dependency. A work package missing a required field, carrying an
unknown status, or adding an undeclared property fails.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas/implementation-work-package.schema.json"
PACKAGES = ROOT / "docs/implementation/work-packages"


def _errors_for(instance: dict[str, Any], schema: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    required = schema.get("required", [])
    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False:
        extra = sorted(set(instance) - set(properties))
        if extra:
            errors.append(f"{label}: undeclared properties {extra}")
    for key in required:
        if key not in instance:
            errors.append(f"{label}: missing required property {key}")
    for key, rules in properties.items():
        if key not in instance:
            continue
        value = instance[key]
        expected = rules.get("type")
        if expected == "string" and not isinstance(value, str):
            errors.append(f"{label}: {key} must be a string")
        if expected == "boolean" and not isinstance(value, bool):
            errors.append(f"{label}: {key} must be a boolean")
        if expected == "array" and not isinstance(value, list):
            errors.append(f"{label}: {key} must be an array")
        if "const" in rules and value != rules["const"]:
            errors.append(f"{label}: {key} must equal {rules['const']!r}")
        if "enum" in rules and value not in rules["enum"]:
            errors.append(f"{label}: {key} value {value!r} is not in {rules['enum']}")
        if (
            rules.get("type") == "array"
            and isinstance(value, list)
            and rules.get("uniqueItems")
            and len(value) != len(set(value))
        ):
            errors.append(f"{label}: {key} items must be unique")
        if key == "acceptance_gates" and isinstance(value, list):
            gate_schema = schema["$defs"]["gate"]
            for index, gate in enumerate(value):
                if not isinstance(gate, dict):
                    errors.append(f"{label}: acceptance_gates[{index}] must be an object")
                    continue
                gate_label = f"{label}.acceptance_gates[{index}]"
                errors.extend(_errors_for(gate, gate_schema, gate_label))
                evidence = gate.get("evidence")
                if isinstance(evidence, list):
                    errors.extend(_evidence_errors(evidence, gate_label))
    return errors


def _evidence_errors(evidence: list[Any], label: str) -> list[str]:
    errors: list[str] = []
    for index, item in enumerate(evidence):
        item_label = f"{label}.evidence[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{item_label}: must be an object")
            continue
        keys = set(item)
        if keys == {"path"}:
            path = item.get("path")
            if not isinstance(path, str) or not path:
                errors.append(f"{item_label}: path must be a nonempty string")
        elif keys == {"external_ref"}:
            ref = item.get("external_ref")
            if not isinstance(ref, str) or not ref:
                errors.append(f"{item_label}: external_ref must be a nonempty string")
        else:
            errors.append(f"{item_label}: must be {{path}} or {{external_ref}}")
    return errors


def validate(root: Path = ROOT) -> list[str]:
    schema = json.loads((root / "schemas/implementation-work-package.schema.json").read_text())
    errors: list[str] = []
    packages = sorted((root / "docs/implementation/work-packages").glob("*.json"))
    if not packages:
        return ["no work-package JSON files found"]
    for path in packages:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}: invalid JSON ({exc})")
            continue
        if not isinstance(payload, dict):
            errors.append(f"{path.name}: work package must be an object")
            continue
        errors.extend(_errors_for(payload, schema, path.name))
    return errors


def main() -> int:
    errors = validate()
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("JSON Schema validation: every work package matches the committed schema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

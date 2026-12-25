#!/usr/bin/env python3
"""Validate a runtime result draft against the case's actual output_contract.

Standard library only. This script never invents missing fields or artifact paths.
The agent must first write a complete draft using the current case's values.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


class ContractError(ValueError):
    pass


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def find_contract(case: dict[str, Any]) -> Any:
    if "output_contract" in case:
        return case["output_contract"]
    for key in ("output", "contract", "delivery"):
        value = case.get(key)
        if isinstance(value, dict) and "output_contract" in value:
            return value["output_contract"]
    raise ContractError("case.json has no discoverable output_contract; inspect it manually")


def type_matches(value: Any, expected: str) -> bool:
    return {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }.get(expected, True)


def is_field_spec_contract(schema: Any) -> bool:
    """Detect the organizer field-spec contract shape:
    {"figure": {"type": "path", "required": true, "value": "figure.png"}, ...}
    as opposed to a JSON-Schema object (which has properties/items/required
    lists or a scalar "type" at the top level)."""
    if not isinstance(schema, dict) or not schema:
        return False
    if any(key in schema for key in ("properties", "items", "fields", "enum", "const", "required", "minItems")):
        return False
    top_type = schema.get("type")
    if isinstance(top_type, (str, list)):
        return False
    specs = 0
    for value in schema.values():
        if not isinstance(value, dict) or not isinstance(value.get("type"), str):
            return False
        specs += 1
    return specs > 0


def validate_field_specs(value: Any, schema: dict[str, Any], trail: str, errors: list[str]) -> None:
    """Validate a result draft against organizer field-spec entries."""
    if not isinstance(value, dict):
        errors.append(f"{trail}: expected object with contract fields")
        return
    for field, spec in schema.items():
        required = spec.get("required") is True
        present = field in value and value[field] is not None
        if required and not present:
            errors.append(f"{trail}: missing required field {field!r}")
            continue
        if not present:
            continue
        field_value = value[field]
        expected = spec.get("type")
        if expected == "path":
            if not isinstance(field_value, str) or not field_value.strip():
                errors.append(f"{trail}.{field}: expected a nonempty path string")
        elif isinstance(expected, str) and expected in {
            "object", "array", "string", "number", "integer", "boolean", "null",
        } and not type_matches(field_value, expected):
            errors.append(f"{trail}.{field}: expected {expected}, got {type(field_value).__name__}")


def validate_schema(value: Any, schema: Any, trail: str, errors: list[str]) -> None:
    if schema is None or schema is True:
        return
    if schema is False:
        errors.append(f"{trail}: schema forbids this value")
        return
    if is_field_spec_contract(schema):
        validate_field_specs(value, schema, trail, errors)
        return
    if isinstance(schema, list):
        for index, item in enumerate(schema):
            if not isinstance(item, str):
                errors.append(f"{trail}: unsupported non-string contract item at index {index}")
            elif not isinstance(value, dict) or item not in value:
                errors.append(f"{trail}: missing required field {item!r}")
        return
    if not isinstance(schema, dict):
        errors.append(f"{trail}: unsupported contract schema {type(schema).__name__}")
        return

    # Accept a simple {"required": [...], "fields": {...}} contract as well
    # as the JSON-Schema subset used by Harbor cases.
    properties = schema.get("properties", schema.get("fields"))
    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        if not any(type_matches(value, item) for item in expected_type):
            errors.append(f"{trail}: expected one of {expected_type}, got {type(value).__name__}")
            return
    elif isinstance(expected_type, str) and not type_matches(value, expected_type):
        errors.append(f"{trail}: expected {expected_type}, got {type(value).__name__}")
        return

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{trail}: value is not in enum {schema['enum']!r}")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{trail}: expected const {schema['const']!r}")

    if isinstance(value, dict):
        required = schema.get("required", schema.get("required_fields", []))
        if isinstance(required, dict):
            required = [key for key, needed in required.items() if needed]
        if isinstance(required, list):
            for key in required:
                if not isinstance(key, str):
                    errors.append(f"{trail}: non-string required field {key!r}")
                elif key not in value or value[key] is None:
                    errors.append(f"{trail}: missing required field {key!r}")
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key in value:
                    validate_schema(value[key], child_schema, f"{trail}.{key}", errors)
    elif isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append(f"{trail}: expected at least {schema['minItems']} items")
        if "items" in schema:
            for index, item in enumerate(value):
                validate_schema(item, schema["items"], f"{trail}[{index}]", errors)


def looks_like_artifact_key(key: str) -> bool:
    lowered = key.lower()
    return (
        lowered in {"svg", "png", "preview", "figure", "image", "audit", "label_audit",
                    "labels_check", "asset_map", "style_config", "config", "file", "path",
                    "figures", "images", "previews", "files", "outputs"}
        or lowered.endswith(("_path", "_file", "_svg", "_png", "_preview", "_config",
                             "_audit", "_map", "_check"))
        or lowered.endswith(("_paths", "_files"))
    )


def artifact_path(raw: str, output_root: Path) -> Path:
    normalized = raw.replace("\\", "/")
    if normalized.startswith("/app/output/"):
        return output_root / normalized[len("/app/output/"):]
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else output_root / candidate


def check_artifacts(value: Any, output_root: Path, errors: list[str], trail: str = "result") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_trail = f"{trail}.{key}"
            if looks_like_artifact_key(key):
                children = child if isinstance(child, list) else [child]
                for item in children:
                    if isinstance(item, (dict, list)):
                        continue  # Nested artifact objects are checked recursively below.
                    if not isinstance(item, str) or not item.strip():
                        errors.append(f"{child_trail}: artifact entry must be a nonempty path string")
                        continue
                    path = artifact_path(item, output_root)
                    if not path.is_file() or path.stat().st_size == 0:
                        errors.append(f"{child_trail}: missing or empty artifact {item!r}")
            if isinstance(child, (dict, list)):
                check_artifacts(child, output_root, errors, child_trail)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                check_artifacts(child, output_root, errors, f"{trail}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True, help="Runtime /input/case.json")
    parser.add_argument("--draft", type=Path, required=True, help="Agent-written result draft")
    parser.add_argument("--output", type=Path, required=True, help="Final /app/output/result.json")
    parser.add_argument("--output-root", type=Path, required=True, help="Runtime /app/output")
    parser.add_argument("--check-artifacts", action="store_true")
    args = parser.parse_args()

    case = load_json(args.case)
    draft = load_json(args.draft)
    errors: list[str] = []
    if not isinstance(case, dict) or not isinstance(draft, dict):
        raise ContractError("case and result draft must be JSON objects")
    if "case_id" not in draft or not isinstance(draft["case_id"], str) or not draft["case_id"]:
        errors.append("result.case_id: required nonempty string")
    source_case_id = case.get("case_id", case.get("id"))
    if source_case_id is not None and draft.get("case_id") != source_case_id:
        errors.append(f"result.case_id: {draft.get('case_id')!r} does not match case {source_case_id!r}")

    contract = find_contract(case)
    validate_schema(draft, contract, "result", errors)
    if args.check_artifacts:
        check_artifacts(draft, args.output_root, errors)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(draft, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, args.output)
    print(f"PASS: wrote {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ContractError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(2)

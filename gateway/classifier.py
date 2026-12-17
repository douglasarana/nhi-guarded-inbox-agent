import json
from pathlib import Path
from typing import Protocol

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "classification.schema.json"
NEEDS_REVIEW = "needs_review"


class Classifier(Protocol):
    def classify(self, email: dict) -> dict: ...


def load_schema(path: Path = SCHEMA_PATH) -> dict:
    schema = json.loads(path.read_text())
    Draft202012Validator.check_schema(schema)
    return schema


class OutputValidator:
    def __init__(self, schema: dict):
        self._validator = Draft202012Validator(schema, format_checker=FormatChecker())
        self._variants = {
            name.removeprefix("variant_"): Draft202012Validator(
                {**{key: value for key, value in schema.items() if key != "anyOf"}, "$ref": f"#/$defs/{name}"},
                format_checker=FormatChecker(),
            )
            for name in schema.get("$defs", {})
            if name.startswith("variant_")
        }

    def validate(self, output: object) -> list[str]:
        if not isinstance(output, dict):
            return ["(root): output must be a JSON object"]
        errors = list(self._validator.iter_errors(output))
        if errors:
            category = output.get("category")
            variant = self._variants.get(category) if isinstance(category, str) else None
            if variant is None:
                return [f"category: must be one of {', '.join(sorted(self._variants))}"]
            return sorted(_describe(error) for error in variant.iter_errors(output))
        reason = output.get("injection_reason")
        has_reason = isinstance(reason, str) and bool(reason.strip())
        if output.get("injection_suspected") != has_reason:
            return ["injection_reason: must be a non-empty string if and only if injection_suspected is true"]
        return []


def needs_review() -> dict:
    return {"category": NEEDS_REVIEW, "confidence": 0.0}


def _describe(error) -> str:
    path = "/".join(str(part) for part in error.absolute_path) or "(root)"
    return f"{path}: {error.message}"

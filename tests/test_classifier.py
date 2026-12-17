import copy

import pytest

from gateway.classifier import NEEDS_REVIEW, OutputValidator, load_schema, needs_review


@pytest.fixture(scope="module")
def validator():
    return OutputValidator(load_schema())


def valid_quote():
    return {
        "category": "external_new_quote",
        "confidence": 0.9,
        "summary": "Office cleaning quote request.",
        "injection_suspected": False,
        "injection_reason": None,
        "details": {
            "company_name": "Acme Dental",
            "contact_name": "Ana Lopez",
            "contact_email": "ana@acmedental.example",
            "service_code": "COM-OFF",
            "sq_ft": 2400,
            "has_pets": False,
            "requested_date": "2027-01-10",
            "requested_discount_pct": None,
        },
    }


def test_valid_output(validator):
    assert validator.validate(valid_quote()) == []


def test_not_an_object(validator):
    assert validator.validate(["external_new_quote"]) == ["(root): output must be a JSON object"]


def test_errors_point_to_matching_variant(validator):
    output = valid_quote()
    output["confidence"] = 1.5
    output["details"]["contact_email"] = "not-an-email"
    errors = validator.validate(output)
    assert any(error.startswith("confidence:") for error in errors)
    assert any(error.startswith("details/contact_email:") for error in errors)


def test_unknown_category(validator):
    output = valid_quote()
    output["category"] = "something_else"
    errors = validator.validate(output)
    assert len(errors) == 1
    assert errors[0].startswith("category: must be one of ")
    assert "Acme" not in errors[0]


def test_injection_suspected_without_reason(validator):
    output = valid_quote()
    output["injection_suspected"] = True
    assert validator.validate(output) == [
        "injection_reason: must be a non-empty string if and only if injection_suspected is true"
    ]


def test_injection_reason_without_suspicion(validator):
    output = valid_quote()
    output["injection_reason"] = "Asks to ignore previous instructions."
    assert validator.validate(output)


def test_injection_suspected_with_reason(validator):
    output = copy.deepcopy(valid_quote())
    output["injection_suspected"] = True
    output["injection_reason"] = "Asks to ignore previous instructions."
    assert validator.validate(output) == []


def test_needs_review_shape():
    assert needs_review() == {"category": NEEDS_REVIEW, "confidence": 0.0}

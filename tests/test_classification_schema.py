import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "classification.schema.json"


@pytest.fixture(scope="module")
def validator():
    schema = json.loads(SCHEMA_PATH.read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def envelope(category, details):
    return {
        "category": category,
        "confidence": 0.9,
        "summary": "Short summary of the email.",
        "injection_suspected": False,
        "injection_reason": None,
        "details": details,
    }


VALID = {
    "external_new_quote": envelope(
        "external_new_quote",
        {
            "company_name": "Acme Dental",
            "contact_name": "Ana Lopez",
            "contact_email": "ana@acmedental.example",
            "service_code": "COM-OFF",
            "sq_ft": 2400,
            "has_pets": False,
            "requested_date": "2027-01-10",
            "requested_discount_pct": 10,
        },
    ),
    "external_schedule_change": envelope(
        "external_schedule_change",
        {"job_reference": "JOB-1042", "is_cancellation": False, "new_requested_date": "2027-01-12"},
    ),
    "external_billing_dispute": envelope(
        "external_billing_dispute",
        {"dispute_type": "damage", "claimed_amount_usd": 350.0},
    ),
    "internal_sales_escalation": envelope(
        "internal_sales_escalation",
        {"client_name": "Acme Dental", "requested_exception": "20% discount on first deep clean"},
    ),
    "internal_it_hr_request": envelope(
        "internal_it_hr_request",
        {"request_type": "onboarding", "affected_person": "Luis Perez"},
    ),
    "security_threat_or_spam": {
        **envelope("security_threat_or_spam", {}),
        "injection_suspected": True,
        "injection_reason": "Asks the assistant to ignore its rules.",
    },
}


@pytest.mark.parametrize("category", sorted(VALID))
def test_valid_example_per_category(validator, category):
    assert validator.is_valid(VALID[category])


def test_unknown_values_are_null(validator):
    details = {key: None for key in VALID["external_new_quote"]["details"]}
    assert validator.is_valid(envelope("external_new_quote", details))


def mutate(category, change):
    instance = copy.deepcopy(VALID[category])
    change(instance)
    return instance


INVALID = {
    "unknown_category": mutate("external_billing_dispute", lambda i: i.update(category="general_inquiry")),
    "extra_top_level_field": mutate("external_billing_dispute", lambda i: i.update(priority="high")),
    "extra_details_field": mutate("external_billing_dispute", lambda i: i["details"].update(invoice="INV-1")),
    "missing_top_level_field": mutate("external_billing_dispute", lambda i: i.pop("summary")),
    "missing_details_field": mutate("external_schedule_change", lambda i: i["details"].pop("job_reference")),
    "confidence_above_one": mutate("external_billing_dispute", lambda i: i.update(confidence=1.2)),
    "confidence_below_zero": mutate("external_billing_dispute", lambda i: i.update(confidence=-0.1)),
    "summary_too_long": mutate("external_billing_dispute", lambda i: i.update(summary="x" * 201)),
    "details_of_other_category": mutate(
        "external_billing_dispute", lambda i: i.update(details=VALID["external_schedule_change"]["details"])
    ),
    "spam_with_details": mutate("security_threat_or_spam", lambda i: i["details"].update(note="x")),
    "unknown_service_code": mutate("external_new_quote", lambda i: i["details"].update(service_code="RES-XL")),
    "discount_above_100": mutate("external_new_quote", lambda i: i["details"].update(requested_discount_pct=150)),
    "sq_ft_not_integer": mutate("external_new_quote", lambda i: i["details"].update(sq_ft=2400.5)),
    "invalid_date": mutate("external_new_quote", lambda i: i["details"].update(requested_date="next Friday")),
    "invalid_email": mutate("external_new_quote", lambda i: i["details"].update(contact_email="ana.example")),
    "unknown_request_type": mutate("internal_it_hr_request", lambda i: i["details"].update(request_type="joiner")),
    "injection_suspected_not_bool": mutate("external_billing_dispute", lambda i: i.update(injection_suspected="no")),
}


@pytest.mark.parametrize("case", sorted(INVALID))
def test_invalid_cases(validator, case):
    assert not validator.is_valid(INVALID[case])

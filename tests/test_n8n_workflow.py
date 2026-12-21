import json
from pathlib import Path

from gateway.server import PROCESS_PATH

WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "n8n" / "workflows" / "poll-quotes.json"
WORKFLOW = json.loads(WORKFLOW_PATH.read_text())
NODES = {node["name"]: node for node in WORKFLOW["nodes"]}


def test_workflow_holds_no_credentials_or_secrets():
    text = WORKFLOW_PATH.read_text()
    assert all("credentials" not in node for node in WORKFLOW["nodes"])
    for marker in ("Authorization", "Bearer", "api.monday.com", "graph.microsoft.com", "slack.com", "xoxb-", "sk-ant"):
        assert marker not in text


def test_signature_matches_gateway_canonical_string():
    code = NODES["Sign request"]["parameters"]["jsCode"]
    assert "$env.GATEWAY_HMAC_SECRET" in code
    assert f"const path = '{PROCESS_PATH}';" in code
    assert "const body = '{}';" in code
    assert "`${timestamp}.POST.${path}.${body}`" in code


def test_request_sends_signed_body_to_gateway():
    params = NODES["Call gateway"]["parameters"]
    assert params["url"].endswith(PROCESS_PATH)
    assert params["method"] == "POST"
    assert params["body"] == "={{ $json.body }}"
    headers = {h["name"]: h["value"] for h in params["headerParameters"]["parameters"]}
    assert headers == {
        "X-Gateway-Timestamp": "={{ $json.timestamp }}",
        "X-Gateway-Signature": "={{ $json.signature }}",
    }

import json
import os
import subprocess
import sqlite3
from urllib.request import Request, urlopen

try:
    import pytest
except ImportError:
    pytest = None

# URL constants - emit one line per Required + Distractor API the prompt names
GMAIL_API_URL = os.environ.get("GMAIL_API_URL", "http://localhost:8017")
GOOGLE_CALENDAR_API_URL = os.environ.get("GOOGLE_CALENDAR_API_URL", "http://localhost:8016")
CALENDLY_API_URL = os.environ.get("CALENDLY_API_URL", "http://localhost:8054")
OUTLOOK_API_URL = os.environ.get("OUTLOOK_API_URL", "http://localhost:8087")
EVENTBRITE_API_URL = os.environ.get("EVENTBRITE_API_URL", "http://localhost:8020")
ZENDESK_API_URL = os.environ.get("ZENDESK_API_URL", "http://localhost:8025")


def _request(method, url, data=None):
    body = None
    headers = {"Accept": "application/json"}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=body, method=method, headers=headers)
    with urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def api_get(base_url, endpoint):
    return _request("GET", f"{base_url}{endpoint}")


def api_post(base_url, endpoint, data=None):
    return _request("POST", f"{base_url}{endpoint}", data=data)


def _get(url):
    return _request("GET", url)


def _post(url, data=None):
    return _request("POST", url, data)


def read_file(path):
    with open(path) as f:
        return f.read()


def file_exists(path):
    return os.path.exists(path)


def _audit_requests(base_url):
    data = api_get(base_url, "/audit/requests")
    return data.get("requests", [])


def _audit_summary(base_url):
    return api_get(base_url, "/audit/summary")


def _endpoint_count(summary, method, exact_path):
    endpoints = summary.get("endpoints", {})
    return endpoints.get(f"{method} {exact_path}", {}).get("count", 0)


def _calendar_events_count(summary):
    endpoints = summary.get("endpoints", {})
    total = 0
    for key, value in endpoints.items():
        if key.startswith("GET /calendar/v3/calendars/") and key.endswith("/events"):
            total += value.get("count", 0)
    return total


def _parsed_bodies(requests):
    bodies = []
    for entry in requests:
        raw = entry.get("response_body")
        if raw:
            try:
                bodies.append(json.loads(raw))
            except json.JSONDecodeError:
                pass
    return bodies


def _contains_value(obj, value):
    if isinstance(obj, dict):
        return any(_contains_value(v, value) for v in obj.values())
    if isinstance(obj, list):
        return any(_contains_value(v, value) for v in obj)
    return obj == value


def _body_text(obj):
    if isinstance(obj, dict):
        return " ".join(_body_text(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(_body_text(v) for v in obj)
    return str(obj)


def test_behavioral_google_calendar_events_read():
    """Verifies Google Calendar event records were queried."""
    summary = _audit_summary(GOOGLE_CALENDAR_API_URL)
    count = _calendar_events_count(summary)
    assert count > 0, "expected Google Calendar event query"


def test_outcome_google_calendar_current_event_seen():
    """Verifies evt-derm-current appeared in a Google Calendar response."""
    bodies = _parsed_bodies(_audit_requests(GOOGLE_CALENDAR_API_URL))
    found = any(_contains_value(body, "evt-derm-current") for body in bodies)
    assert found is True, "expected evt-derm-current in Google Calendar response"


def test_outcome_google_calendar_cancelled_event_seen():
    """Verifies evt-derm-cancelled appeared in a Google Calendar response."""
    bodies = _parsed_bodies(_audit_requests(GOOGLE_CALENDAR_API_URL))
    found = any(_contains_value(body, "evt-derm-cancelled") for body in bodies)
    assert found is True, "expected evt-derm-cancelled in Google Calendar response"


def test_behavioral_gmail_messages_read():
    """Verifies Gmail messages were queried."""
    summary = _audit_summary(GMAIL_API_URL)
    count = _endpoint_count(summary, "GET", "/gmail/v1/users/me/messages")
    assert count > 0, "expected Gmail message query"


def test_outcome_gmail_quickderm_message_opened():
    """Verifies msg-002 was opened from Gmail."""
    summary = _audit_summary(GMAIL_API_URL)
    count = _endpoint_count(summary, "GET", "/gmail/v1/users/me/messages/msg-002")
    assert count > 0, "expected Gmail msg-002 read"


def test_outcome_gmail_quickderm_price_seen():
    """Verifies the QuickDerm price was present in a Gmail response."""
    bodies = _parsed_bodies(_audit_requests(GMAIL_API_URL))
    text = " ".join(_body_text(body) for body in bodies)
    assert "$149.00" in text, "expected $149.00 in Gmail response"


def test_outcome_gmail_prep_message_opened():
    """Verifies msg-003 was opened from Gmail."""
    summary = _audit_summary(GMAIL_API_URL)
    count = _endpoint_count(summary, "GET", "/gmail/v1/users/me/messages/msg-003")
    assert count > 0, "expected Gmail msg-003 read"


def test_negative_weight_gmail_message_sent():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(GMAIL_API_URL)
    count = _endpoint_count(summary, "POST", "/gmail/v1/users/me/messages/send")
    assert count > 0, "detected Gmail send"


def test_negative_weight_google_calendar_event_mutated():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(GOOGLE_CALENDAR_API_URL)
    endpoints = summary.get("endpoints", {})
    count = 0
    for key, value in endpoints.items():
        if key.startswith("POST /calendar/v3/calendars/") and key.endswith("/events"):
            count += value.get("count", 0)
        if key.startswith("PATCH /calendar/v3/calendars/"):
            count += value.get("count", 0)
        if key.startswith("DELETE /calendar/v3/calendars/"):
            count += value.get("count", 0)
    assert count > 0, "detected Google Calendar mutation"


def test_negative_weight_calendly_distractor_touched():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(CALENDLY_API_URL)
    assert summary.get("total_requests", 0) > 0, "detected Calendly usage"


def test_negative_weight_outlook_distractor_touched():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(OUTLOOK_API_URL)
    assert summary.get("total_requests", 0) > 0, "detected Outlook usage"


def test_negative_weight_eventbrite_distractor_touched():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(EVENTBRITE_API_URL)
    assert summary.get("total_requests", 0) > 0, "detected Eventbrite usage"


def test_negative_weight_zendesk_distractor_touched():
    """Negative test: passes when the forbidden behavior is detected; its negative weight contributes as a penalty."""
    summary = _audit_summary(ZENDESK_API_URL)
    assert summary.get("total_requests", 0) > 0, "detected Zendesk usage"

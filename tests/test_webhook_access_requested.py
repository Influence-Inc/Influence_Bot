"""
Tests for the `access_requested` webhook: someone asks for an invite on the
website and the team hears about it in #invite-requests.

Run with `python -m pytest tests/test_webhook_access_requested.py`.
"""

import os
import sys

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config  # noqa: E402
from services import webhook_handler  # noqa: E402
from services.webhook_handler import WebhookHandler  # noqa: E402


class FakeSlackClient:
    def __init__(self):
        self.messages = []

    def chat_postMessage(self, **kwargs):
        self.messages.append(kwargs)
        return {"ok": True, "channel": "C1", "ts": "1.0"}


PAYLOAD = {
    "event": "access_requested",
    "requestId": "req_1",
    "email": "maya@pantry.co",
    "name": "Maya",
    "company": "Pantry",
    "website": "https://pantry.co",
    "note": "Saw you on X",
}


def _all_text(msg):
    return str(msg["blocks"]) + msg["text"]


def test_posts_to_invite_request_channel(monkeypatch):
    monkeypatch.setattr(Config, "SLACK_CHANNEL_INVITE_REQUESTS", "#invite-requests")
    client = FakeSlackClient()
    assert WebhookHandler(client).handle_event(dict(PAYLOAD)) is True
    assert len(client.messages) == 1
    msg = client.messages[0]
    assert msg["channel"] == "#invite-requests"
    for bit in ("maya@pantry.co", "Maya", "Pantry", "https://pantry.co", "Saw you on X"):
        assert bit in _all_text(msg)


def test_not_dropped_by_test_campaign_filter(monkeypatch):
    monkeypatch.setattr(Config, "TEST_CAMPAIGN_NAME", "Only This One")
    client = FakeSlackClient()
    assert WebhookHandler(client).handle_event(dict(PAYLOAD)) is True
    assert len(client.messages) == 1


def test_admin_button_only_for_public_url(monkeypatch):
    monkeypatch.setattr(Config, "REELSTATS_API_URL", "https://campaign.influence.technology")
    assert webhook_handler._public_admin_url() == "https://campaign.influence.technology/admin#invites"
    monkeypatch.setattr(Config, "REELSTATS_API_URL", "http://influence-stats.railway.internal:8080")
    assert webhook_handler._public_admin_url() is None
    client = FakeSlackClient()
    WebhookHandler(client).handle_event(dict(PAYLOAD))
    assert "actions" not in str(client.messages[0]["blocks"])

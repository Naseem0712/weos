from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from WEOS.api.main import app
from WEOS.db.models import Base, DurableRecord
from WEOS.factory import first_quote_onboarding as guide
from WEOS.factory import platform_vendor_activity as activity

OWNER = "36AAAAA0000A1Z5"
VENDOR = "CLW" + "A" * 32
SECOND = "CLW" + "B" * 32
EMAIL = "dummy@example.test"
NOW = datetime.now(timezone.utc)

@pytest.fixture
def scope(tmp_path):
    eng = create_engine("sqlite:///" + str(tmp_path / "guide.db"))
    Base.metadata.create_all(eng)
    ms = sessionmaker(bind=eng)

    @contextmanager
    def session_scope():
        with ms.begin() as session:
            yield session

    with patch("WEOS.db.engine.session_scope", session_scope), \
         patch("WEOS.db.durable_store.session_scope", session_scope), \
         patch("WEOS.db.engine.init_db", return_value={"ok": True}), \
         patch("WEOS.db.durable_store.init_db", return_value={"ok": True}), \
         patch("WEOS.factory.platform_usage.owner_gst", return_value=OWNER):
        yield session_scope
    eng.dispose()


def test_list_cohorts_and_automatic_removal(scope):
    rows = [(VENDOR, EMAIL), (SECOND, "old@example.test")]
    with scope() as s:
        s.add(DurableRecord(key="project:old", kind="project_archived", payload={
            "companyGst": SECOND, "lines": [{"qty": 1}], "updatedAt": (NOW-guide.WAIT).isoformat()}))
        s.add(DurableRecord(key="project:draft", kind="project", payload={
            "companyGst": VENDOR, "lines": [], "updatedAt": NOW.isoformat()}))
    cohort = guide.eligibility(rows, now=NOW)
    assert cohort[VENDOR]["kind"] == "new" and not cohort[VENDOR]["hasQuote"]
    assert cohort[SECOND]["kind"] == "inactive" and cohort[SECOND]["hasQuote"]
    activity.record(VENDOR, "login", now=NOW)
    assert guide.eligibility(rows, now=NOW)[VENDOR]["kind"] == "new"
    activity.record(VENDOR, "interaction", now=NOW)
    activity.record(SECOND, "interaction", now=NOW)
    assert guide.eligibility(rows, now=NOW) == {}
    assert all(r["kind"] == "inactive" for r in guide.eligibility(rows, now=NOW+guide.WAIT).values())


def test_send_cooldown_persists_and_shares_email(scope):
    guide.reserve(OWNER, VENDOR, EMAIL, now=NOW)
    with pytest.raises(ValueError, match="seven"):
        guide.reserve(OWNER, SECOND, EMAIL.upper(), now=NOW+guide.WAIT-timedelta(seconds=1))
    status = guide.eligibility([(VENDOR, EMAIL)], now=NOW)[VENDOR]
    assert status["status"] == "pending" and status["lastSentAt"] is None and not status["canSend"]
    guide.finish(EMAIL, True)
    status = guide.eligibility([(VENDOR, EMAIL)], now=NOW)[VENDOR]
    assert status["status"] == "sent" and status["lastSentAt"]
    guide.reserve(OWNER, SECOND, EMAIL, now=NOW+guide.WAIT+timedelta(seconds=1))
    guide.finish(EMAIL, False)
    status = guide.eligibility([(VENDOR, EMAIL)], now=NOW+guide.WAIT+timedelta(seconds=1))[VENDOR]
    assert status["status"] == "unconfirmed" and not status["canSend"]


def test_api_single_send_and_scope(scope):
    client = TestClient(app)
    preview = "/api/platform/vendor-guide"
    send = preview + "/send"
    doc = {"email": EMAIL, "gstNo": VENDOR, "companyName": "Sample Workshop"}
    form = {"workspaceId": VENDOR, "reviewedRecipient": guide.mail_key(EMAIL)[len(guide.PREFIX):],
            "ownerPin": "dummy-owner-credential", "hasQuote": False}
    def headers(session):
        return {"X-WEOS-Session": session, "Origin": "http://testserver"}
    with patch("WEOS.factory.company_store.gst_for_session_token", side_effect={"owner": OWNER, "vendor": VENDOR}.get), \
         patch("WEOS.factory.company_store.verify_login_pin", return_value=True), \
         patch("WEOS.factory.company_store.load_company_by_gst", return_value=doc), \
         patch("WEOS.factory.company_mail.no_reply_configured", return_value=True) as configured, \
         patch("WEOS.factory.company_mail.send_email", return_value=True) as mail, \
         patch("WEOS.factory.first_quote_onboarding.guide_bytes", return_value=b"%PDF-dummy"):
        assert client.get(preview, params={"workspaceId": VENDOR}).status_code == 404
        assert client.get(preview, params={"workspaceId": VENDOR}, headers=headers("vendor")).status_code == 404
        assert client.post(send, headers=headers("vendor"), json=form).status_code == 404
        assert client.post(send, headers={**headers("owner"), "Origin": "https://example.test"}, json=form).status_code == 403
        draft = client.get(preview, params={"workspaceId": VENDOR}, headers=headers("owner")).json()
        assert draft["subject"] == guide.SUBJECT and draft["body"].startswith("Hi Sample Workshop,")
        form["reviewedRecipient"] = draft["reviewedRecipient"]
        assert client.post(send, headers=headers("owner"), json={**form,"reviewedRecipient":"0"*64}).status_code == 409
        configured.return_value = False
        assert client.post(send, headers=headers("owner"), json=form).status_code == 503
        mail.assert_not_called()
        configured.return_value = True
        assert client.post(send, headers=headers("owner"), json=form).status_code == 200
        assert client.post(send, headers=headers("owner"), json=form).status_code == 409
        mail.assert_called_once_with(EMAIL, guide.SUBJECT, draft["body"], purpose="vendor-first-quote-guide",
                                     attachment=(guide.GUIDE_NAME, b"%PDF-dummy"))


def test_mail_has_working_markup_and_requires_no_reply_sender():
    from WEOS.factory import company_mail

    _, message = guide.copy_for(False, {"companyName": "<Sample> & Co"})
    html = company_mail._mail_html(guide.SUBJECT, message)
    assert "Hi &lt;Sample&gt; &amp; Co," in html
    assert 'href="https://weos.allukraft.com/cutlist/guide">How to use CutList</a>' in html
    with patch.object(company_mail, "_transport", return_value="resend"), \
         patch.object(company_mail, "_resend_config", return_value=("test-key", "CutList <no-reply@example.test>")):
        assert company_mail.no_reply_configured()
    with patch.object(company_mail, "_transport", return_value="resend"), \
         patch.object(company_mail, "_resend_config", return_value=("test-key", "CutList <hello@example.test>")):
        assert not company_mail.no_reply_configured()

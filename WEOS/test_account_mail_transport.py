import json
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.error import URLError

from WEOS.factory import company_mail


class TestAccountMail(unittest.TestCase):
    @patch.dict("os.environ", {
        "WEOS_MAIL_TRANSPORT": "resend", "RESEND_API_KEY": "fake-test-key",
        "RESEND_FROM_EMAIL": "Accounts <accounts@example.test>",
    }, clear=True)
    def test_https_request_and_failure(self):
        with patch.object(company_mail, "_unavailable_until", 0), patch.object(
            company_mail, "urlopen", return_value=BytesIO(b'{"id":"fake-email-id"}'),
        ) as http, patch.object(company_mail.smtplib, "SMTP") as smtp:
            self.assertTrue(company_mail.send_pin_reset_email(
                to_email="owner@example.test", company_name="Test Workshop",
                reset_url="https://cutlist.example.test/pin-reset?token=fake",
            ))
            request = http.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.resend.com/emails")
            self.assertEqual(request.get_header("Authorization"), "Bearer fake-test-key")
            self.assertEqual(json.loads(request.data)["to"], ["owner@example.test"])
            smtp.assert_not_called()
            http.side_effect = URLError("test unavailable")
            self.assertFalse(company_mail.send_email("owner@example.test", "Notice", "PIN changed"))
            self.assertFalse(company_mail.mail_configured())

    @patch.dict("os.environ", {"WEOS_MAIL_TRANSPORT": "resend"}, clear=True)
    def test_missing_resend_key_is_not_configured(self):
        self.assertFalse(company_mail.mail_configured())
        self.assertFalse(company_mail.send_email("owner@example.test", "Notice", "PIN changed"))

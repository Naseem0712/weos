"""Check CutList transaction mail MIME without sending live email."""
import json
from io import BytesIO
from unittest.mock import patch

from WEOS.factory import company_mail as mail


def run():
    captured = []
    def resend(req, **kwargs):
        captured.append(json.loads(req.data))
        return BytesIO(b'{"id":"mock-send"}')

    with patch.object(mail,"_resend_config",return_value=("mock","no-reply@example.test")), \
         patch.object(mail,"urlopen",side_effect=resend):
        assert mail._send_resend("demo@example.test","Payment reminder","Test",purpose="dummy")
        assert mail._send_resend("demo@example.test","Report","Test",purpose="dummy",
                attachment=("quote.pdf",b"sample"),media=(("job.jpg",b"photo","image/jpeg"),))
    normal, with_files = captured
    for msg in captured:
        assert msg["html"].count("<img ") == 1
        assert "https://weos.allukraft.com/static/cutlist-icon-192.png" in msg["html"]
        assert "cid:" not in msg["html"]
    assert "attachments" not in normal
    assert [part["filename"] for part in with_files["attachments"]] == ["quote.pdf","job.jpg"]

    settings={"HOST":"smtp.example.test","USER":"test@example.test","PASS":"not-real","PORT":"587"}
    with patch.object(mail,"_transport",return_value="smtp"), \
         patch.object(mail,"smtp_value",side_effect=lambda k:settings.get(k,"")), \
         patch.object(mail.smtplib,"SMTP") as smtp:
        assert mail.send_email("demo@example.test","Payment reminder","Test",purpose="dummy",
                               attachment=("quote.pdf",b"sample"))
    message=smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
    assert "https://weos.allukraft.com/static/cutlist-icon-192.png" in message.get_body(("html",)).get_content()
    assert [p.get_filename() for p in message.iter_attachments()] == ["quote.pdf"]
    print("PASS: one header logo; no attached logo in Resend or SMTP; genuine files preserved.")


if __name__ == "__main__":
    run()

import ssl
import time

import pytest

import hub_web.mailer as mailer

CLEAN = {"nom": "Alice", "email": "alice@example.org", "message": "Bonjour !"}
CFG = {
    "SMTP_HOST": "smtp.test",
    "SMTP_PORT": 587,
    "SMTP_USERNAME": "bot@orange.fr",
    "SMTP_PASSWORD": "secret",
    "SMTP_FROM": "",
    "SMTP_USE_TLS": 1,
    "CONTACT_TO_EMAIL": "dr05@orange.fr",
}


class FakeSMTP:
    instances = []
    fail = False

    def __init__(self, host, port, timeout=None):
        if FakeSMTP.fail:
            raise OSError("connexion refusée")
        self.host, self.port, self.timeout = host, port, timeout
        self.tls_context = None
        self.logged = None
        self.messages = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls_context = context

    def login(self, user, password):
        self.logged = (user, password)

    def send_message(self, msg):
        if FakeSMTP.fail:
            raise OSError("envoi impossible")
        self.messages.append(msg)


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.fail = False
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    return FakeSMTP


def test_is_configured():
    assert mailer.is_configured(CFG) is True
    assert mailer.is_configured({**CFG, "SMTP_PASSWORD": ""}) is False
    assert mailer.is_configured({**CFG, "SMTP_HOST": ""}) is False
    assert mailer.is_configured({**CFG, "CONTACT_TO_EMAIL": ""}) is False
    assert mailer.is_configured({**CFG, "SMTP_USERNAME": ""}) is False


def test_send_contact_email(smtp):
    assert mailer.send_contact_email(CFG, CLEAN) is True
    assert len(smtp.instances) == 1
    s = smtp.instances[0]
    assert (s.host, s.port, s.timeout) == ("smtp.test", 587, 5)
    assert s.tls_context is not None and s.tls_context.verify_mode == ssl.CERT_REQUIRED
    assert s.logged == ("bot@orange.fr", "secret")
    assert len(s.messages) == 1
    msg = s.messages[0]
    assert msg["From"] == "bot@orange.fr"
    assert msg["To"] == "dr05@orange.fr"
    assert msg["Reply-To"] == "alice@example.org"
    body = msg.get_content()
    assert "Alice" in body and "alice@example.org" in body and "Bonjour !" in body


def test_send_contact_email_uses_smtp_from(smtp):
    assert mailer.send_contact_email({**CFG, "SMTP_FROM": "site@example.org"}, CLEAN) is True
    msg = smtp.instances[0].messages[0]
    assert msg["From"] == "site@example.org"
    assert msg["Reply-To"] == "alice@example.org"


def test_subject_stays_on_one_line(smtp):
    clean = {**CLEAN, "nom": "Alice\r\nBcc: evil@example.org"}
    assert mailer.send_contact_email(CFG, clean) is True
    subject = smtp.instances[0].messages[0]["Subject"]
    assert "\n" not in subject and "\r" not in subject


def test_no_starttls_when_disabled(smtp):
    assert mailer.send_contact_email({**CFG, "SMTP_USE_TLS": 0}, CLEAN) is True
    assert smtp.instances[0].tls_context is None


def test_send_contact_email_uses_smtp_timeout(smtp):
    assert mailer.send_contact_email({**CFG, "SMTP_TIMEOUT": 7}, CLEAN) is True
    assert smtp.instances[0].timeout == 7


def test_send_contact_email_blocking_smtp_is_bounded(monkeypatch):
    class SlowSMTP:
        def __init__(self, host, port, timeout=None):
            time.sleep(3)

    monkeypatch.setattr(mailer.smtplib, "SMTP", SlowSMTP)
    start = time.monotonic()
    assert mailer.send_contact_email({**CFG, "SMTP_TIMEOUT": 0.2}, CLEAN) is False
    assert time.monotonic() - start < 1.5


def test_send_contact_email_connection_failure(smtp):
    smtp.fail = True
    assert mailer.send_contact_email(CFG, CLEAN) is False


def test_send_contact_email_send_failure(smtp, monkeypatch):
    def boom(self, msg):
        raise OSError("envoi impossible")

    monkeypatch.setattr(FakeSMTP, "send_message", boom)
    assert mailer.send_contact_email(CFG, CLEAN) is False

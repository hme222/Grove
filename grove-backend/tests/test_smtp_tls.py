"""Mail that carries login links is sent only over a connection that checks the server's certificate, and an account
password is never sent over an unencrypted one."""
import ssl

import pytest

import auth_flow


class FakeSMTP:
    log = []

    def __init__(self, host, port, timeout=None, context=None):
        self.kind, self.context = "plain", context
        FakeSMTP.log.append(("open", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        FakeSMTP.log.append(("starttls", context))
        self.context = context

    def login(self, user, password):
        FakeSMTP.log.append(("login", user))

    def send_message(self, msg):
        FakeSMTP.log.append(("send", msg["To"]))


class FakeSMTPSSL(FakeSMTP):
    def __init__(self, host, port, timeout=None, context=None):
        super().__init__(host, port, timeout, context)
        self.kind = "ssl"
        FakeSMTP.log.append(("ssl", context))


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    FakeSMTP.log = []
    monkeypatch.setattr(auth_flow.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(auth_flow.smtplib, "SMTP_SSL", FakeSMTPSSL)
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("EMAIL_SMTP_USER", "u")
    monkeypatch.setenv("EMAIL_SMTP_PASSWORD", "p")
    monkeypatch.delenv("EMAIL_SMTP_PORT", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    return FakeSMTP


def steps():
    return [entry[0] for entry in FakeSMTP.log]


@pytest.mark.parametrize("send", [auth_flow.send_confirmation_email, auth_flow.send_password_reset_email])
def test_starttls_checks_the_certificate(send):
    send("a@b.co", "https://x/y")
    start = next(e for e in FakeSMTP.log if e[0] == "starttls")
    assert isinstance(start[1], ssl.SSLContext)
    assert start[1].verify_mode == ssl.CERT_REQUIRED and start[1].check_hostname is True


@pytest.mark.parametrize("send", [auth_flow.send_confirmation_email, auth_flow.send_password_reset_email])
def test_port_465_uses_a_verified_tls_connection_from_the_start(send, monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_PORT", "465")
    send("a@b.co", "https://x/y")
    ssl_entry = next(e for e in FakeSMTP.log if e[0] == "ssl")
    assert ssl_entry[1].verify_mode == ssl.CERT_REQUIRED
    assert "starttls" not in steps() and "send" in steps()


@pytest.mark.parametrize("send", [auth_flow.send_confirmation_email, auth_flow.send_password_reset_email])
def test_the_password_is_never_sent_over_an_unencrypted_port_25(send, monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_PORT", "25")
    with pytest.raises(RuntimeError):
        send("a@b.co", "https://x/y")
    assert "login" not in steps() and "send" not in steps()


def test_port_25_without_a_login_is_refused_in_production_but_allowed_in_development(monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_PORT", "25")
    monkeypatch.delenv("EMAIL_SMTP_USER")
    monkeypatch.delenv("EMAIL_SMTP_PASSWORD")
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError):
        auth_flow.send_confirmation_email("a@b.co", "https://x/y")
    monkeypatch.delenv("APP_ENV")
    assert auth_flow.send_confirmation_email("a@b.co", "https://x/y") == "sent"

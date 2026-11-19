import smtplib
from email.message import EmailMessage

import pytest

import send_report


class _Fake:
    calls = []

    def __init__(self, fail_at=None):
        self.fail_at = fail_at

    def __call__(self, host, port, **kw):
        _Fake.calls.append(port)
        if self.fail_at == "connect":
            raise smtplib.SMTPServerDisconnected("closed")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, u, p):
        if self.fail_at == "login":
            raise smtplib.SMTPAuthenticationError(535, b"bad")

    def send_message(self, m):
        if self.fail_at == "send":
            raise smtplib.SMTPServerDisconnected("closed")


def _run(plain, ssl_):
    _Fake.calls = []
    send_report._deliver(EmailMessage(), "a", "b", smtp=plain, smtp_ssl=ssl_,
                         sleep=lambda s: None)


def test_falls_back_to_ssl_after_disconnect():
    _run(_Fake("connect"), _Fake())
    assert _Fake.calls == [587, 465]


def test_gives_up_after_all_attempts():
    with pytest.raises(smtplib.SMTPServerDisconnected):
        _run(_Fake("send"), _Fake("send"))
    assert _Fake.calls == [587, 465, 587]


def test_wrong_password_not_retried():
    with pytest.raises(smtplib.SMTPAuthenticationError):
        _run(_Fake("login"), _Fake())
    assert _Fake.calls == [587]

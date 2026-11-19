"""Email the report PDF via Gmail SMTP.

Secrets / config from environment (GitHub Actions secrets):
  GMAIL_APP_PASSWORD  - a Gmail app password for the sending account (required)
  GMAIL_USER          - sending address (default swarupkkar@gmail.com)
  REPORT_TO           - recipient (default swarup001@gmail.com)

Nothing here can read or affect the Trading 212 account; it only sends mail.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
DEFAULT_FROM = "swarupkkar@gmail.com"
DEFAULT_TO = "swarup001@gmail.com"


def send(pdf_path: str | None, subject: str, body: str = "",
         html: str | None = None) -> None:
    """Send the email; pdf_path None sends no attachment. html, if given, is
    the main body and `body` the plain-text fallback."""
    # Gmail shows the app password in groups of four; the real value has no
    # spaces, so strip any the user pasted in.
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    sender = os.getenv("GMAIL_USER", DEFAULT_FROM).strip()
    recipient = os.getenv("REPORT_TO", DEFAULT_TO).strip()
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD is not set; cannot send email.")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(body or "Your portfolio report is attached.\n\n"
                            "Information, not financial advice.")
    if html:
        msg.add_alternative(html, subtype="html")

    if pdf_path:
        with open(pdf_path, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="pdf",
                               filename=os.path.basename(pdf_path))

    _deliver(msg, sender, password)


# Gmail sometimes drops the connection from GitHub's runners. Try STARTTLS on
# 587, then SSL on 465, with a pause between attempts. A wrong password is not
# retried (it would only fail again).
ATTEMPTS = (("starttls", 587), ("ssl", 465), ("starttls", 587))
RETRY_WAIT_S = 20


def _deliver(msg, sender, password, attempts=ATTEMPTS, wait=RETRY_WAIT_S,
             smtp=smtplib.SMTP, smtp_ssl=smtplib.SMTP_SSL, sleep=None):
    import time
    sleep = sleep or time.sleep
    last = None
    for i, (how, port) in enumerate(attempts, 1):
        stage = "connect"
        try:
            context = ssl.create_default_context()
            if how == "ssl":
                server = smtp_ssl(SMTP_HOST, port, timeout=60, context=context)
            else:
                server = smtp(SMTP_HOST, port, timeout=60)
            with server:
                if how == "starttls":
                    stage = "starttls"
                    server.starttls(context=context)
                stage = "login"
                server.login(sender, password)
                stage = "send"
                server.send_message(msg)
            if i > 1:
                print(f"Email sent on attempt {i} ({how}:{port}).")
            return
        except smtplib.SMTPAuthenticationError:
            print("Email login refused: check GMAIL_APP_PASSWORD "
                  "(Google revokes app passwords when the account password changes).")
            raise
        except (smtplib.SMTPException, OSError) as e:
            last = e
            print(f"Email attempt {i} failed at {stage} ({how}:{port}): "
                  f"{type(e).__name__}: {e}")
            if i < len(attempts):
                sleep(wait)
    raise last

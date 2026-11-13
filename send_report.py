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

    context = ssl.create_default_context()
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=60) as server:
        server.starttls(context=context)
        server.login(sender, password)
        server.send_message(msg)

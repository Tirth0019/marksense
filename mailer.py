"""Send report emails through Gmail with an app password (C9).

Test mode is the default: unless SEND_ALL_TO=OFF, every email goes to the
redirect address, never to a parent.
"""
import smtplib
from email.message import EmailMessage
from pathlib import Path

import settings

FOOTER = ("\n\n--\n{centre}\nTo stop receiving these reports, reply or email "
          "{addr} with the subject \"Unsubscribe\".")


class MailNotConfigured(Exception):
    pass


def send_report(to_addr: str, student_name: str, test_title: str, pdf: Path) -> str:
    """Send one report. Returns the address it actually went to."""
    if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        raise MailNotConfigured("GMAIL_ADDRESS / GMAIL_APP_PASSWORD not set")

    redirect = settings.redirect_address()
    actual_to = redirect or to_addr

    msg = EmailMessage()
    subject = f"{student_name} - {test_title} report"
    msg["Subject"] = f"[TEST to {to_addr}] {subject}" if redirect else subject
    msg["From"] = f"{settings.CENTRE_NAME} <{settings.GMAIL_ADDRESS}>"
    msg["To"] = actual_to
    msg["Reply-To"] = settings.GMAIL_ADDRESS
    msg["List-Unsubscribe"] = f"<mailto:{settings.GMAIL_ADDRESS}?subject=Unsubscribe>"
    body = (f"Dear parent,\n\nPlease find attached {student_name}'s report for "
            f"{test_title}.\n\nKind regards,\n{settings.CENTRE_NAME}")
    msg.set_content(body + FOOTER.format(centre=settings.CENTRE_NAME,
                                         addr=settings.GMAIL_ADDRESS))
    msg.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf",
                       filename=pdf.name)

    if settings.SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, 465, timeout=30)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30)
        server.starttls()
    with server as s:
        s.login(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD)
        s.send_message(msg)
    return actual_to

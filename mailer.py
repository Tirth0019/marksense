"""Send report emails through an SMTP relay - Brevo by default (C9).

Settings: SMTP_HOST / SMTP_PORT (587 = STARTTLS), SMTP_USERNAME, SMTP_PASSWORD,
MAIL_FROM (a sender verified in Brevo), MAIL_FROM_NAME, REPLY_TO.

Test mode is the default: until "Start emailing parents" is switched on (Settings page),
every email goes to the test address, never to a parent.

Each email is multipart: a plain-text version (old mail apps, screen readers)
and an HTML version with the logo embedded (cid:), so it shows without
"load remote images". The PDF report is attached.
"""
import html
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

import settings


class MailNotConfigured(Exception):
    pass


def _first_name(full: str) -> str:
    return (full or "").split()[0] if (full or "").split() else "your child"


def _nice_date(iso: str | None) -> str:
    try:
        d = date.fromisoformat(iso or "")
    except ValueError:
        return ""
    return f"{d:%A} {d.day} {d:%B %Y}"  # Saturday 14 February 2027 (no zero padding on any OS)


def _unsub_line() -> str:
    return (f"To stop receiving these reports, reply or email {settings.REPLY_TO} "
            f"with the subject \"Unsubscribe\".")


def text_body(student_name: str, test_title: str, next_mock: dict | None) -> str:
    first = _first_name(student_name)
    lines = ["Dear parent,", "",
             f"{first}'s report for {test_title} is attached. It shows the score for each "
             f"section, how each skill went, and the skills to work on before the next mock.", ""]
    when = _nice_date((next_mock or {}).get("date"))
    if when:
        lines += [f"The next mock is on {when}.", ""]
    if settings.OFFER_TEXT:
        lines += [settings.OFFER_TEXT, ""]
    if settings.ENROL_URL:
        lines += [f"{settings.ENROL_BUTTON}: {settings.ENROL_URL}", ""]
    lines += ["Kind regards,", settings.EMAIL_SIGN_OFF,
              f"{settings.CENTRE_WEBSITE} · {settings.CENTRE_PHONE}", "", "--", _unsub_line()]
    return "\n".join(lines)


def html_body(student_name: str, test_title: str, next_mock: dict | None, logo_src: str) -> str:
    """Email-client-safe HTML: tables + inline styles only. logo_src is a cid: or a URL."""
    e = html.escape
    navy, accent = settings.BRAND_COLOUR, settings.ACCENT_COLOUR
    first = e(_first_name(student_name))
    when = _nice_date((next_mock or {}).get("date"))
    p = 'style="margin:0 0 16px;font-size:15px;line-height:1.55;color:#27272a"'
    blocks = [f'<p {p}>Dear parent,</p>',
              f'<p {p}><strong>{first}</strong>\'s report for <strong>{e(test_title)}</strong> is attached. '
              f'It shows the score for each section, how each skill went, '
              f'and the skills to work on before the next mock.</p>']
    if when or settings.OFFER_TEXT or settings.ENROL_URL:
        inner = ""
        if when:
            inner += (f'<p style="margin:0 0 6px;font-size:13px;color:#71717a;text-transform:uppercase;'
                      f'letter-spacing:.04em">Next mock</p><p style="margin:0 0 12px;font-size:17px;'
                      f'font-weight:600;color:{navy}">{e(when)}</p>')
        if settings.OFFER_TEXT:
            inner += f'<p style="margin:0 0 14px;font-size:15px;line-height:1.5;color:#27272a">{e(settings.OFFER_TEXT)}</p>'
        if settings.ENROL_URL:
            inner += (f'<a href="{e(settings.ENROL_URL, quote=True)}" style="display:inline-block;background:{accent};'
                      f'color:#fff;text-decoration:none;font-weight:600;font-size:15px;padding:11px 20px;'
                      f'border-radius:8px">{e(settings.ENROL_BUTTON)}</a>')
        blocks.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                      f'style="margin:8px 0 20px;background:#fafafa;border:1px solid #e6e6e9;border-radius:10px">'
                      f'<tr><td style="padding:18px 20px">{inner}</td></tr></table>')
    blocks.append(f'<p {p}>Kind regards,<br><strong>{e(settings.EMAIL_SIGN_OFF)}</strong></p>')
    body = "".join(blocks)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(test_title)} report</title></head>
<body style="margin:0;padding:0;background:#f4f4f5;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f5"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border:1px solid #e6e6e9;border-radius:12px">
<tr><td style="padding:24px 28px 8px"><img src="{e(logo_src, quote=True)}" width="150" height="72" alt="{e(settings.CENTRE_NAME)}" style="display:block;border:0;height:auto;max-width:150px"></td></tr>
<tr><td style="padding:12px 28px 8px">{body}</td></tr>
<tr><td style="padding:16px 28px 22px;border-top:1px solid #e6e6e9;font-size:12px;line-height:1.5;color:#71717a">
{e(settings.CENTRE_WEBSITE)} · {e(settings.CENTRE_PHONE)}<br>{e(_unsub_line())}</td></tr>
</table></td></tr></table></body></html>"""


def build_message(to_addrs: list[str], student_name: str, test_title: str, pdf: Path,
                  next_mock: dict | None = None, filename: str | None = None) -> tuple[EmailMessage, list[str]]:
    """The full email, and the addresses it will really go to (test mode redirects)."""
    redirect = settings.redirect_address()
    if redirect == "":
        raise MailNotConfigured("test mode, but no DEV_EMAIL / SEND_ALL_TO to send test mail to")
    actual_to = [redirect] if redirect else list(to_addrs)

    msg = EmailMessage()
    subject = f"{student_name} - {test_title} report"
    msg["Subject"] = f"[TEST to {', '.join(to_addrs)}] {subject}" if redirect else subject
    msg["From"] = formataddr((settings.MAIL_FROM_NAME, settings.MAIL_FROM))
    msg["To"] = ", ".join(actual_to)
    msg["Reply-To"] = settings.REPLY_TO
    msg["List-Unsubscribe"] = f"<mailto:{settings.REPLY_TO}?subject=Unsubscribe>"

    msg.set_content(text_body(student_name, test_title, next_mock))
    if settings.LOGO_FILE.exists():
        cid = make_msgid(domain="marksense")
        msg.add_alternative(html_body(student_name, test_title, next_mock, f"cid:{cid[1:-1]}"),
                            subtype="html")
        msg.get_payload()[1].add_related(settings.LOGO_FILE.read_bytes(), "image", "jpeg",
                                         cid=cid, filename="logo.jpg")
    msg.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf",
                       filename=filename or pdf.name)
    return msg, actual_to


def send_report(to_addrs: list[str], student_name: str, test_title: str, pdf: Path,
                next_mock: dict | None = None, filename: str | None = None) -> str:
    """Send one report to every parent address. Returns where it actually went."""
    if not settings.mail_configured():
        raise MailNotConfigured("SMTP_USERNAME / SMTP_PASSWORD / MAIL_FROM not set")
    if not to_addrs:
        raise ValueError("student has no parent email")
    msg, actual_to = build_message(to_addrs, student_name, test_title, pdf, next_mock, filename)

    # create_default_context(): verify the relay's certificate (smtplib does not by default)
    tls = ssl.create_default_context()
    if settings.SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, 465, timeout=30, context=tls)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30)
        server.starttls(context=tls)
    with server as s:
        s.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        s.send_message(msg)  # envelope sender = From = MAIL_FROM
    return ", ".join(actual_to)

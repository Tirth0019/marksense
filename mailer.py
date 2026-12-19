"""Send report emails through an SMTP relay - Brevo by default (C9).

Settings: SMTP_HOST / SMTP_PORT (587 = STARTTLS), SMTP_USERNAME, SMTP_PASSWORD,
MAIL_FROM (a sender verified in Brevo), MAIL_FROM_NAME, REPLY_TO.

Test mode is the default: until "Start emailing parents" is switched on (Settings page),
every email goes to the test address, never to a parent.

Each email is multipart: a plain-text version (old mail apps, screen readers)
and an HTML version with the logo and score ring embedded (cid:), so it shows without
"load remote images". The PDF report is attached, and a button links to the same PDF online
(a private link: /r/<token>). Results emails are transactional: no offers, no unsubscribe line.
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


def centre() -> dict:
    """The centre's details as on the report (report_engine/config/centre.csv)."""
    import csv
    path = settings.ENGINE_CONFIG_DIR / "centre.csv"
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return {r["key"]: r["value"] for r in csv.DictReader(f)}
    except OSError:
        return {}


def ring_png(total: float, max_total: float, size: int = 330) -> bytes:
    """The orange score ring from the report header, as a PNG (email apps do not show SVG)."""
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    k = 4                                            # draw big, shrink: smooth edges
    S = size * k
    img = Image.new("RGBA", (S, S), settings.BRAND_COLOUR)
    d = ImageDraw.Draw(img)
    pad, w = 14 * k, 22 * k
    box = (pad, pad, S - pad, S - pad)
    d.ellipse(box, outline="#3A4677", width=w)
    frac = max(0.0, min(1.0, total / max_total if max_total else 0))
    if frac > 0:
        d.arc(box, start=-90, end=-90 + 360 * frac, fill=settings.ACCENT_COLOUR, width=w)
    fonts = settings.ENGINE_DIR / "assets" / "fonts"
    big = ImageFont.truetype(str(fonts / "Carlito-Bold.ttf"), 78 * k)
    small = ImageFont.truetype(str(fonts / "Carlito-Regular.ttf"), 30 * k)
    d.text((S / 2, S / 2 - 8 * k), f"{total:.0f}", font=big, fill="white", anchor="mm")
    d.text((S / 2, S / 2 + 44 * k), f"out of {max_total:.0f}", font=small, fill="#B9C0DA", anchor="mm")
    out = BytesIO()
    img.resize((size, size), Image.LANCZOS).convert("RGB").save(out, "PNG")
    return out.getvalue()


def greeting(parent_name: str = "") -> str:
    """Always 'Dear Parent,' (client 19 Dec). parent_name is kept on the student list but not used here."""
    return "Dear Parent,"


REPORT_INCLUDES = ["Detailed skill-wise performance analysis", "Identified strengths and learning gaps",
                   "Questions to revisit", "Personalised recommendations for improvement"]
PURPOSE = ("Remember, the purpose of our mock test series is not simply to achieve a higher score, but to identify "
           "learning gaps, develop effective exam strategies and build confidence through consistent improvement.")
REDO_WHY = ("Why redo the tests? While the questions are still fresh, a second attempt turns mistakes into learning: "
            "{first} can work out why each wrong answer was wrong, practise the right method and finish the questions "
            "left unanswered. It is practice, not a new score, and it builds the confidence and timing that carry "
            "into the next mock test.")
SHORT_SECTION = {"Reading Comprehension": "Reading", "Quantitative Reasoning": "Quantitative Reasoning",
                 "Abstract Reasoning": "Abstract Reasoning"}


def subject(summary: dict) -> str:
    """'STT GATE Mock Test 1 | Rohan's Progress Report'."""
    num = "".join(ch for ch in summary["mock"] if ch.isdigit())
    return f"STT GATE Mock Test {num or summary['mock']} | {summary['first']}'s Progress Report"


def text_body(summary: dict, parent_name: str, report_url: str) -> str:
    first = summary["first"]
    lines = [greeting(), "",
             f"Thank you for having {first} join us for the GATE Mock Test.", "",
             f"{first}'s personalised Progress Report is now ready.", "",
             "Here's a quick look at the results:", ""]
    for name, score in summary["sections"]:
        lines.append(f"  {name}: {score}/100")
    lines += [f"  Overall: {summary['total']}/{summary['max_total']}", "",
              f"What went well: {summary['strength']}", "",
              f"Where to focus next: {summary['focus']}", ""]
    lines += ["Your personalised Progress Report (attached) includes:"]
    lines += [f"  - {x}" for x in REPORT_INCLUDES]
    lines += [""]
    if report_url:
        lines += [f"View {first}'s Progress Report: {report_url}", ""]
    if summary.get("redo"):
        lines += ["REDO THE TESTS ONLINE - these links are valid for 24 hours:",
                  REDO_WHY.format(first=first)]
        lines += [f"  {SHORT_SECTION.get(sec, sec)}: {url}" for sec, url in summary["redo"]]
        lines += [""]
    lines += [f"We encourage {first} to review the report and work through the recommended areas before the next "
              f"mock test.", "", PURPOSE, "",
              f"Should you have any questions about {first}'s performance, please feel free to reply to this email.", "",
              "Warm regards,", "", settings.SIGNER_NAME, settings.SIGNER_TITLE, settings.SIGNER_CENTRE,
              centre().get("phone", settings.CENTRE_PHONE), "www." + settings.CENTRE_WEBSITE]
    return "\n".join(lines)


def html_body(summary: dict, parent_name: str, report_url: str, logo_src: str, ring_src: str) -> str:
    """Email-client-safe HTML (tables, inline styles), with the report's navy header and score ring.
    Stacks into one column on a phone. The header logo is a see-through PNG with white lettering, so no
    box shows around it (also in dark mode)."""
    e = html.escape
    c = centre()
    navy, accent = settings.BRAND_COLOUR, settings.ACCENT_COLOUR
    first = e(summary["first"])
    font = "font-family:Arial,Helvetica,sans-serif"
    p = f'style="margin:0 0 16px;font-size:15px;line-height:1.6;color:#1F2433;{font}"'
    rows = "".join(
        f'<tr><td style="padding:9px 0;border-bottom:1px solid #E6E8EF;font-size:15px;color:#1F2433;{font}">{e(n)}</td>'
        f'<td align="right" style="padding:9px 0;border-bottom:1px solid #E6E8EF;font-size:15px;color:#1F2433;{font}">'
        f'<strong>{v}</strong><span style="color:#8A90A0">/100</span></td></tr>' for n, v in summary["sections"])
    rows += (f'<tr><td style="padding:11px 0 4px;font-size:16px;font-weight:bold;color:{navy};{font}">Overall</td>'
             f'<td align="right" style="padding:11px 0 4px;font-size:16px;color:{navy};{font}"><strong>'
             f'{summary["total"]}</strong><span style="color:#8A90A0">/{summary["max_total"]}</span></td></tr>')
    redo = ""
    if summary.get("redo"):
        links = "".join(
            f'<tr><td style="padding:6px 0;font-size:15px;color:#1F2433;{font}"><strong>{e(SHORT_SECTION.get(sec, sec))}</strong></td>'
            f'<td align="right" style="padding:6px 0"><a href="{e(url, quote=True)}" target="_blank" '
            f'style="display:inline-block;background-color:{navy};border-radius:18px;padding:8px 18px;font-size:14px;'
            f'font-weight:bold;color:#FFFFFF;text-decoration:none;{font}">Start test &rarr;</a></td></tr>'
            for sec, url in summary["redo"])
        redo = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 22px;'
                f'background-color:#FFF4E8;border:2px solid {accent};border-radius:12px"><tr><td style="padding:16px 18px">'
                f'<div style="font-size:16px;font-weight:bold;color:{navy};{font}">Redo the tests online</div>'
                f'<div style="margin:4px 0 10px;font-size:14px;font-weight:bold;color:#B3261E;{font}">'
                f'&#9200; These links are valid for 24 hours only.</div>'
                f'<div style="margin:0 0 10px;font-size:14px;line-height:1.55;color:#1F2433;{font}">'
                f'{e(REDO_WHY.format(first=summary["first"])).replace("Why redo the tests?", "<strong>Why redo the tests?</strong>", 1)}</div>'
                f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{links}</table>'
                f'</td></tr></table>')
    includes = "".join(f'<li style="margin:0 0 4px">{e(x)}</li>' for x in REPORT_INCLUDES)
    button = ""
    if report_url:
        href = e(report_url, quote=True)
        # "bulletproof" button: the colour is on the cell AND the link, so it stays a button in Outlook too
        button = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 24px">'
                  f'<tr><td align="center" bgcolor="{accent}" style="background-color:{accent};border-radius:26px">'
                  f'<a href="{href}" target="_blank" style="display:inline-block;background-color:{accent};'
                  f'border:1px solid {accent};border-radius:26px;padding:14px 30px;font-size:15px;font-weight:bold;'
                  f'color:{navy};text-decoration:none;letter-spacing:.03em;{font}">'
                  f'VIEW {first.upper()}\'S PROGRESS REPORT &rarr;</a></td></tr></table>')
    phone = c.get("phone", settings.CENTRE_PHONE)
    tel = "tel:" + "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    url = c.get("sign_url") or f"https://www.{settings.CENTRE_WEBSITE}/"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><meta name="supported-color-schemes" content="light">
<title>{e(subject(summary))}</title>
<style>@media only screen and (max-width:520px){{.stack{{display:block!important;width:100%!important;text-align:left!important}}
.ring{{padding:0 24px 24px!important}} .ring img{{width:140px!important;height:140px!important}} .pad{{padding-left:20px!important;padding-right:20px!important}}
.name{{font-size:28px!important}}}}</style></head>
<body style="margin:0;padding:0;background:#F3F4F8;{font}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F3F4F8"><tr><td align="center" style="padding:20px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px;background:#FFFFFF;border-radius:14px;overflow:hidden">
<tr><td bgcolor="{navy}" style="background:{navy};border-radius:14px 14px 0 0">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
  <td class="stack" valign="middle" style="padding:24px 10px 24px 28px">
   <img src="{e(logo_src, quote=True)}" width="150" alt="{e(settings.CENTRE_NAME)}" style="display:block;border:0;outline:none;width:150px;height:auto">
   <div style="margin:18px 0 6px;font-size:14px;color:#DDE1EF;{font}">{e(summary['mock'])} Progress Report &middot; {e(summary['date'])}</div>
   <div class="name" style="font-size:32px;line-height:1.15;font-weight:bold;color:#FFFFFF;{font}">{e(summary['name'])}</div>
   <div style="margin-top:7px;font-size:15px;color:#FFFFFF;{font}">{e(summary['year'])} &middot; {e(c.get('test_name', 'GATE / ASET practice test'))}</div>
  </td>
  <td class="stack ring" valign="middle" align="right" width="190" style="padding:22px 26px 22px 0">
   <img src="{e(ring_src, quote=True)}" width="165" height="165" alt="{summary['total']} out of {summary['max_total']}" style="display:inline-block;border:0;width:165px;height:165px"></td>
 </tr></table></td></tr>
<tr><td class="pad" style="padding:28px 34px 6px">
 <p {p}>{e(greeting())}</p>
 <p {p}>Thank you for having {first} join us for the GATE Mock Test.</p>
 <p {p}><strong>{first}'s personalised Progress Report is now ready.</strong></p>
 <p style="margin:0 0 6px;font-size:15px;font-weight:bold;color:{navy};{font}">Here's a quick look at the results:</p>
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px">{rows}</table>
 <p {p}><strong>What went well:</strong> {e(summary['strength'])}</p>
 <p {p}><strong>Where to focus next:</strong> {e(summary['focus'])}</p>
 <p style="margin:0 0 6px;font-size:15px;line-height:1.6;color:#1F2433;{font}">Your personalised Progress Report (attached) includes:</p>
 <ul style="margin:0 0 18px;padding-left:22px;font-size:15px;line-height:1.6;color:#1F2433;{font}">{includes}</ul>
 {button}
 {redo}
 <p {p}>We encourage {first} to review the report and work through the recommended areas before the next mock test.</p>
 <p {p}>{e(PURPOSE)}</p>
 <p {p}>Should you have any questions about {first}'s performance, please feel free to reply to this email.</p>
 <p style="margin:0 0 4px;font-size:15px;color:#1F2433;{font}">Warm regards,</p>
 <p style="margin:14px 0 20px;font-size:15px;line-height:1.55;color:#1F2433;{font}"><strong>{e(settings.SIGNER_NAME)}</strong><br>{e(settings.SIGNER_TITLE)}<br>{e(settings.SIGNER_CENTRE)}<br>
  <a href="{tel}" style="color:{navy};text-decoration:none">{e(phone)}</a> &middot; <a href="{e(url, quote=True)}" style="color:{navy}">{e(settings.CENTRE_WEBSITE)}</a></p>
</td></tr>
<tr><td class="pad" style="padding:14px 34px 22px;border-top:1px solid #E6E8EF;font-size:12px;line-height:1.5;color:#7A8090;{font}">
 {e(c.get('sign_ata', ''))}</td></tr>
</table></td></tr></table></body></html>"""


def build_message(to_addrs: list[str], summary: dict, pdf: Path, parent_name: str = "", report_url: str = "",
                  filename: str | None = None) -> tuple[EmailMessage, list[str]]:
    """The full email, and the addresses it will really go to (test mode redirects).
    A results email is transactional: no marketing lines and no unsubscribe link (client 16 Dec)."""
    redirect = settings.redirect_address()
    if redirect == "":
        raise MailNotConfigured("test mode, but no DEV_EMAIL / SEND_ALL_TO to send test mail to")
    actual_to = [redirect] if redirect else list(to_addrs)

    msg = EmailMessage()
    subject_ = subject(summary)
    msg["Subject"] = f"[TEST to {', '.join(to_addrs)}] {subject_}" if redirect else subject_
    msg["From"] = formataddr((settings.MAIL_FROM_NAME, settings.MAIL_FROM))
    msg["To"] = ", ".join(actual_to)
    msg["Reply-To"] = settings.REPLY_TO

    msg.set_content(text_body(summary, parent_name, report_url))
    logo_cid, ring_cid = make_msgid(domain="marksense"), make_msgid(domain="marksense")
    msg.add_alternative(html_body(summary, parent_name, report_url, f"cid:{logo_cid[1:-1]}", f"cid:{ring_cid[1:-1]}"),
                        subtype="html")
    related = msg.get_payload()[1]
    if settings.LOGO_ON_NAVY.exists():
        related.add_related(settings.LOGO_ON_NAVY.read_bytes(), "image", "png", cid=logo_cid, filename="logo.png")
    related.add_related(ring_png(summary["total"], summary["max_total"]), "image", "png", cid=ring_cid,
                        filename="score.png")
    msg.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf",
                       filename=filename or pdf.name)
    return msg, actual_to


def send_report(to_addrs: list[str], summary: dict, pdf: Path, parent_name: str = "", report_url: str = "",
                filename: str | None = None) -> str:
    """Send one results email to every parent address. Returns where it actually went."""
    if not settings.mail_configured():
        raise MailNotConfigured("SMTP_USERNAME / SMTP_PASSWORD / MAIL_FROM not set")
    if not to_addrs:
        raise ValueError("student has no parent email")
    msg, actual_to = build_message(to_addrs, summary, pdf, parent_name, report_url, filename)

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

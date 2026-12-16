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


def ring_png(total: float, max_total: float, size: int = 240) -> bytes:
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
    small = ImageFont.truetype(str(fonts / "Carlito-Regular.ttf"), 22 * k)
    d.text((S / 2, S / 2 - 8 * k), f"{total:.0f}", font=big, fill="white", anchor="mm")
    d.text((S / 2, S / 2 + 44 * k), f"out of {max_total:.0f}", font=small, fill="#B9C0DA", anchor="mm")
    out = BytesIO()
    img.resize((size, size), Image.LANCZOS).convert("RGB").save(out, "PNG")
    return out.getvalue()


def greeting(parent_name: str) -> str:
    """'Dear <name as typed on the student list>,' (so 'Li Ping' stays whole), or 'Dear Parent,'."""
    name = " ".join((parent_name or "").split())
    return f"Dear {name}," if name else "Dear Parent,"


def text_body(summary: dict, parent_name: str, report_url: str) -> str:
    c = centre()
    first = summary["first"]
    lines = [greeting(parent_name), "",
             f"Thank you for giving {first} the opportunity to participate in our GATE Mock Test.", "",
             f"{first}'s personalised performance report is now ready!", "",
             f"Here's a quick look at how {first} performed:", ""]
    for name, score in summary["sections"]:
        lines.append(f"  {name}: {score}/100")
    lines += [f"  Overall: {summary['total']}/{summary['max_total']}", "",
              f"What went well: {summary['strength']}", "",
              f"Where to focus next: {summary['focus']}", "",
              f"We've attached {first}'s detailed MarkSense report, which explains {first}'s skill-wise performance, "
              f"highlights the questions worth revisiting and provides a personalised improvement plan.", ""]
    if report_url:
        lines += [f"View {first}'s detailed report: {report_url}", ""]
    lines += [f"I'd encourage you to go through the improvement plan with {first}, as it identifies the areas "
              f"to focus on before the next mock.", "",
              f"If you'd like to discuss {first}'s performance or have any questions about the report, "
              f"please feel free to reply to this email.", "",
              "Warm regards,", "", settings.SIGNER_NAME, settings.SIGNER_TITLE, settings.SIGNER_CENTRE, "",
              c.get("phone", settings.CENTRE_PHONE), "www." + settings.CENTRE_WEBSITE]
    return "\n".join(lines)


def html_body(summary: dict, parent_name: str, report_url: str, logo_src: str, ring_src: str) -> str:
    """Email-client-safe HTML (tables, inline styles), with the report's navy header and score ring.
    Stacks into one column on a phone."""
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
    button = ""
    if report_url:
        button = (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:6px 0 22px"><tr>'
                  f'<td style="background:{accent};border-radius:24px"><a href="{e(report_url, quote=True)}" '
                  f'style="display:inline-block;padding:13px 26px;font-size:15px;font-weight:bold;color:{navy};'
                  f'text-decoration:none;letter-spacing:.02em;{font}">VIEW {first.upper()}\'S DETAILED REPORT</a></td>'
                  f'</tr></table>')
    sig_lines = "".join(f'<div style="margin:0 0 3px">{e(c[k])}</div>' for k in ("sign_address", "sign_where") if c.get(k))
    phone = c.get("phone", settings.CENTRE_PHONE)
    tel = "tel:" + "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    url = c.get("sign_url") or f"https://www.{settings.CENTRE_WEBSITE}/"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(summary['mock'])} results</title>
<style>@media only screen and (max-width:520px){{.stack{{display:block!important;width:100%!important;text-align:left!important}}
.ring{{padding:0 24px 22px!important}} .ring img{{width:110px!important;height:110px!important}} .pad{{padding-left:20px!important;padding-right:20px!important}}
.name{{font-size:26px!important}}}}</style></head>
<body style="margin:0;padding:0;background:#F3F4F8;{font}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F3F4F8"><tr><td align="center" style="padding:20px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px;background:#FFFFFF;border-radius:14px;overflow:hidden">
<tr><td style="background:{navy};border-radius:14px 14px 0 0">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
  <td class="stack" valign="middle" style="padding:24px 24px 22px">
   <table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="background:#FFFFFF;border-radius:10px;padding:8px 12px">
    <img src="{e(logo_src, quote=True)}" width="132" alt="{e(settings.CENTRE_NAME)}" style="display:block;border:0;width:132px;height:auto"></td></tr></table>
   <div style="margin:16px 0 4px;font-size:14px;color:#B9C0DA;{font}">{e(summary['mock'])} report &middot; {e(summary['date'])}</div>
   <div class="name" style="font-size:30px;line-height:1.15;font-weight:bold;color:#FFFFFF;{font}">{e(summary['name'])}</div>
   <div style="margin-top:6px;font-size:15px;color:#DDE1EF;{font}">{e(summary['year'])} &middot; {e(c.get('test_name', 'GATE / ASET practice test'))}</div>
  </td>
  <td class="stack ring" valign="middle" align="right" width="150" style="padding:20px 24px 20px 0">
   <img src="{e(ring_src, quote=True)}" width="130" height="130" alt="{summary['total']} out of {summary['max_total']}" style="display:inline-block;border:0;width:130px;height:130px"></td>
 </tr></table></td></tr>
<tr><td class="pad" style="padding:28px 34px 8px">
 <p {p}>{e(greeting(parent_name))}</p>
 <p {p}>Thank you for giving {first} the opportunity to participate in our GATE Mock Test.</p>
 <p {p}><strong>{first}'s personalised performance report is now ready!</strong></p>
 <p style="margin:0 0 6px;font-size:15px;font-weight:bold;color:{navy};{font}">Here's a quick look at how {first} performed:</p>
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px">{rows}</table>
 <p {p}><strong>What went well:</strong> {e(summary['strength'])}</p>
 <p {p}><strong>Where to focus next:</strong> {e(summary['focus'])}</p>
 <p {p}>We've attached {first}'s detailed MarkSense report, which explains {first}'s skill-wise performance, highlights the questions worth revisiting and provides a personalised improvement plan.</p>
 {button}
 <p {p}>I'd encourage you to go through the improvement plan with {first}, as it identifies the areas to focus on before the next mock.</p>
 <p {p}>If you'd like to discuss {first}'s performance or have any questions about the report, please feel free to reply to this email.</p>
 <p style="margin:0 0 4px;font-size:15px;color:#1F2433;{font}">Warm regards,</p>
 <p style="margin:14px 0 22px;font-size:15px;line-height:1.5;color:#1F2433;{font}"><strong>{e(settings.SIGNER_NAME)}</strong><br>{e(settings.SIGNER_TITLE)}<br>{e(settings.SIGNER_CENTRE)}</p>
</td></tr>
<tr><td class="pad" style="padding:0 34px 26px">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #E6E8EF;border-radius:10px;overflow:hidden">
 <tr><td style="padding:16px 18px;font-size:13px;line-height:1.5;color:#1F2433;{font}">
  <img src="{e(logo_src, quote=True)}" width="110" alt="" style="display:block;border:0;width:110px;height:auto;margin:0 0 10px">
  {sig_lines}<div style="margin:0 0 3px">Phone: <a href="{tel}" style="color:{navy};font-weight:bold;text-decoration:none">{e(phone)}</a></div>
  <div style="color:#5F6676">{e(c.get('sign_ata', ''))}</div></td></tr>
 <tr><td style="background:{navy};padding:12px 18px;font-size:13px;line-height:1.5;color:#FFFFFF;{font}">
  <strong>{e(c.get('sign_band', settings.CENTRE_NAME))}</strong><br>
  <a href="{e(url, quote=True)}" style="color:#FFFFFF;font-weight:bold">{e(url)}</a></td></tr></table>
</td></tr>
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
    subject = f"{summary['name']} - {summary['mock']} results"
    msg["Subject"] = f"[TEST to {', '.join(to_addrs)}] {subject}" if redirect else subject
    msg["From"] = formataddr((settings.MAIL_FROM_NAME, settings.MAIL_FROM))
    msg["To"] = ", ".join(actual_to)
    msg["Reply-To"] = settings.REPLY_TO

    msg.set_content(text_body(summary, parent_name, report_url))
    logo_cid, ring_cid = make_msgid(domain="marksense"), make_msgid(domain="marksense")
    msg.add_alternative(html_body(summary, parent_name, report_url, f"cid:{logo_cid[1:-1]}", f"cid:{ring_cid[1:-1]}"),
                        subtype="html")
    related = msg.get_payload()[1]
    if settings.LOGO_FILE.exists():
        related.add_related(settings.LOGO_FILE.read_bytes(), "image", "jpeg", cid=logo_cid, filename="logo.jpg")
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

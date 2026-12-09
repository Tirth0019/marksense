"""The parent email: HTML + plain text, embedded logo, PDF, both parents, test mode."""
import unittest
from unittest import mock

import support

import mailer
import settings

NEXT = {"date": "2027-02-14", "title": "Mock 2"}


class EmailTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        self.pdf = support.TMP / "report.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")

    def build(self, to=("mum@x.com", "dad@x.com"), name="Ava Lee", next_mock=NEXT):
        return mailer.build_message(list(to), name, "Mock 1", self.pdf, next_mock)

    def test_structure_html_text_logo_and_pdf(self):
        msg, _ = self.build()
        self.assertEqual(msg.get_content_type(), "multipart/mixed")
        text = msg.get_body(("plain",)).get_content()
        html_part = msg.get_body(("html",))
        html = html_part.get_content()
        logo = [p for p in msg.walk() if p.get_content_type() == "image/jpeg"]
        self.assertEqual(len(logo), 1)
        cid = logo[0]["Content-ID"].strip("<>")
        self.assertIn(f'src="cid:{cid}"', html)                             # logo embedded, not linked
        attachments = [p for p in msg.iter_attachments() if p.get_content_type() == "application/pdf"]
        self.assertEqual(attachments[0].get_filename(), "report.pdf")
        for body in (text, html):
            self.assertIn("Ava", body)
            self.assertIn("Sunday 14 February 2027", body)                 # next mock date
            self.assertIn(f"The {settings.CENTRE_NAME} team", body)        # sign-off
            self.assertIn("Unsubscribe", body)

    def test_offer_and_enrol_link_appear_when_set(self):
        url, offer = "https://example.test/enrol", "Book by 1 February for 10% off."
        with mock.patch.object(settings, "OFFER_TEXT", offer), mock.patch.object(settings, "ENROL_URL", url):
            msg, _ = self.build()
        text = msg.get_body(("plain",)).get_content()
        html = msg.get_body(("html",)).get_content()
        self.assertIn(url, text)
        self.assertIn(offer, text)
        self.assertIn(f'href="{url}"', html)
        self.assertIn(settings.ENROL_BUTTON, html)

    def test_defaults_leave_offer_and_button_out(self):
        self.assertEqual((settings.ENROL_URL, settings.OFFER_TEXT), ("", ""))
        msg, _ = self.build()
        for body in (msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()):
            self.assertNotIn("PLACEHOLDER", body)
            self.assertNotIn(settings.ENROL_BUTTON, body)
            self.assertIn("Sunday 14 February 2027", body)                 # the date block stays

    def test_test_mode_redirects_and_names_both_parents(self):
        msg, to = self.build()
        self.assertEqual(to, ["dev@test.local"])
        self.assertEqual(msg["To"], "dev@test.local")
        self.assertIn("[TEST to mum@x.com, dad@x.com]", msg["Subject"])

    def test_live_mode_sends_to_both_parents(self):
        support.set_live()
        msg, to = self.build()
        self.assertEqual(to, ["mum@x.com", "dad@x.com"])
        self.assertEqual(msg["Subject"], "Ava Lee - Mock 1 report")

    def test_html_escapes_names(self):
        msg, _ = self.build(name="<script>x</script> Lee")
        html = msg.get_body(("html",)).get_content()
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_no_next_mock_and_no_offer_leaves_the_block_out(self):
        with mock.patch.object(settings, "OFFER_TEXT", ""), mock.patch.object(settings, "ENROL_URL", ""):
            msg, _ = self.build(next_mock=None)
        html = msg.get_body(("html",)).get_content()
        self.assertNotIn("Next mock", html)
        self.assertNotIn(settings.ENROL_BUTTON, html)

    def test_headers_from_reply_to_and_unsubscribe(self):
        support.set_live()
        msg, to = self.build()
        self.assertEqual(msg["From"], "Test Centre <centre@test.local>")
        self.assertEqual(msg["Reply-To"], "office@test.local")
        self.assertEqual(msg["To"], "mum@x.com, dad@x.com")
        self.assertEqual(msg["List-Unsubscribe"], "<mailto:office@test.local?subject=Unsubscribe>")

    def test_send_uses_starttls_and_smtp_login_without_sending(self):
        """Brevo: port 587 + STARTTLS, SMTP login, one message to both parents (SMTP is mocked)."""
        smtp = mock.MagicMock()
        support.set_live()
        with mock.patch.object(settings, "SMTP_USERNAME", "relay-user"),              mock.patch.object(settings, "SMTP_PASSWORD", "relay-key"),              mock.patch("mailer.smtplib.SMTP", return_value=smtp) as SMTP:
            went = mailer.send_report(["mum@x.com", "dad@x.com"], "Ava Lee", "Mock 1", self.pdf, NEXT)
        self.assertEqual(SMTP.call_args.args[:2], ("smtp.test.local", 587))
        smtp.starttls.assert_called_once()
        self.assertIsNotNone(smtp.starttls.call_args.kwargs["context"])         # certificate checked
        server = smtp.__enter__.return_value
        server.login.assert_called_once_with("relay-user", "relay-key")
        sent = server.send_message.call_args.args[0]
        self.assertEqual(went, "mum@x.com, dad@x.com")
        self.assertEqual(sent["To"], "mum@x.com, dad@x.com")
        self.assertEqual([p.get_filename() for p in sent.iter_attachments()
                          if p.get_content_type() == "application/pdf"], ["report.pdf"])

    def test_old_send_all_to_off_does_not_mean_live(self):
        with mock.patch.object(settings, "SEND_ALL_TO", "OFF"):
            _, to = self.build()
        self.assertEqual(to, ["dev@test.local"])

    def test_test_mode_without_any_test_address_refuses(self):
        with mock.patch.object(settings, "DEV_EMAIL", ""), self.assertRaises(mailer.MailNotConfigured):
            self.build()

    def test_send_needs_configuration(self):
        with self.assertRaises(mailer.MailNotConfigured):
            mailer.send_report(["mum@x.com"], "Ava", "Mock 1", self.pdf)


if __name__ == "__main__":
    unittest.main()

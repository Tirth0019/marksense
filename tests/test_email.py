"""The results email: navy header with score ring, scores, strength, focus, private report link,
signature, PDF attached, both parents, test mode. Transactional: no offers, no unsubscribe line."""
import unittest
from unittest import mock

import support

import mailer
import settings

SUMMARY = {"name": "Ava Lee", "first": "Ava", "year": "Year 5", "mock": "Mock 1", "date": "20 December 2026",
           "total": 244, "max_total": 400, "band": "Some improvement needed",
           "sections": [("Reading Comprehension", 17), ("Quantitative Reasoning", 71), ("Abstract Reasoning", 74),
                        ("Writing", 81)],
           "strength": "Ava demonstrated stronger performance in Abstract and Quantitative Reasoning.",
           "focus": "Reading Comprehension would benefit from targeted attention, particularly finding details and inference.",
           "redo": [("Reading Comprehension", "https://testmoz.com/q/15835510"),
                    ("Quantitative Reasoning", "https://testmoz.com/q/15831806"),
                    ("Abstract Reasoning", "https://testmoz.com/q/15839758")]}
URL = "https://marks.example/r/abcdefghijklmnopqrstuvwxyz012345"


class EmailTest(unittest.TestCase):
    def setUp(self):
        support.reset()
        self.pdf = support.TMP / "report.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")

    def build(self, to=("mum@x.com", "dad@x.com"), summary=SUMMARY, parent="Priya", url=URL):
        return mailer.build_message(list(to), summary, self.pdf, parent, url)

    def test_structure_html_text_images_and_pdf(self):
        msg, _ = self.build()
        self.assertEqual(msg.get_content_type(), "multipart/mixed")
        text = msg.get_body(("plain",)).get_content()
        html = msg.get_body(("html",)).get_content()
        images = [p["Content-ID"].strip("<>") for p in msg.walk() if p.get_content_maintype() == "image"]
        self.assertEqual(len(images), 2)                                     # logo + score ring
        for cid in images:
            self.assertIn(f'src="cid:{cid}"', html)                          # embedded, not linked
        attachments = [p for p in msg.iter_attachments() if p.get_content_type() == "application/pdf"]
        self.assertEqual(attachments[0].get_filename(), "report.pdf")
        for body in (text, html):
            self.assertIn("Dear Parent,", body)                              # client 19 Dec
            self.assertNotIn("MarkSense", body)
            self.assertIn("valid for 24 hours", body)
            self.assertIn("Why redo the tests?", body)
            self.assertLess(body.index("Ava's Progress Report" if body is text else "PROGRESS REPORT"),
                            body.index("valid for 24 hours"))                 # redo box after the report link
            for link in ("15835510", "15831806", "15839758"):
                self.assertIn(f"https://testmoz.com/q/{link}", body)
            for bit in ("Detailed skill-wise performance analysis", "Questions to revisit", "Remember, the purpose"):
                self.assertIn(bit, body)
            for bit in ("Reading Comprehension", "17", "244", "400", "Abstract and Quantitative Reasoning",
                        "finding details and inference", "Shivan Bhargava", "Founder &amp; Academic Director"
                        if body is html else "Founder & Academic Director", URL):
                self.assertIn(bit, body)
            self.assertNotIn("Unsubscribe", body)                            # transactional
        self.assertIn("VIEW AVA'S PROGRESS REPORT", html)
        self.assertIn("max-width:520px", html)                               # phone layout

    def test_always_dear_parent(self):
        for parent in ("", "Priya"):
            msg, _ = self.build(parent=parent)
            self.assertIn("Dear Parent,", msg.get_body(("plain",)).get_content())

    def test_client_wording_18_dec(self):
        msg, _ = self.build()
        html = msg.get_body(("html",)).get_content()
        self.assertIn("Thank you for having Ava join us for the GATE Mock Test.", html)
        self.assertNotIn("giving Ava the opportunity", html)
        self.assertIn('bgcolor="#F5953E"', html)                              # a real button, Outlook too
        self.assertLessEqual(html.count("Ava"), 9)                           # name not repeated everywhere
        self.assertNotIn("Caspian Terrace", html)                            # simpler footer

    def test_ring_is_a_png(self):
        self.assertTrue(mailer.ring_png(244, 400).startswith(b"\x89PNG"))

    def test_test_mode_redirects_and_names_both_parents(self):
        msg, to = self.build()
        self.assertEqual(to, ["dev@test.local"])
        self.assertEqual(msg["To"], "dev@test.local")
        self.assertIn("[TEST to mum@x.com, dad@x.com]", msg["Subject"])

    def test_live_mode_sends_to_both_parents_without_test_tag(self):
        support.set_live()
        msg, to = self.build()
        self.assertEqual(to, ["mum@x.com", "dad@x.com"])
        self.assertEqual(msg["Subject"], "STT GATE Mock Test 1 | Ava's Progress Report")

    def test_html_escapes_names(self):
        msg, _ = self.build(summary={**SUMMARY, "name": "<script>x</script> Lee", "first": "<b>"})
        html = msg.get_body(("html",)).get_content()
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_headers_from_and_reply_to_no_unsubscribe(self):
        support.set_live()
        msg, to = self.build()
        self.assertEqual(msg["From"], "Test Centre <centre@test.local>")
        self.assertEqual(msg["Reply-To"], "office@test.local")
        self.assertEqual(msg["To"], "mum@x.com, dad@x.com")
        self.assertIsNone(msg["List-Unsubscribe"])

    def test_send_uses_starttls_and_smtp_login_without_sending(self):
        """Brevo: port 587 + STARTTLS, SMTP login, one message to both parents (SMTP is mocked)."""
        smtp = mock.MagicMock()
        support.set_live()
        with mock.patch.object(settings, "SMTP_USERNAME", "relay-user"), \
                mock.patch.object(settings, "SMTP_PASSWORD", "relay-key"), \
                mock.patch("mailer.smtplib.SMTP", return_value=smtp) as SMTP:
            went = mailer.send_report(["mum@x.com", "dad@x.com"], SUMMARY, self.pdf, "Priya", URL)
        self.assertEqual(SMTP.call_args.args[:2], ("smtp.test.local", 587))
        smtp.starttls.assert_called_once()
        self.assertIsNotNone(smtp.starttls.call_args.kwargs["context"])         # certificate checked
        server = smtp.__enter__.return_value
        server.login.assert_called_once_with("relay-user", "relay-key")
        sent = server.send_message.call_args.args[0]
        self.assertEqual(went, "mum@x.com, dad@x.com")
        self.assertEqual(sent["To"], "mum@x.com, dad@x.com")

    def test_old_send_all_to_off_does_not_mean_live(self):
        with mock.patch.object(settings, "SEND_ALL_TO", "OFF"):
            _, to = self.build()
        self.assertEqual(to, ["dev@test.local"])

    def test_test_mode_without_any_test_address_refuses(self):
        with mock.patch.object(settings, "DEV_EMAIL", ""), self.assertRaises(mailer.MailNotConfigured):
            self.build()

    def test_send_needs_configuration(self):
        with self.assertRaises(mailer.MailNotConfigured):
            mailer.send_report(["mum@x.com"], SUMMARY, self.pdf)


if __name__ == "__main__":
    unittest.main()

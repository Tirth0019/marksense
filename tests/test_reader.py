"""The OMR reader on known sheets. Go-live rule: zero SILENT errors
(a wrong answer that was not flagged). Flagging is always allowed."""
import unittest
from unittest import mock

import support
import settings  # after support: it points settings at a test folder
from sheet_images import draw_sheet, photograph, random_answers, save

import omr_reader


def silent_errors(read, truth: dict) -> list[str]:
    return [q for q, v in read.questions.items() if not v.flagged and v.answer != truth.get(q)]


class ReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset()

    def read(self, img, name):
        return omr_reader.read_sheet(save(img, support.TMP / f"{name}.jpg"), support.TMP)

    def test_flat_sheet_reads_perfectly(self):
        ans = random_answers(1)
        r = self.read(draw_sheet("245", ans), "flat")
        self.assertEqual(r.student_id, "245")
        self.assertEqual(r.status, "Uploaded")
        self.assertEqual(silent_errors(r, ans), [])
        self.assertFalse(any(v.flagged for v in r.questions.values()))
        self.assertTrue(r.debug_image and r.debug_image.endswith("_warped.jpg"))

    def test_phone_photos_have_no_silent_errors(self):
        for seed in range(1, 5):
            with self.subTest(photo=seed):
                ans = random_answers(seed)
                sid = f"30{seed}"
                r = self.read(photograph(draw_sheet(sid, ans), seed), f"photo{seed}")
                self.assertEqual(r.student_id, sid)
                self.assertEqual(silent_errors(r, ans), [])

    def test_blank_question_is_blank_not_flagged(self):
        ans = random_answers(2)
        del ans["RC5"]
        r = self.read(draw_sheet("245", ans), "blank")
        self.assertIsNone(r.questions["RC5"].answer)
        self.assertFalse(r.questions["RC5"].flagged)

    def test_half_filled_bubble_is_flagged_not_guessed(self):
        ans = random_answers(3)
        del ans["QR7"]
        r = self.read(draw_sheet("245", ans, half=("QR7",)), "half")
        self.assertTrue(r.questions["QR7"].flagged)
        self.assertIsNone(r.questions["QR7"].answer)
        self.assertEqual(r.status, "Needs review")

    def test_two_answers_are_marked_wrong_not_flagged(self):
        ans = random_answers(4)
        r = self.read(draw_sheet("245", ans, double=("AR3",)), "double")
        self.assertFalse(r.questions["AR3"].flagged)
        self.assertEqual((r.questions["AR3"].answer, r.questions["AR3"].reason), (settings.MULTIPLE_MARK, "multiple"))
        self.assertEqual(r.status, "Uploaded")      # nothing for a person to decide

    def test_two_answers_flagged_when_the_rest_is_unclear(self):
        ans = random_answers(6)
        del ans["QR7"]
        r = self.read(draw_sheet("245", ans, double=("AR3",), half=("QR7",)), "double_unclear")
        self.assertTrue(r.questions["QR7"].flagged)
        self.assertTrue(r.questions["AR3"].flagged)          # not silently wrong on an unclear sheet
        self.assertIsNone(r.questions["AR3"].answer)

    def test_bent_page_still_reads(self):
        """A page lying over a book edge: the grid drifts up to a row after the corner warp."""
        import cv2, numpy as np
        ans = random_answers(7)
        flat = draw_sheet("245", ans)
        h, w = flat.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        bend = 38 * np.sin(np.pi * xx / w) * np.sin(np.pi * yy / h)   # middle of the page sags ~1 row
        bent = cv2.remap(flat, xx, yy + bend, cv2.INTER_LINEAR, borderValue=255)
        r = self.read(bent, "bent")
        self.assertEqual(r.student_id, "245")
        wrong = [q for q, a in ans.items() if not r.questions[q].flagged and r.questions[q].answer != a]
        self.assertEqual(wrong, [])                           # nothing silently wrong
        self.assertLessEqual(sum(q.flagged for q in r.questions.values()), 3)

    def test_two_answers_flagged_when_switched_off(self):
        ans = random_answers(4)
        with mock.patch.object(settings, "MULTIPLE_IS_WRONG", False):
            r = self.read(draw_sheet("245", ans, double=("AR3",)), "double_off")
        self.assertTrue(r.questions["AR3"].flagged)
        self.assertIsNone(r.questions["AR3"].answer)

    def test_unclear_student_id_is_flagged(self):
        r = self.read(draw_sheet("245", random_answers(5), id_double_col=2), "id")
        self.assertTrue(r.id_flagged)
        self.assertIsNone(r.student_id)
        self.assertEqual(r.status, "Needs review")

    def test_two_missing_corner_squares_ask_for_retake(self):
        with self.assertRaises(omr_reader.SheetNotFound):
            self.read(photograph(draw_sheet("245", {}, hide_corner=(1, 2)), 9), "corner2")

    def test_one_hidden_corner_still_reads_but_goes_to_a_person(self):
        # a phone's date stamp over one corner square: worked out from the other three
        for corner in range(4):
            with self.subTest(corner=corner):
                ans = random_answers(20 + corner)
                r = self.read(photograph(draw_sheet("245", ans, hide_corner=corner), 9), f"corner{corner}")
                self.assertEqual(silent_errors(r, ans), [])
                self.assertEqual(r.status, "Needs review")
                self.assertGreater(sum(v.answer is not None for v in r.questions.values()), 90)

    def test_light_pencil_is_read(self):
        # soft pencil pressed lightly: far lighter than pen, but the same on the whole sheet
        for seed in (6, 7):
            with self.subTest(photo=seed):
                ans = random_answers(seed)
                r = self.read(photograph(draw_sheet("245", ans, shade=185), seed), f"pencil{seed}")
                self.assertEqual(r.student_id, "245")
                self.assertEqual(silent_errors(r, ans), [])
                self.assertLessEqual(sum(v.flagged for v in r.questions.values()), 3)

    def test_rubbed_out_answer_is_ignored(self):
        ans = random_answers(8)
        changed = [q for q, a in ans.items() if a != "A"][:5]
        r = self.read(photograph(draw_sheet("245", ans, erased=tuple(changed)), 3), "erased")
        self.assertEqual(silent_errors(r, ans), [])
        for q in changed:
            self.assertEqual(r.questions[q].answer, ans[q])


if __name__ == "__main__":
    unittest.main()

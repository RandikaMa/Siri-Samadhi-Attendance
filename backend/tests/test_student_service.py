"""Unit tests for name normalisation and LIKE escaping."""

import unittest

from student_service import escape_like, normalize_name


class NormalizeNameTests(unittest.TestCase):
    def test_collapses_whitespace_and_lowercases(self):
        self.assertEqual(normalize_name("  Nimal   Perera  "), "nimal perera")

    def test_casefold_handles_unicode(self):
        self.assertEqual(normalize_name("STRASSE"), "strasse")

    def test_nfkc_normalises_full_width_characters(self):
        self.assertEqual(normalize_name("Ｎｉｍａｌ"), "nimal")

    def test_tabs_and_newlines_are_collapsed(self):
        self.assertEqual(normalize_name("Nimal\t\nPerera"), "nimal perera")


class EscapeLikeTests(unittest.TestCase):
    def test_escapes_wildcards_and_backslashes(self):
        self.assertEqual(escape_like("50%_off\\path"), "50\\%\\_off\\\\path")

    def test_plain_text_is_unchanged(self):
        self.assertEqual(escape_like("Nimal Perera"), "Nimal Perera")


if __name__ == "__main__":
    unittest.main()

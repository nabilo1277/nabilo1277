#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبارات انحدار لإصلاحات معالجات XML وXML l10n وPO وYAML."""

import os
import tempfile
import unittest

from file_handlers.po_handler import PoHandler
from file_handlers.xml_handler import XmlHandler
from file_handlers.xml_l10n_handler import XmlL10nHandler
from file_handlers.yaml_handler import YamlHandler


class XmlPoYamlFixesTest(unittest.TestCase):
    def test_xml_duplicate_element_translates_only_second(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "dup.xml")
            out = os.path.join(d, "dup_out.xml")
            raw = b'<root>\n  <string name="a">Play</string>\n  <string name="b">Play</string>\n</root>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlHandler()
            entries = h.load(p)
            for e in entries:
                if e["type"] == "element_text" and e["key"] == "b":
                    e["translated"] = "العب"
            h.save(out, entries, encoding="utf-8")
            got = open(out, "rb").read().decode("utf-8")
            self.assertIn('<string name="a">Play</string>', got)
            self.assertIn('<string name="b">العب</string>', got)

    def test_xml_duplicate_attribute_translates_only_second(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "dup_attr.xml")
            out = os.path.join(d, "dup_attr_out.xml")
            raw = b'<root>\n  <item label="Play"/>\n  <item label="Play"/>\n</root>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlHandler()
            entries = h.load(p)
            entries[1]["translated"] = "العب"
            h.save(out, entries, encoding="utf-8")
            got = open(out, "rb").read().decode("utf-8")
            self.assertEqual(
                got, '<root>\n  <item label="Play"/>\n  <item label="العب"/>\n</root>\n'
            )

    def test_xml_comment_with_same_text_is_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "comment.xml")
            out = os.path.join(d, "comment_out.xml")
            raw = b'<root>\n  <!-- <x>Play</x> -->\n  <string name="a">Play</string>\n</root>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlHandler()
            entries = h.load(p)
            for e in entries:
                if e["type"] == "element_text":
                    e["translated"] = "العب"
            h.save(out, entries, encoding="utf-8")
            got = open(out, "rb").read().decode("utf-8")
            self.assertIn('<!-- <x>Play</x> -->', got)
            self.assertIn('<string name="a">العب</string>', got)

    def test_xml_mixed_line_endings_preserved_without_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mixed.xml")
            out = os.path.join(d, "mixed_out.xml")
            raw = b'<root>\n  <string name="a">Hello</string>\r\n  <string name="b">World</string>\n</root>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlHandler()
            entries = h.load(p)
            h.save(out, entries, encoding="utf-8")
            self.assertEqual(open(out, "rb").read(), raw)

    def test_xml_l10n_does_not_overwrite_text_inside_other_attr(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l10n.xml")
            out = os.path.join(d, "l10n_out.xml")
            raw = b'<texts>\n  <string id="k1" tooltip=\'see text="hi"\' text="Hello"/>\n</texts>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlL10nHandler()
            entries = h.load(p)
            self.assertEqual(entries[0]["value"], "Hello")
            entries[0]["translated"] = "مرحبا"
            h.save(out, entries, encoding="utf-8")
            got = open(out, "rb").read().decode("utf-8")
            self.assertIn('tooltip=\'see text="hi"\'', got)
            self.assertIn('text="مرحبا"', got)

    def test_xml_l10n_skips_unchanged_entry_and_preserves_entities(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l10n_ent.xml")
            out = os.path.join(d, "l10n_ent_out.xml")
            raw = b'<texts>\n  <string id="k1" text="It&#39;s&#10;OK"/>\n</texts>\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlL10nHandler()
            entries = h.load(p)
            entries[0]["translated"] = entries[0]["value"]
            h.save(out, entries, encoding="utf-8")
            self.assertEqual(open(out, "rb").read(), raw)

    def test_xml_l10n_preserves_bom_when_encoding_omitted(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l10n_bom.xml")
            out = os.path.join(d, "l10n_bom_out.xml")
            raw = b'\xef\xbb\xbf<texts>\r\n  <string id="k1" text="Hello"/>\r\n</texts>\r\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = XmlL10nHandler()
            entries = h.load(p)
            h.save(out, entries, encoding=None)
            self.assertEqual(open(out, "rb").read(), raw)

    def test_po_mixed_line_endings_preserved_without_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mixed.po")
            out = os.path.join(d, "mixed_out.po")
            raw = b'msgid "a"\nmsgstr ""\r\n\nmsgid "b"\nmsgstr ""\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = PoHandler()
            entries = h.load(p)
            h.save(out, entries, encoding="utf-8")
            self.assertEqual(open(out, "rb").read(), raw)

    def test_yaml_mixed_line_endings_preserved_without_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mixed.yaml")
            out = os.path.join(d, "mixed_out.yaml")
            raw = b'a: "Hello"\r\nb: "World"\n'
            with open(p, "wb") as f:
                f.write(raw)
            h = YamlHandler()
            entries = h.load(p)
            h.save(out, entries, encoding="utf-8")
            self.assertEqual(open(out, "rb").read(), raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)

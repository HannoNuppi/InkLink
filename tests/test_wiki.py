from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from inklink.catalog import Collection
from inklink.wiki import _parse_heading_entries, _parse_table_scrolls


class LorebookParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scrolls = Collection(
            id="test-scrolls",
            title="Sunken Scrolls",
            game="Splatoon 3",
            kind="scrolls",
            page_title="Test page",
            url="https://splatoonwiki.org/wiki/Test_page",
            description="Test collection",
        )

    def test_extracts_scroll_headings_and_preview_images(self) -> None:
        soup = BeautifulSoup(
            """
            <h3><span class="mw-headline" id="Scroll_1">Scroll 1</span></h3>
            <figure><img src="/images/thumb/a/a1/Scroll_1.jpg/320px-Scroll_1.jpg" width="320"></figure>
            <h3><span class="mw-headline" id="Scroll_2">Scroll 2</span></h3>
            <figure><img src="//splatoonwiki.org/images/Scroll_2.jpg" width="300"></figure>
            """,
            "html.parser",
        )
        entries = _parse_heading_entries(self.scrolls, soup)
        self.assertEqual([entry.title for entry in entries], ["Scroll 1", "Scroll 2"])
        self.assertTrue(entries[0].image_url.startswith("https://splatoonwiki.org/"))
        self.assertTrue(entries[0].source_url.endswith("#Scroll_1"))

    def test_extracts_raiders_scroll_table_rows_by_group(self) -> None:
        collection = Collection(
            id="test-raiders",
            title="Briny Scrolls",
            game="Splatoon Raiders",
            kind="table_scrolls",
            page_title="Test Raiders page",
            url="https://splatoonwiki.org/wiki/Test_Raiders_page",
            description="Test collection",
        )
        soup = BeautifulSoup(
            """
            <h2><span class="mw-headline" id="Main">Main</span></h2>
            <table class="wikitable">
              <tr><th>No.</th><th>Scroll</th></tr>
              <tr><td>1</td><td><a href="#First_scroll">First scroll</a>
                <img src="/images/first.jpg" width="240"></td></tr>
            </table>
            <h2><span class="mw-headline" id="Engineer">Engineer</span></h2>
            <table class="wikitable">
              <tr><th>No.</th><th>Scroll</th></tr>
              <tr><td>2</td><td><a href="#Second_scroll">Second scroll</a></td></tr>
            </table>
            """,
            "html.parser",
        )
        entries = _parse_table_scrolls(collection, soup)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].group, "Main")
        self.assertEqual(entries[1].group, "Engineer")
        self.assertEqual(entries[0].title, "1. First scroll")


if __name__ == "__main__":
    unittest.main()

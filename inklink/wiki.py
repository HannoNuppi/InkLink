from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup, Tag

from .catalog import Collection


WIKI_API = "https://splatoonwiki.org/w/api.php"
USER_AGENT = "InkLink/0.1 (fan-made desktop lore index; source-linked previews)"


@dataclass(frozen=True)
class LoreEntry:
    id: str
    title: str
    group: str
    source_url: str
    image_url: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _image_from_section(heading: Tag, base_url: str) -> str:
    level = int(heading.name[1])
    for node in heading.find_all_next():
        if node.name in {"h2", "h3", "h4", "h5", "h6"}:
            if int(node.name[1]) <= level:
                break
        if node.name != "img":
            continue
        src = node.get("src") or node.get("data-src") or ""
        if not src:
            continue
        width = node.get("width")
        try:
            if width and int(str(width).replace("px", "")) < 100:
                continue
        except ValueError:
            pass
        if src.startswith("//"):
            return "https:" + src
        return urljoin(base_url, src)
    return ""


def _headline_id(heading: Tag) -> str:
    headline = heading.select_one(".mw-headline[id]")
    return str(headline.get("id")) if headline else str(heading.get("id") or "")


def _normal_title(heading: Tag) -> str:
    headline = heading.select_one(".mw-headline")
    return (headline or heading).get_text(" ", strip=True)


def _entry_from_heading(collection: Collection, heading: Tag, group: str = "") -> LoreEntry:
    title = _normal_title(heading)
    anchor = _headline_id(heading)
    url = collection.url + ("#" + quote(anchor, safe="-_.()") if anchor else "")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    image = _image_from_section(heading, collection.url)
    return LoreEntry(
        id=f"{collection.id}:{slug or len(title)}",
        title=title,
        group=group,
        source_url=url,
        image_url=image,
    )


def _parse_heading_entries(collection: Collection, soup: BeautifulSoup) -> list[LoreEntry]:
    patterns: dict[str, re.Pattern[str]] = {
        "scrolls": re.compile(
            r"^(?:scroll\s+\d+|(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))\s+sunken\s+scroll)",
            re.I,
        ),
        "sessions": re.compile(r"^(?:session\s+\d+|bonus\s+track)\b", re.I),
        "logs": re.compile(r"^(?:log\s*\d+|log\.exe)\b", re.I),
    }
    pattern = patterns.get(collection.kind)
    if pattern is None:
        return []
    entries: list[LoreEntry] = []
    for heading in soup.find_all(["h2", "h3", "h4", "h5"]):
        title = _normal_title(heading)
        if pattern.search(title):
            entries.append(_entry_from_heading(collection, heading))
    return entries


def _parse_table_scrolls(collection: Collection, soup: BeautifulSoup) -> list[LoreEntry]:
    entries: list[LoreEntry] = []
    seen: set[str] = set()
    current_group = ""
    heading_groups = {"main", "engineer", "deep cut"}

    for node in soup.find_all(["h2", "h3", "h4", "tr"]):
        if node.name.startswith("h"):
            text = _normal_title(node).strip().lower()
            if text in heading_groups:
                current_group = _normal_title(node)
            continue
        cells = node.find_all(["td", "th"], recursive=False)
        if len(cells) < 2:
            continue
        number = cells[0].get_text(" ", strip=True)
        if not re.fullmatch(r"\d+", number):
            continue
        title_cell = cells[1]
        title = title_cell.get_text(" ", strip=True)
        if not title:
            continue
        key = f"{current_group}:{number}:{title}".lower()
        if key in seen:
            continue
        seen.add(key)
        image_node = title_cell.find("img") or node.find("img")
        image_url = ""
        if image_node:
            src = image_node.get("src") or image_node.get("data-src") or ""
            if src.startswith("//"):
                image_url = "https:" + src
            elif src:
                image_url = urljoin(collection.url, src)
        anchor = ""
        link = title_cell.find("a", href=True)
        if link:
            href = str(link.get("href"))
            if href.startswith("#"):
                anchor = href[1:]
        source = collection.url + ("#" + quote(anchor, safe="-_.()") if anchor else "")
        entries.append(
            LoreEntry(
                id=f"{collection.id}:{current_group.lower().replace(' ', '-')}-{number}",
                title=f"{number}. {title}",
                group=current_group,
                source_url=source,
                image_url=image_url,
            )
        )
    return entries


def fetch_collection(collection: Collection, timeout: int = 25) -> list[dict[str, str]]:
    """Fetch only headings and preview image URLs; full wiki text stays on its source page."""
    response = requests.get(
        WIKI_API,
        params={
            "action": "parse",
            "page": collection.page_title,
            "prop": "text",
            "format": "json",
            "formatversion": 2,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if "error" in payload:
        raise RuntimeError(str(payload["error"].get("info", "The wiki API returned an error.")))
    html = payload.get("parse", {}).get("text", "")
    if not html:
        raise RuntimeError("The wiki returned an empty article.")
    soup = BeautifulSoup(html, "html.parser")

    if collection.kind == "table_scrolls":
        entries = _parse_table_scrolls(collection, soup)
    else:
        entries = _parse_heading_entries(collection, soup)

    # A fallback is useful when a source page changes its heading markup.
    if not entries and collection.kind in {"sessions", "logs"}:
        if collection.kind == "sessions":
            labels = [f"Session {number}" for number in range(1, 11)] + ["Bonus Track"]
        else:
            labels = [f"Log{number:03d}" for number in range(1, 7)] + ["Log.exe"]
        entries = [
            LoreEntry(
                id=f"{collection.id}:fallback-{index}",
                title=label,
                group="",
                source_url=collection.url,
            )
            for index, label in enumerate(labels, start=1)
        ]

    unique: dict[str, LoreEntry] = {}
    for entry in entries:
        unique.setdefault(entry.id, entry)
    return [entry.to_dict() for entry in unique.values()]


def fetch_image_bytes(url: str, timeout: int = 20) -> bytes:
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "")
    if not content_type.startswith("image/"):
        raise ValueError("The source did not return an image.")
    return response.content

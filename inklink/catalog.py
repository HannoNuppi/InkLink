from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Collection:
    id: str
    title: str
    game: str
    kind: str
    page_title: str
    url: str
    description: str


COLLECTIONS: tuple[Collection, ...] = (
    Collection(
        id="sunken-splatoon-1",
        title="Sunken Scrolls",
        game="Splatoon",
        kind="scrolls",
        page_title="List of Sunken Scrolls in Splatoon",
        url="https://splatoonwiki.org/wiki/List_of_Sunken_Scrolls_in_Splatoon",
        description="The original Sunken Scroll collection from Splatoon's single-player campaign.",
    ),
    Collection(
        id="sunken-splatoon-2",
        title="Sunken Scrolls",
        game="Splatoon 2",
        kind="scrolls",
        page_title="List of Sunken Scrolls in Splatoon 2",
        url="https://splatoonwiki.org/wiki/List_of_Sunken_Scrolls_in_Splatoon_2",
        description="Sunken Scrolls from Octo Canyon, including the Sticker Album index where documented.",
    ),
    Collection(
        id="sunken-splatoon-3",
        title="Sunken Scrolls",
        game="Splatoon 3",
        kind="scrolls",
        page_title="List of Sunken Scrolls in Splatoon 3",
        url="https://splatoonwiki.org/wiki/List_of_Sunken_Scrolls_in_Splatoon_3",
        description="Sunken Scrolls from Return of the Mammalians.",
    ),
    Collection(
        id="briny-raiders",
        title="Briny Scrolls",
        game="Splatoon Raiders",
        kind="table_scrolls",
        page_title="List of Briny Scrolls in Splatoon Raiders",
        url="https://splatoonwiki.org/wiki/List_of_Briny_Scrolls_in_Splatoon_Raiders",
        description="Raiders' Briny Scrolls, grouped by Main, Engineer and Deep Cut. The source article is still under construction.",
    ),
    Collection(
        id="oe-chatroom",
        title="Marina's Chatroom",
        game="Octo Expansion",
        kind="sessions",
        page_title="List of chat sessions in Marina's chat room",
        url="https://splatoonwiki.org/wiki/List_of_chat_sessions_in_Marina%27s_chat_room",
        description="Eleven unlockable chat sessions from Marina's CQ-80 chatroom, including the Bonus Track.",
    ),
    Collection(
        id="alterna-logs",
        title="Alterna Logs",
        game="Splatoon 3",
        kind="logs",
        page_title="List of Alterna Logs",
        url="https://splatoonwiki.org/wiki/List_of_Alterna_Logs",
        description="O.R.C.A.'s six numbered logs and the additional Log.exe entry.",
    ),
)

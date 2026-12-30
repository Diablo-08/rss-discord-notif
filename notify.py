import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

STATE_FILE = Path("state.json")
MAX_PER_RUN = 0  # 0 = gửi hết bài mới chưa có trong state.json

BUTTON_EMOJI = {
    "name": "emoji_10",
    "id": "1174377590925041694",
    "animated": False,
}


def clean_url(raw: str) -> str:
    m = re.search(r"https?://[^\s\]\"'<>()]+", raw or "")
    return m.group(0) if m else (raw or "").strip()


RSS_URL = clean_url(os.environ["RSS_URL"])
WEBHOOK_URL = clean_url(os.environ["DISCORD_WEBHOOK_URL"])


def clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def extract_thumb(item: ET.Element) -> str:
    for tag in (
        "{http://search.yahoo.com/mrss/}thumbnail",
        "{http://search.yahoo.com/mrss/}content",
    ):
        el = item.find(tag)
        if el is not None and el.attrib.get("url"):
            return clean_url(el.attrib["url"])

    enc = item.find("enclosure")
    if enc is not None and enc.attrib.get("url"):
        mime = (enc.attrib.get("type") or "").lower()
        if not mime or mime.startswith("image/"):
            return clean_url(enc.attrib["url"])

    blob = (
        (item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or "")
        + " "
        + (item.findtext("description") or "")
        + " "
        + (item.findtext("{http://www.w3.org/2005/Atom}summary") or "")

import html
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RSS_URL = os.environ["RSS_URL"]
WEBHOOK_URL = os.environ["DISCORD_WEBHOOK_URL"]
STATE_FILE = Path("state.json")


def clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def load_seen() -> list[str]:
    if not STATE_FILE.exists():
        return []
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_seen(ids: list[str]) -> None:
    STATE_FILE.write_text(json.dumps(ids[-200:], ensure_ascii=False, indent=2), encoding="utf-8")


def post_discord(title: str, link: str) -> None:
    payload = {"content": f"**{title}**\n{link}"[:2000]}
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def main() -> None:
    req = urllib.request.Request(RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    items = root.findall(".//item")
    if not items:
        items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    seen = load_seen()
    seen_set = set(seen)
    new_entries = []

    for item in reversed(items):
        guid = (item.findtext("guid") or item.findtext("link") or item.findtext("title") or "").strip()
        if not guid or guid in seen_set:
            continue
        title = clean_text(item.findtext("title") or "Bài mới")
        link = (item.findtext("link") or "").strip()
        if not link:
            link_el = item.find("{http://www.w3.org/2005/Atom}link")
            if link_el is not None:
                link = link_el.attrib.get("href", "").strip()
        new_entries.append((guid, title, link))

    for guid, title, link in new_entries:
        post_discord(title, link)
        seen.append(guid)

    if new_entries:
        save_seen(seen)


if __name__ == "__main__":
    main()

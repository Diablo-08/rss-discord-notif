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
MAX_PER_RUN = 20  # Tối đa 20 bài mới mỗi lần chạy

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
    )
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', blob, re.I)
    return clean_url(m.group(1)) if m else ""


SERVER_EMOJI_TAG = "<:emoji_10:1174377590925041694>"

def build_payload(title: str, link: str, desc: str, thumb: str, include_emoji: bool) -> dict:
    clean_link = link.strip() if link else ""
    has_url = clean_link.startswith(("http://", "https://"))

    emoji_prefix = f"{SERVER_EMOJI_TAG} " if include_emoji else ""
    suffix = f"\n\n**{emoji_prefix}[DL-Raw]({clean_link[:512]})**" if has_url else ""
    base_desc = (desc or "")[: max(0, 400 - len(suffix))]

    embed: dict = {
        "title": (title or "Bài mới")[:256],
        "description": f"{base_desc}{suffix}",
        "color": 0x1DA1F2,
    }
    if has_url:
        embed["url"] = clean_link[:512]
    if thumb:
        embed["thumbnail"] = {"url": thumb}

    payload: dict = {"embeds": [embed]}

    if has_url:
        button: dict = {
            "type": 2,
            "style": 5,
            "label": "View",
            "url": clean_link[:512],
        }
        if include_emoji:
            button["emoji"] = BUTTON_EMOJI
        payload["components"] = [{"type": 1, "components": [button]}]

    return payload

def post_discord(title: str, link: str, desc: str, thumb: str, max_retries: int = 5) -> None:
    include_emoji = True
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    for _ in range(max_retries):
        payload = build_payload(title, link, desc, thumb, include_emoji=include_emoji)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(WEBHOOK_URL, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                print("Discord status:", resp.status)
                time.sleep(1.5)
                return
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            if e.code == 429:
                retry_after = float(e.headers.get("Retry-After", "5"))
                if '"retry_after"' in body:
                    try:
                        parsed = json.loads(body)
                        retry_after = max(retry_after, float(parsed.get("retry_after", retry_after)))
                    except Exception:
                        pass
                wait_s = min(max(retry_after, 1.0), 60.0) + 0.5
                print(f"Rate limited (429), sleeping {wait_s:.1f}s...")
                time.sleep(wait_s)
                continue

            # Nếu webhook không dùng được custom emoji của server khác, tự fallback gửi nút View thường
            if e.code == 400 and include_emoji and ("emoji" in body.lower() or "COMPONENT" in body):
                print("Custom emoji rejected by webhook, retrying without emoji...")
                include_emoji = False
                continue

            print("Discord error body:", body[:500])
            raise

    raise RuntimeError("Discord webhook still rate-limited after retries")


def main() -> None:
    req = urllib.request.Request(
        RSS_URL,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw_xml = resp.read()

    root = ET.fromstring(raw_xml)
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")

    seen = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else []
    if not isinstance(seen, list):
        seen = []
    seen_set = set(seen)

    sent = 0
    for it in reversed(items):
        guid = (
            it.findtext("guid")
            or it.findtext("{http://www.w3.org/2005/Atom}id")
            or it.findtext("link")
            or it.findtext("title")
            or ""
        ).strip()
        if not guid or guid in seen_set:
            continue

        title = clean_text(
            it.findtext("title")
            or it.findtext("{http://www.w3.org/2005/Atom}title")
            or "Bài mới"
        )
        link = clean_url(
            it.findtext("link")
            or (
                (it.find("{http://www.w3.org/2005/Atom}link").attrib.get("href", ""))
                if it.find("{http://www.w3.org/2005/Atom}link") is not None
                else ""
            )
        )
        desc = clean_text(
            it.findtext("description")
            or it.findtext("{http://www.w3.org/2005/Atom}summary")
            or ""
        )
        thumb = extract_thumb(it)

        post_discord(title, link, desc, thumb)
        seen.append(guid)
        seen_set.add(guid)
        sent += 1

        if MAX_PER_RUN and sent >= MAX_PER_RUN:
            break

    if sent > 0:
        STATE_FILE.write_text(
            json.dumps(seen[-200:], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("New items sent:", sent)


if __name__ == "__main__":
    main()

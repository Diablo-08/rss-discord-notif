import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEED_URL = os.environ.get("FEED_URL", "https://dl-raw.si/feed/")
WEBHOOK_URL = (
    os.environ.get("WEBHOOK_URL")
    or os.environ.get("DISCORD_WEBHOOK")
    or ""
).strip()
STATE_FILE = Path(os.environ.get("STATE_FILE", "state.json"))
MAX_PER_RUN = int(os.environ.get("MAX_PER_RUN", "20"))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "25"))

SERVER_EMOJI_TAG = "<:emoji_10:1174377590925041694>"
BUTTON_EMOJI = {"id": "1174377590925041694", "name": "emoji_10"}

PING_USER_ID = os.environ.get("PING_USER_ID", "953931608434548787").strip()
WATCH_KEYWORDS = [
    kw.strip()
    for kw in os.environ.get(
        "WATCH_KEYWORDS",
        "ないしょの予習,ガヴリールドロップアウト",
    ).split(",")
    if kw.strip()
]


def fetch_bytes(url: str, accept: str = "*/*") -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": accept,
        },
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        return resp.read()


def local_name(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if tag else ""


def child_text(elem: ET.Element, target: str) -> str:
    target = target.lower()
    for child in elem:
        if local_name(child.tag) == target:
            return "".join(child.itertext()).strip()
    return ""


def extract_thumbnail(raw_html: str) -> str:
    if not raw_html:
        return ""
    match = re.search(r"<img[^>]+src=[\"']([^\"']+)[\"']", raw_html, flags=re.I)
    if not match:
        return ""
    src = html.unescape(match.group(1)).strip()
    if src.startswith("//"):
        src = "https:" + src
    return src if src.startswith(("http://", "https://")) else ""


def extract_summary(raw_html: str, max_len: int = 380) -> str:
    if not raw_html:
        return ""

    text = re.sub(r"<br\s*/?>|</p>|</div>", "\n", raw_html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)

    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]

    meta_lines = []
    summary_lines = []
    skip_mode = False

    for line in lines:
        if re.match(r"^(Pubg File|Rapidgator)$", line, flags=re.I):
            skip_mode = True
            continue

        if line.startswith(("作家：", "ジャンル：", "雑誌・レーベル：")):
            meta_lines.append(line)
            continue

        if skip_mode:
            if re.search(r"\.(rar|zip|7z)\b|rapidgator", line, flags=re.I):
                continue
            if line.startswith(("作品内容:", "あらすじ")) or len(line) >= 35:
                skip_mode = False
                summary_lines.append(re.sub(r"^作品内容:\s*", "", line))
            continue

        summary_lines.append(line)

    picked = summary_lines if summary_lines else meta_lines
    if not picked:
        return ""

    header = " | ".join(meta_lines[:2])
    body = " ".join(picked)
    combined = f"{header}\n{body}" if (header and picked is summary_lines) else body

    if len(combined) <= max_len:
        return combined
    return combined[: max_len - 1].rstrip() + "…"


def parse_items(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []

    for elem in root.iter():
        if local_name(elem.tag) != "item":
            continue

        title = child_text(elem, "title")
        link = child_text(elem, "link")
        guid = child_text(elem, "guid") or link or title
        encoded = child_text(elem, "encoded")
        desc_raw = child_text(elem, "description")
        source_html = encoded or desc_raw

        thumb = extract_thumbnail(source_html)
        summary = extract_summary(source_html, max_len=380)
        if not summary and desc_raw:
            summary = extract_summary(desc_raw, max_len=380)

        items.append(
            {
                "guid": guid,
                "title": title or "Bài mới",
                "link": link,
                "summary": summary,
                "thumb": thumb,
            }
        )

    return items


def load_state() -> list[str]:
    if not STATE_FILE.exists():
        return []
    raw = STATE_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(x) for x in data]
    except json.JSONDecodeError:
        print("Warning: state.json invalid, resetting to []")
    return []


def save_state(seen: list[str]) -> None:
    trimmed = seen[-200:]
    STATE_FILE.write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def matches_watch_keywords(title: str, desc: str) -> bool:
    haystack = f"{title or ''} {desc or ''}".lower()
    return any(kw.lower() in haystack for kw in WATCH_KEYWORDS)


def build_payload(
    title: str,
    link: str,
    desc: str,
    thumb: str,
    include_emoji: bool,
    include_components: bool,
    ping_user: bool = False,
) -> dict:
    clean_link = link.strip() if link else ""
    has_url = clean_link.startswith(("http://", "https://"))

    emoji_prefix = f"{SERVER_EMOJI_TAG} " if include_emoji else ""
    suffix = f"\n\n{emoji_prefix}**[DL-Raw]({clean_link[:512]})**" if has_url else ""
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

    if ping_user and PING_USER_ID:
        payload["content"] = f"<@{PING_USER_ID}> Có bản mới của **ないしょの予習**!"
        payload["allowed_mentions"] = {"users": [PING_USER_ID]}

    if has_url and include_components:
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


def post_webhook(payload: dict) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    for attempt in range(5):
        req = urllib.request.Request(
            WEBHOOK_URL,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "rss-discord-notif/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                if 200 <= resp.status < 300:
                    return
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            if err.code == 429:
                retry_after = 2.0
                try:
                    retry_after = float(json.loads(body).get("retry_after", 2.0))
                except Exception:
                    header_val = err.headers.get("Retry-After")
                    if header_val:
                        retry_after = float(header_val)
                time.sleep(max(0.5, retry_after))
                continue
            if err.code == 400 and payload.get("components"):
                payload = dict(payload)
                payload.pop("components", None)
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                continue
            raise RuntimeError(f"Discord HTTP {err.code}: {body}") from err

    raise RuntimeError("Discord webhook failed after retries")


def main() -> None:
    if not WEBHOOK_URL:
        raise RuntimeError("Missing WEBHOOK_URL environment variable")

    seen = load_state()
    seen_set = set(seen)

    xml_bytes = fetch_bytes(FEED_URL, accept="application/rss+xml, application/xml, */*")
    items = parse_items(xml_bytes)

    new_items = [it for it in items if it["guid"] not in seen_set]
    new_items.reverse()

    batch = new_items[:MAX_PER_RUN]
    sent_count = 0

    for it in batch:
        should_ping = matches_watch_keywords(it["title"], it["summary"])
        payload = build_payload(
            title=it["title"],
            link=it["link"],
            desc=it["summary"],
            thumb=it["thumb"],
            include_emoji=True,
            include_components=True,
            ping_user=should_ping,
        )
        try:
            post_webhook(payload)
        except RuntimeError as exc:
            if "400" in str(exc):
                fallback_payload = build_payload(
                    title=it["title"],
                    link=it["link"],
                    desc=it["summary"],
                    thumb=it["thumb"],
                    include_emoji=False,
                    include_components=False,
                    ping_user=should_ping,
                )
                post_webhook(fallback_payload)
            else:
                raise

        seen.append(it["guid"])
        seen_set.add(it["guid"])
        sent_count += 1
        time.sleep(0.6)

    save_state(seen)
    print(f"Done. Sent {sent_count}/{len(new_items)} new items.")


if __name__ == "__main__":
    main()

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
MAX_PER_RUN = 15


def clean_url(raw: str) -> str:
    m = re.search(r"https?://[^\s\]\"'<>()]+", raw or "")
    return m.group(0) if m else (raw or "").strip()


RSS_URL = clean_url(os.environ["RSS_URL"])
WEBHOOK_URL = clean_url(os.environ["DISCORD_WEBHOOK_URL"])


def clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def post_discord(title: str, link: str, max_retries: int = 5) -> None:
    content = f"**{title}**\n{link}" if link else f"**{title}**"
    payload = {"content": content[:2000]}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    for _ in range(max_retries):
        req = urllib.request.Request(WEBHOOK_URL, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                print("Discord status:", resp.status)
                time.sleep(1.5)
                return
        except urllib.error.HTTPError as e:
            if e.code == 429:
                retry_after = float(e.headers.get("Retry-After", "5"))
                body = e.read().decode("utf-8", errors="ignore")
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
        link = (it.findtext("link") or "").strip()
        if not link:
            el = it.find("{http://www.w3.org/2005/Atom}link")
            link = el.attrib.get("href", "").strip() if el is not None else ""

        post_discord(title, link)
        seen.append(guid)
        seen_set.add(guid)
        sent += 1

        if sent >= MAX_PER_RUN:
            break

    if sent > 0:
        STATE_FILE.write_text(
            json.dumps(seen[-200:], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("New items sent:", sent)


if __name__ == "__main__":
    main()

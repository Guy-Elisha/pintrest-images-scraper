import os
import sys
import time
import hashlib
import argparse
import requests
from urllib.parse import quote_plus
from playwright.sync_api import sync_playwright


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}


def scrape_pinterest(query: str, max_images: int = 50, scroll_count: int = 10,
                      on_status=None, on_image=None) -> list[str]:
    """Use a headless browser to search Pinterest and collect full-res image URLs.

    Args:
        on_status: optional callback(message: str) for status updates.
        on_image: optional callback(url: str) called each time a new image URL is found.
    """
    def _status(msg):
        print(msg)
        if on_status:
            on_status(msg)

    url = f"https://www.pinterest.com/search/pins/?q={quote_plus(query)}&rs=typed"
    image_urls: list[str] = []
    seen: set[str] = set()

    def on_response(response):
        """Capture actual image requests made by the browser."""
        req_url = response.url
        if "i.pinimg.com" in req_url and response.status == 200:
            # Skip tiny icons/avatars
            if "/60x60/" in req_url or "/75x/" in req_url or "/150x/" in req_url:
                return
            # Skip non-image resources
            if not any(req_url.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
                return
            # Upgrade 236x/474x to 736x for better quality
            upgraded = req_url
            for size in ("236x", "474x", "564x"):
                if f"/{size}/" in upgraded:
                    upgraded = upgraded.replace(f"/{size}/", "/736x/")
                    break
            if upgraded not in seen:
                seen.add(upgraded)
                image_urls.append(upgraded)
                if on_image:
                    on_image(upgraded)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=HEADERS["User-Agent"],
        )
        page = context.new_page()
        page.on("response", on_response)

        _status("[*] Loading Pinterest search page...")
        page.goto(url, wait_until="domcontentloaded", timeout=30000)

        # Wait for images to appear
        try:
            page.wait_for_selector("img[src*='pinimg.com']", timeout=15000)
        except Exception:
            _status("[!] No Pinterest images appeared. The page may require login.")
            browser.close()
            return []

        # Give initial images time to load
        time.sleep(2)

        _status("[*] Scrolling to load more images...")
        for i in range(scroll_count):
            if len(image_urls) >= max_images:
                break
            page.evaluate("window.scrollBy(0, window.innerHeight * 2)")
            time.sleep(2)  # Wait for images to actually load
            msg = f"  Scroll {i + 1}/{scroll_count} — {len(image_urls)} images collected"
            print(msg, end="\r")
            if on_status:
                on_status(msg)

        print()
        browser.close()

    return image_urls[:max_images]


def download_images(urls: list[str], output_dir: str, on_progress=None) -> int:
    """Download images to output_dir. Returns count of successfully saved files.

    Args:
        on_progress: optional callback(current: int, total: int, message: str).
    """
    os.makedirs(output_dir, exist_ok=True)
    saved = 0

    for i, url in enumerate(urls, 1):
        ext = os.path.splitext(url.split("?")[0])[-1] or ".jpg"
        name = hashlib.md5(url.encode()).hexdigest()[:10] + ext
        path = os.path.join(output_dir, name)

        if os.path.exists(path):
            msg = f"[{i}/{len(urls)}] Already exists: {name}"
            print(f"  {msg}")
            saved += 1
            if on_progress:
                on_progress(i, len(urls), msg)
            continue

        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            with open(path, "wb") as f:
                f.write(resp.content)
            size_kb = len(resp.content) // 1024
            msg = f"[{i}/{len(urls)}] Saved {name} ({size_kb} KB)"
            print(f"  {msg}")
            saved += 1
        except requests.RequestException as exc:
            msg = f"[{i}/{len(urls)}] Failed: {exc}"
            print(f"  {msg}")

        if on_progress:
            on_progress(i, len(urls), msg)

        time.sleep(0.25)

    return saved


def main():
    parser = argparse.ArgumentParser(description="Scrape Pinterest images by search query")
    parser.add_argument(
        "query",
        nargs="?",
        default="instagram models",
        help='Search query (default: "instagram models")',
    )
    parser.add_argument(
        "-n", "--num",
        type=int,
        default=50,
        help="Max number of images to download (default: 50)",
    )
    parser.add_argument(
        "-o", "--output",
        default="downloads",
        help='Output folder (default: "downloads")',
    )
    parser.add_argument(
        "-s", "--scrolls",
        type=int,
        default=10,
        help="Number of page scrolls to load more images (default: 10)",
    )
    args = parser.parse_args()

    print(f"[*] Searching Pinterest for: {args.query!r}")
    urls = scrape_pinterest(args.query, args.num, args.scrolls)
    print(f"[*] Found {len(urls)} image URLs")

    if not urls:
        print("[!] Nothing to download.")
        sys.exit(1)

    print(f"[*] Downloading to ./{args.output}/")
    count = download_images(urls, args.output)
    print(f"[*] Done — saved {count}/{len(urls)} images")


if __name__ == "__main__":
    main()

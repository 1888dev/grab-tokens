import sys
import json
import time
import random
import hashlib
import argparse
from pathlib import Path
from datetime import datetime

import requests
import numpy as np
import cv2
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BOT_TOKEN = "تحط توكن بوتك"
GUILD_ID = ايدي سيرفر
CHANNEL_ID = ايدي روم

DEFAULT_URL = "https://discord.com/login"
API = "https://discord.com/api/v10"
STATE_FILE = ".qr_watch_state.json"
IMAGES_DIR = "images"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

QR_SELECTORS = [
    'div[class*="qrCode"]',
    'div[class*="qr"] canvas',
    'canvas[class*="qr"]',
    'img[alt*="QR" i]',
    'img[src*="qr" i]',
    '[data-testid*="qr" i]',
    'div[class*="qrCodeContainer"]',
]

QR_TAB_TEXTS = [
    "Log in with QR code",
    "Log in with QR Code",
    "QR code",
    "Scan QR",
]

CAPTCHA_SELECTORS = [
    'iframe[src*="hcaptcha"]',
    'iframe[src*="recaptcha"]',
    'iframe[title*="captcha" i]',
    'div[class*="captcha" i]',
    '#captcha',
    '[data-testid*="captcha" i]',
    'iframe[src*="challenges.cloudflare"]',
]

CAPTCHA_TEXTS = [
    "verify you are human",
    "i'm not a robot",
    "unusual activity",
]


def _captcha_present(page) -> bool:
    for sel in CAPTCHA_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                return True
        except Exception:
            continue
    for txt in CAPTCHA_TEXTS:
        try:
            loc = page.get_by_text(txt, exact=False).first
            if loc.count() > 0 and loc.is_visible():
                return True
        except Exception:
            continue
    return False


def _wait_for_captcha(page, headless: bool) -> None:
    if not _captcha_present(page):
        return
    if headless:
        print("[!] captcha detected but headless mode is on — cannot solve")
        return
    print("[!] captcha detected — solve it in the browser window")
    try:
        page.bring_to_front()
    except Exception:
        pass
    while _captcha_present(page):
        time.sleep(2)
    print("[+] captcha cleared")


def _now() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _find_qr(page):
    for sel in QR_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() == 0:
                continue
            if not loc.is_visible():
                continue
            box = loc.bounding_box()
            if box and box["width"] > 80 and box["height"] > 80:
                return loc
        except Exception:
            continue
    return None


def _click_qr_tab(page) -> bool:
    for txt in QR_TAB_TEXTS:
        try:
            el = page.get_by_text(txt, exact=False).first
            if el.count() > 0 and el.is_visible():
                el.click(timeout=3000)
                page.wait_for_timeout(1500)
                print(f"[*] clicked tab: {txt}")
                return True
        except Exception:
            continue
    return False


def decode_qr(png_bytes: bytes) -> str | None:
    try:
        arr = np.frombuffer(png_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return None
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        detector = cv2.QRCodeDetector()
        data, _, _ = detector.detectAndDecode(gray)
        if not data:
            data, _, _ = detector.detectAndDecode(img)
        return data or None
    except Exception as e:
        print(f"[!] decode error: {e}")
        return None


def pick_image(folder: Path) -> tuple[str, bytes, str]:
    if folder.exists():
        imgs = [p for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
        if imgs:
            path = random.choice(imgs)
            try:
                return path.name, path.read_bytes(), MIME.get(path.suffix.lower(), "image/png")
            except Exception as e:
                print(f"[!] read image failed: {e}")
    return "", b"", ""


def _load_state(base: Path) -> dict:
    f = base / STATE_FILE
    try:
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_state(base: Path, state: dict) -> None:
    try:
        (base / STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass


def prepare_image(blob: bytes) -> bytes:
    try:
        arr = np.frombuffer(blob, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
        if img is None:
            return blob
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
        elif img.shape[2] == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        h, w = img.shape[:2]
        max_h = 96
        scale = max_h / h
        nw = max(1, int(w * scale))
        img = cv2.resize(img, (nw, max_h), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", img)
        return buf.tobytes() if ok else blob
    except Exception as e:
        print(f"[!] image prep failed: {e}")
        return blob


def build_v2_payload(link: str, thumb_name: str) -> dict:
    payload = {
        "flags": 32768,
        "components": [
            {"type": 10, "content": link},
            {
                "type": 17,
                "components": [
                    {
                        "type": 9,
                        "components": [
                            {"type": 10, "content": "**You got a promotion code!**"},
                            {"type": 10, "content": "This gift link is a promotion code.\nClick the button below to claim it."},
                        ],
                        "accessory": {
                            "type": 11,
                            "media": {"url": f"attachment://{thumb_name}"},
                        },
                    },
                    {
                        "type": 1,
                        "components": [
                            {"type": 2, "style": 5, "label": "Claim", "url": link}
                        ],
                    },
                ],
            },
        ],
    }
    return payload


def _headers() -> dict:
    return {"Authorization": f"Bot {BOT_TOKEN}"}


def send_message(channel_id: int, payload: dict, filename: str,
                 blob: bytes, mime: str) -> str | None:
    url = f"{API}/channels/{channel_id}/messages"
    for attempt in range(1, 4):
        try:
            files = {
                "files[0]": (filename, blob, mime),
                "payload_json": (None, json.dumps(payload), "application/json"),
            }
            r = requests.post(url, headers=_headers(), files=files, timeout=30)
            if r.status_code == 429:
                wait = float(r.json().get("retry_after", 2)) if r.text else 2.0
                time.sleep(wait)
                continue
            if r.status_code in (200, 201):
                mid = r.json().get("id")
                print(f"[+] message sent (id={mid})")
                return mid
            print(f"[-] send {r.status_code}: {r.text[:300]}")
            return None
        except requests.RequestException as e:
            print(f"[!] network error (try {attempt}/3): {e}")
            time.sleep(2 * attempt)
    return None


def edit_message(channel_id: int, message_id: str, payload: dict,
                 filename: str, blob: bytes, mime: str) -> bool:
    url = f"{API}/channels/{channel_id}/messages/{message_id}"
    payload = dict(payload)
    payload["attachments"] = [{"id": 0, "filename": filename}]
    for attempt in range(1, 4):
        try:
            files = {
                "files[0]": (filename, blob, mime),
                "payload_json": (None, json.dumps(payload), "application/json"),
            }
            r = requests.patch(url, headers=_headers(), files=files, timeout=30)
            if r.status_code == 429:
                wait = float(r.json().get("retry_after", 2)) if r.text else 2.0
                time.sleep(wait)
                continue
            if r.status_code == 200:
                print("[+] message edited")
                return True
            if r.status_code == 404:
                print("[!] old message missing, sending new one")
                return False
            print(f"[-] edit {r.status_code}: {r.text[:300]}")
            return False
        except requests.RequestException as e:
            print(f"[!] network error (try {attempt}/3): {e}")
            time.sleep(2 * attempt)
    return False


def delete_message(channel_id: int, message_id: str) -> None:
    try:
        requests.delete(f"{API}/channels/{channel_id}/messages/{message_id}",
                        headers=_headers(), timeout=15)
    except Exception:
        pass


def watch(url, out_dir, images_dir, channel_id, headless, width, height,
          poll, interval, timeout_ms):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    img_dir = Path(images_dir)
    img_dir.mkdir(parents=True, exist_ok=True)
    state = _load_state(out)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=3,
        )
        page = context.new_page()
        page.set_default_timeout(timeout_ms)

        print(f"[*] opening: {url}")
        try:
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
        except PWTimeout:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(4000)

        if _find_qr(page) is None:
            _click_qr_tab(page)

        _wait_for_captcha(page, headless)

        print(f"[*] images dir: {img_dir.resolve()}")
        print(f"[*] guild={GUILD_ID} channel={channel_id} interval={interval}s")
        if headless:
            print("[!] headless mode: captcha cannot be solved")

        count = 0
        last_hash = None
        last_push = 0.0

        try:
            while True:
                _wait_for_captcha(page, headless)

                qr = _find_qr(page)
                if qr is None:
                    _click_qr_tab(page)
                    time.sleep(poll)
                    continue

                try:
                    qr_png = qr.screenshot()
                except Exception as e:
                    print(f"[!] screenshot failed: {e}")
                    time.sleep(1)
                    continue

                now = time.time()
                h = hashlib.sha256(qr_png).hexdigest()
                changed = h != last_hash
                forced = interval > 0 and (now - last_push) >= interval
                if not changed and not forced:
                    time.sleep(poll)
                    continue

                link = decode_qr(qr_png)
                if not link:
                    print("[!] decode failed, retry next poll")
                    time.sleep(0.5)
                    continue

                last_hash = h
                last_push = now
                count += 1
                print(f"[*] cycle #{count} {'changed' if changed else 'refresh'}: {link}")

                (out / "latest_qr.png").write_bytes(qr_png)
                (out / "latest_link.txt").write_text(link, encoding="utf-8")

                name, blob, mime = pick_image(img_dir)
                if not name:
                    name, blob, mime = f"qr_{_now()}.png", qr_png, "image/png"
                    print(f"[*] cycle #{count} images folder empty, using QR image")

                blob = prepare_image(blob)
                name = Path(name).stem + "_sq.png"
                mime = "image/png"

                payload = build_v2_payload(link, name)
                mid = state.get("message_id")

                if mid and edit_message(channel_id, str(mid), payload, name, blob, mime):
                    pass
                else:
                    if mid:
                        delete_message(channel_id, str(mid))
                    new_id = send_message(channel_id, payload, name, blob, mime)
                    if new_id:
                        state["message_id"] = new_id
                        _save_state(out, state)

                time.sleep(poll)

        except KeyboardInterrupt:
            print(f"\n[*] stopped. cycles: {count}")
        finally:
            browser.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-u", "--url", default=DEFAULT_URL)
    ap.add_argument("-o", "--out", default="qr_captures")
    ap.add_argument("-i", "--images", default=IMAGES_DIR)
    ap.add_argument("--channel", type=int, default=CHANNEL_ID)
    ap.add_argument("--interval", type=int, default=0)
    ap.add_argument("--poll", type=int, default=1)
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    args = ap.parse_args()

    if BOT_TOKEN == "PUT_BOT_TOKEN_HERE" or not args.channel:
        print("[x] set BOT_TOKEN, GUILD_ID and CHANNEL_ID at the top first")
        sys.exit(1)

    Path(args.images).mkdir(parents=True, exist_ok=True)

    try:
        watch(
            url=args.url, out_dir=args.out, images_dir=args.images,
            channel_id=args.channel, headless=args.headless,
            width=args.width, height=args.height,
            poll=args.poll, interval=args.interval, timeout_ms=60000,
        )
    except Exception as e:
        print(f"[x] error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
import datetime
import io
import json
import os
import random
import re

import gspread
import requests
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

WORKSHEET_NAME = "Links"


def get_credentials():
    creds_raw = os.environ["GOOGLE_CREDENTIALS_JSON"]
    creds_info = json.loads(creds_raw)
    return Credentials.from_service_account_info(creds_info, scopes=SCOPES)


def get_worksheet(creds):
    sheet_id = os.environ["SHEET_ID"]
    client = gspread.authorize(creds)
    return client.open_by_key(sheet_id).worksheet(WORKSHEET_NAME)


def pick_rows(rows, limit: int):
    active = []
    for idx, row in enumerate(rows, start=2):  # fila 1 = capçalera
        status = (row.get("estat") or "").strip().lower()
        url = (row.get("url") or "").strip()
        if status == "actiu" and url:
            last_sent = str(row.get("ultim_enviament") or "").strip()
            active.append((last_sent, idx, row))

    if not active:
        return []

    # Prioritza les que no s'han enviat mai o fa més temps; desempat aleatori
    active.sort(key=lambda item: (item[0] != "", item[0], random.random()))
    return [(idx, row) for _, idx, row in active[:limit]]


def extract_drive_file_id(value: str):
    value = (value or "").strip()
    if not value:
        return None

    for pattern in [r"/d/([a-zA-Z0-9_-]+)", r"[?&]id=([a-zA-Z0-9_-]+)"]:
        match = re.search(pattern, value)
        if match:
            return match.group(1)

    if re.fullmatch(r"[a-zA-Z0-9_-]{20,}", value):
        return value

    return None


def download_drive_image(creds, file_id: str) -> bytes:
    service = build("drive", "v3", credentials=creds)
    request = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def fetch_image_bytes(creds, image_url: str):
    image_url = (image_url or "").strip()
    if not image_url:
        return None

    drive_id = extract_drive_file_id(image_url)
    if drive_id:
        return download_drive_image(creds, drive_id)

    resp = requests.get(
        image_url,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.content


def send_telegram(token, chat_id, caption, creds, image_url, thread_id=None):
    base_payload = {
        "chat_id": chat_id,
        "caption": caption[:1024],
    }
    if thread_id:
        base_payload["message_thread_id"] = int(thread_id)

    image_bytes = None
    if (image_url or "").strip():
        try:
            image_bytes = fetch_image_bytes(creds, image_url)
        except Exception as exc:
            print("Error baixant la imatge:", exc)

    if image_bytes:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            data=base_payload,
            files={"photo": ("image.jpg", image_bytes)},
            timeout=30,
        )
        if resp.ok:
            return
        print("sendPhoto error:", resp.text)

    msg_payload = {
        "chat_id": chat_id,
        "text": caption[:4096],
        "disable_web_page_preview": False,
    }
    if thread_id:
        msg_payload["message_thread_id"] = int(thread_id)

    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json=msg_payload,
        timeout=30,
    )
    resp.raise_for_status()


def main():
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    thread_id = (os.environ.get("TELEGRAM_THREAD_ID") or "").strip() or None
    limit = int((os.environ.get("DAILY_LIMIT") or "10").strip())

    creds = get_credentials()
    ws = get_worksheet(creds)
    rows = ws.get_all_records()

    picked_rows = pick_rows(rows, max(1, limit))
    if not picked_rows:
        print("No hi ha cap fila activa per enviar.")
        return

    headers = ws.row_values(1)
    today = datetime.date.today().isoformat()

    for row_idx, row in picked_rows:
        url = str(row.get("url") or "").strip()
        text = str(row.get("text") or "").strip()
        image_url = str(row.get("imatge_url") or "").strip()

        caption = f"{text}\n\n{url}".strip() if text else url
        send_telegram(token, chat_id, caption, creds, image_url, thread_id=thread_id)

        raw_count = str(row.get("vegades_enviat") or "0").strip()
        count = int(raw_count) + 1 if raw_count.isdigit() else 1

        if "ultim_enviament" in headers:
            col_date = headers.index("ultim_enviament") + 1
            ws.update_cell(row_idx, col_date, today)
        if "vegades_enviat" in headers:
            col_count = headers.index("vegades_enviat") + 1
            ws.update_cell(row_idx, col_count, count)

        print(f"Enviada la fila {row_idx} ({url}).")


if __name__ == "__main__":
    main()
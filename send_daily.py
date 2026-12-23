import datetime
import json
import os
import random
import gspread
import requests
from google.oauth2.service_account import Credentials

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def get_worksheet():
    creds_raw = os.environ["GOOGLE_CREDENTIALS_JSON"]
    sheet_id = os.environ["SHEET_ID"]
    creds_info = json.loads(creds_raw)
    creds = Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(sheet_id).worksheet("Links")


def pick_row(rows):
    active = []
    for idx, row in enumerate(rows, start=2):  # fila 1 = capçalera
        status = (row.get("estat") or "").strip().lower()
        url = (row.get("url") or "").strip()
        if status == "actiu" and url:
            last_sent = (row.get("ultim_enviament") or "").strip()
            active.append((last_sent, idx, row))

    if not active:
        return None

    # Prioritza les que no s'han enviat mai o fa més temps; desempat aleatori
    active.sort(key=lambda item: (item[0] != "", item[0], random.random()))
    _, row_idx, row = active[0]
    return row_idx, row


def send_telegram(token, chat_id, caption, image_url):
    image_url = (image_url or "").strip()
    if image_url:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            data={"chat_id": chat_id, "caption": caption[:1024]},
            files={"photo": (None, image_url)} if False else None,
            json={"chat_id": chat_id, "photo": image_url, "caption": caption[:1024]},
            timeout=30,
        )
        if resp.ok:
            return
    # Fallback a missatge de text si no hi ha imatge o la URL falla
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": caption[:4096],
            "disable_web_page_preview": False,
        },
        timeout=30,
    )
    resp.raise_for_status()


def main():
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]

    ws = get_worksheet()
    rows = ws.get_all_records()
    picked = pick_row(rows)
    if not picked:
        print("No hi ha cap fila activa per enviar.")
        return

    row_idx, row = picked
    url = (row.get("url") or "").strip()
    text = (row.get("text") or "").strip()
    image_url = (row.get("imatge_url") or "").strip()

    caption = f"{text}\n\n{url}".strip() if text else url
    send_telegram(token, chat_id, caption, image_url)

    headers = ws.row_values(1)
    today = datetime.date.today().isoformat()
    count = int(row.get("vegades_enviat") or 0) + 1

    if "ultim_enviament" in headers:
        col_date = headers.index("ultim_enviament") + 1
        ws.update_cell(row_idx, col_date, today)
    if "vegades_enviat" in headers:
        col_count = headers.index("vegades_enviat") + 1
        ws.update_cell(row_idx, col_count, count)

    print(f"Enviada la fila {row_idx} ({url}).")


if __name__ == "__main__":
    main()
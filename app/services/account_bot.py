"""Dedicated long-polling worker for our official bot, not the downloader."""
import json
import os
import time
import urllib.request
from app.services import accounts as a


def telegram(method, payload=None, timeout=15):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as res:
        data = json.load(res)
    if not data.get("ok"):
        raise RuntimeError("Telegram API rejected request")
    return data["result"]


def handle(update):
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    if chat.get("type") != "private" or sender.get("is_bot") or chat.get("id") != sender.get("id"):
        return
    parts = (msg.get("text") or "").split()
    if not parts or parts[0] not in ("/start", "/start@" + os.environ["TELEGRAM_BOT_USERNAME"], "/help"):
        return
    code = None
    if len(parts) == 2 and parts[0].startswith("/start"):
        name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
        code = a.bind_telegram(parts[1], sender["id"], name or "Telegram user")
    if code:
        text = f"MusicCatcher sign-in code: {code}\nEnter it in the MusicCatcher browser window you opened. Expires in 10 minutes. Do not share it."
    else:
        text = "Welcome to MusicCatcher! Open the MusicCatcher sign-in page and choose Telegram to request a login code."
    telegram("sendMessage", {"chat_id": chat["id"], "text": text})


def main():
    a.initialize()
    info = telegram("getMe")
    if info["username"].lower() != os.environ["TELEGRAM_BOT_USERNAME"].lower():
        raise RuntimeError("Bot identity mismatch")
    if telegram("getWebhookInfo").get("url"):
        raise RuntimeError("Bot has an existing webhook; remove it explicitly before polling")
    print("MusicCatcher account bot ready", flush=True)
    offset = None
    while True:
        try:
            params = {"timeout": 25, "allowed_updates": ["message"]}
            if offset is not None:
                params["offset"] = offset
            for update in telegram("getUpdates", params, timeout=35):
                handle(update)
                offset = update["update_id"] + 1
        except Exception as exc:
            # Never print an exception URL: it can contain the bot token.
            print("Account bot retry:", type(exc).__name__, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Account bot startup failed:", type(exc).__name__, flush=True)
        raise SystemExit(1)

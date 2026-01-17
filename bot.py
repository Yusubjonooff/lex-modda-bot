
import re
import requests
from bs4 import BeautifulSoup

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)

BOT_TOKEN = "8160011581:AAH2pVcH0xoiY9pMl9KlM1ysLaE3n9_v5Z0"

DOCS = {
    "KONST": ("Konstitutsiya", "https://lex.uz/uz/docs/-6445145"),
    "JK":    ("Jinoyat kodeksi (JK)", "https://lex.uz/docs/-111453"),
    "MJTK":  ("Ma'muriy javobgarlik kodeksi (MJTK)", "https://lex.uz/docs/-97664"),
    "FK":    ("Fuqarolik kodeksi (FK)", "https://lex.uz/docs/-180552"),
    "MK":    ("Mehnat kodeksi (MK)", "https://lex.uz/docs/-6257288"),
}

HEADERS = {"User-Agent": "Mozilla/5.0"}
MAX_TG = 3800  # Telegram 4096 limitidan xavfsizroq

# ---------- PARSING ----------
def extract_article_number(text: str) -> int | None:
    m = re.search(r"(\d+)\s*[-]?\s*(modda|модда|article)", text.lower())
    return int(m.group(1)) if m else None

def guess_doc_key(text: str) -> str | None:
    t = text.upper()
    if "MJTK" in t: return "MJTK"
    if "JK" in t:   return "JK"
    if "FK" in t:   return "FK"
    if "MK" in t:   return "MK"
    if "KONST" in t or "KONSTIT" in t: return "KONST"
    return None

def normalize_spaces(s: str) -> str:
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()

def extract_from_html_blocks(soup: BeautifulSoup, n: int) -> str | None:
    """
    1-usul: H3/H4 sarlavha topib, keyingi siblindarini keyingi moddagacha yig'ish
    """
    headers = soup.find_all(["h2", "h3", "h4"])
    for h in headers:
        title = h.get_text(" ", strip=True).lower()
        # "123-modda" ni ushlash
        if re.search(rf"\b{n}\s*-\s*modda\b", title) or re.search(rf"\barticle\s+{n}\b", title):
            content_lines = []
            nxt = h.find_next_sibling()

            while nxt:
                nxt_text = nxt.get_text(" ", strip=True)
                nxt_title = nxt_text.lower()

                # Keyingi modda sarlavhasi chiqsa to'xtatamiz
                if nxt.name in ["h2", "h3", "h4"] and (
                    re.search(r"\bmodda\b", nxt_title) or re.search(r"\barticle\b", nxt_title)
                ):
                    break

                if nxt_text:
                    content_lines.append(nxt_text)

                nxt = nxt.find_next_sibling()

            if content_lines:
                return normalize_spaces("\n\n".join(content_lines))
            return None
    return None

def extract_from_full_text_fallback(soup: BeautifulSoup, n: int) -> str | None:
    """
    2-usul: butun sahifa textidan regex orqali n-moddani ajratish (fallback)
    """
    text = soup.get_text("\n")
    text = normalize_spaces(text)

    # start
    start_patterns = [
        rf"\b{n}\s*-\s*modda\b",
        rf"\b{n}\s*-\s*модда\b",
        rf"\barticle\s+{n}\b",
    ]
    # end (next)
    next_patterns = [
        rf"\b{n+1}\s*-\s*modda\b",
        rf"\b{n+1}\s*-\s*модда\b",
        rf"\barticle\s+{n+1}\b",
    ]

    start = None
    for p in start_patterns:
        m = re.search(p, text, flags=re.IGNORECASE)
        if m:
            start = m.end()
            break
    if start is None:
        return None

    end = None
    tail = text[start:]
    for p in next_patterns:
        m2 = re.search(p, tail, flags=re.IGNORECASE)
        if m2:
            end = start + m2.start()
            break

    block = text[start:end].strip() if end else text[start:start+3500].strip()
    block = normalize_spaces(block)

    # Juda qisqa bo'lsa foydasiz
    if len(block) < 10:
        return None
    return block

def fetch_article_text(url: str, n: int) -> str | None:
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    # 1) HTML bloklardan urinamiz
    res = extract_from_html_blocks(soup, n)
    if res:
        return res

    # 2) Fallback: to'liq textdan regex
    return extract_from_full_text_fallback(soup, n)
# ---------- FORMAT ----------
def format_answer(doc_title: str, n: int, body: str, url: str) -> str:
    body = body.strip()
    msg = (
        f"📌 {doc_title}\n\n"
        f"{n}-modda\n\n"
        f"{body}\n\n"
        f"🔗 Manba: {url}"
    )
    # Telegram limitdan oshsa kesamiz
    if len(msg) > MAX_TG:
        msg = msg[:MAX_TG-50] + "\n\n...(davomi qisqartirildi)\n\n" + f"🔗 Manba: {url}"
    return msg

# ---------- BOT HANDLERS ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Modda yozing:\n"
        "✅ Masalan: 1-modda\n"
        "✅ Yoki: JK 169-modda / MJTK 41-modda / FK 15-modda / MK 10-modda\n\n"
        "Agar kodeks yozmasangiz, men tanlataman."
    )

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    n = extract_article_number(text)
    if not n:
        await update.message.reply_text("❌ Modda raqamini topolmadim. Masalan: 2-modda")
        return

    context.user_data["last_article"] = n
    doc_key = guess_doc_key(text)

    if doc_key:
        doc_title, url = DOCS[doc_key]
        try:
            body = fetch_article_text(url, n)
        except Exception:
            body = None

        if not body:
            await update.message.reply_text(f"❌ {doc_title}: {n}-modda topilmadi (yoki sahifa formati o‘zgargan).")
            return

        await update.message.reply_text(format_answer(doc_title, n, body, url))
        return

    keyboard = [
        [
            InlineKeyboardButton(DOCS["KONST"][0], callback_data="DOC:KONST"),
            InlineKeyboardButton(DOCS["JK"][0], callback_data="DOC:JK"),
        ],
        [
            InlineKeyboardButton(DOCS["MJTK"][0], callback_data="DOC:MJTK"),
            InlineKeyboardButton(DOCS["FK"][0], callback_data="DOC:FK"),
        ],
        [InlineKeyboardButton(DOCS["MK"][0], callback_data="DOC:MK")],
    ]

    await update.message.reply_text(
        f"Qaysi hujjatdan {n}-modda kerak?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

async def handle_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    n = context.user_data.get("last_article")
    if not n:
        await q.edit_message_text("Avval modda yozing. Masalan: 2-modda")
        return

    if not q.data or ":" not in q.data:
        await q.edit_message_text("Xatolik. Qayta urinib ko‘ring.")
        return

    key = q.data.split(":", 1)[1]
    if key not in DOCS:
        await q.edit_message_text("Xatolik: noto‘g‘ri hujjat tanlandi.")
        return

    doc_title, url = DOCS[key]

    try:
        body = fetch_article_text(url, n)
    except Exception:
        body = None

    if not body:
        await q.edit_message_text(f"❌ {doc_title}: {n}-modda topilmadi (yoki sahifa formati o‘zgargan).")
        return

    await q.edit_message_text(format_answer(doc_title, n, body, url))

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(handle_choice, pattern=r"^DOC:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.run_polling()

if __name__ == "__main__":
    main()

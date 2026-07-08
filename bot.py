import os
import html
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from openai import AsyncOpenAI
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("bot")

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
ai = AsyncOpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com") if DEEPSEEK_API_KEY else None
MODEL = "deepseek-chat"

MAX_INPUT = 6000  # cap to control cost

STYLE_INSTR = {
    "concise":  "a concise summary in 2-3 sentences",
    "bullets":  "5 short bullet points, each starting with •",
    "detailed": "a clear, detailed summary covering all the main points in 1-2 paragraphs",
}
STYLE_LABEL = {"concise": "📝 Concise", "bullets": "📌 Bullets", "detailed": "📄 Detailed"}

# ============================================================
# Health server
# ============================================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers()
        self.wfile.write(b"Summarizer Bot alive.")
    def do_HEAD(self):
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers()
    def log_message(self, format, *args):
        return

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

# ============================================================
# Summarize
# ============================================================
async def summarize(text: str, style: str) -> str:
    if not ai:
        return None
    instr = STYLE_INSTR.get(style, STYLE_INSTR["concise"])
    try:
        r = await ai.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": "You are a precise summarizer. Output plain text only, no markdown symbols like * or #."},
                {"role": "user", "content": f"Summarize the following text as {instr}.\n\nTEXT:\n{text}"},
            ],
            temperature=0.3, max_tokens=500,
        )
        return r.choices[0].message.content.strip()
    except Exception as e:
        log.error(f"summarize failed: {e}")
        return None

def style_kb(current):
    row = [InlineKeyboardButton(("• " if k == current else "") + STYLE_LABEL[k], callback_data=f"sum:{k}")
           for k in ("concise", "bullets", "detailed")]
    return InlineKeyboardMarkup([row])

async def send_summary(target, context, style):
    src = context.user_data.get("src")
    if not src:
        await target.reply_text("Send me some text first.")
        return
    summary = await summarize(src, style)
    if not summary:
        await target.reply_text("❌ Couldn't summarize right now. Please try again.")
        return
    body = html.escape(summary)
    text = f"✅ <b>Summary ({STYLE_LABEL[style]}):</b>\n\n{body}"
    await target.reply_text(text, parse_mode="HTML", reply_markup=style_kb(style))

# ============================================================
# Handlers
# ============================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📝 *Text Summarizer*\n\n"
        "Paste any long article, document, or notes and I'll give you a clear summary "
        "in seconds. Then tap a button to switch between Concise, Bullet Points, or Detailed.\n\n"
        "Paste your text below 👇",
        parse_mode="Markdown",
    )

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if len(text) < 100:
        await update.message.reply_text("📝 Send a longer text (at least ~100 characters) to summarize.")
        return
    if len(text) > MAX_INPUT:
        text = text[:MAX_INPUT]
        await update.message.reply_text("ℹ️ Text was long — summarizing the first part.")
    context.user_data["src"] = text
    status = await update.message.reply_text("⏳ Summarizing…")
    await send_summary(update.message, context, "concise")
    try:
        await status.delete()
    except Exception:
        pass

async def style_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer("Re-summarizing…")
    style = q.data.split(":", 1)[1]
    await send_summary(q.message, context, style)

# ============================================================
# Main
# ============================================================
def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        log.critical("BOT_TOKEN env var missing!")
        return
    if not ai:
        log.warning("No DEEPSEEK_API_KEY set — summaries will fail.")

    threading.Thread(target=run_health_server, daemon=True).start()

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(style_callback, pattern=r"^sum:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    log.info("Summarizer Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()

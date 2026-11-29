"""
D&D Мастер — Telegram бот
Запуск: python bot.py
"""
import asyncio, json, logging, os, re
from pathlib import Path
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)
from telegram.constants import ParseMode

from deepseek_client import DeepSeekClient
from game_prompts import ONE_SYS
from game_state import (
    load, save, reset, state_text, dice_pool,
    apply_patch, char_summary, inv_summary, party_summary,
    roll_dice,
)

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger(__name__)

# --- config ---
def load_config() -> dict:
    cfg_path = Path(__file__).parent / "config.txt"
    cfg = {}
    if cfg_path.exists():
        for line in cfg_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                cfg[k.strip()] = v.strip()
    # env vars override file
    for k in ["DEEPSEEK_API_KEY", "TELEGRAM_BOT_TOKEN", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]:
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    return cfg

CFG = load_config()
BOT_TOKEN = CFG.get("TELEGRAM_BOT_TOKEN", "")
DS = DeepSeekClient(
    api_key=CFG.get("DEEPSEEK_API_KEY", ""),
    base_url=CFG.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
    model=CFG.get("DEEPSEEK_MODEL", "deepseek-chat"),
)

# ---- helpers ----
def escape_md(text: str) -> str:
    """Escape only *_ for Markdown v1 (safe enough for our output)."""
    return text

def chunk(text: str, size: int = 4000):
    """Split text into chunks <= size chars."""
    while text:
        yield text[:size]
        text = text[size:]

async def send_long(update: Update, text: str, parse_mode=None):
    for part in chunk(text):
        await update.effective_message.reply_text(part, parse_mode=parse_mode)

# ---- state patch parser ----
def parse_state_block(raw: str) -> tuple[str, dict]:
    """Return (narrative_text, patch_dict). Removes ```state block from text."""
    m = re.search(r"```(?:state|json)?\s*([\s\S]*?)```", raw)
    patch = {}
    text = raw
    if m:
        text = raw.replace(m.group(0), "").strip()
        try:
            blob = m.group(1)
            start = blob.find("{"); end = blob.rfind("}") + 1
            patch = json.loads(blob[start:end])
        except Exception as e:
            log.warning("state parse error: %s", e)
    # clean markdown stars/headers from narrative
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"^#{1,3}\s+", "", text, flags=re.MULTILINE)
    return text.strip(), patch

# ---- game turn ----
async def do_turn(uid: int, player_text: str) -> str:
    S = load(uid)
    S["msgs"].append({"role": "user", "content": player_text})
    save(uid, S)

    history = S["msgs"][-12:]
    ctx = state_text(S)
    pool = dice_pool()

    system_prompt = ONE_SYS + f"\n\nТЕКУЩЕЕ СОСТОЯНИЕ:\n{ctx}\n\n{pool}"

    messages = [{"role": "system", "content": system_prompt}]
    for m in history[:-1]:
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": player_text})

    raw = await DS.chat(messages, temperature=0.85, max_tokens=1800)
    text, patch = parse_state_block(raw)

    rolls = [str(r) for r in patch.get("rolls", [])]
    changes = apply_patch(S, patch)

    assistant_msg = ""
    if rolls:
        assistant_msg += "\n".join(f"🎲 {r}" for r in rolls) + "\n\n"
    assistant_msg += text
    S["msgs"].append({"role": "assistant", "content": assistant_msg, "chg": changes, "scene": S.get("scene", "")})
    save(uid, S)

    # Build output for Telegram
    out = []
    if rolls:
        out.append("\n".join(f"🎲 {r}" for r in rolls))
    out.append(text)
    if changes:
        out.append("_" + " · ".join(changes) + "_")

    return "\n\n".join(out)

# ---- command handlers ----
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    text = (
        "⚔️ *Мастер подземелий* — D&D 5e\n\n"
        "Привет, авантюрист! Я твой личный мастер игры на базе DeepSeek.\n\n"
        "Как начать:\n"
        "• /new — начать новую игру\n"
        "• /char — карточка героя\n"
        "• /inv — инвентарь\n"
        "• /party — команда\n"
        "• /roll d20 — бросить кубик\n"
        "• /diary — последние записи дневника\n"
        "• /threads — сюжетные нити\n"
        "• /reset — сбросить всё и начать заново\n\n"
        "Или просто напиши, что делает твой герой — и мастер ответит!"
    )
    if S["ch"].get("name"):
        text += f"\n\nТвой герой: *{S['ch']['name']}*, {S['ch'].get('cls', '?')}, HP {S['ch']['hp']}/{S['ch']['maxHp']}"
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)

async def cmd_new(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    if S["ch"].get("name") or S["msgs"]:
        keyboard = [
            [InlineKeyboardButton("✅ Да, новая игра", callback_data="confirm_new")],
            [InlineKeyboardButton("❌ Отмена", callback_data="cancel_new")],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "У тебя уже есть герой. Начать новую игру?",
            reply_markup=reply_markup
        )
    else:
        await _start_new_game(update, uid)

async def _start_new_game(update_or_query, uid: int):
    S = reset(uid)
    msg = (
        "🎲 *Новая игра*\n\n"
        "Расскажи о своём герое. Можешь написать:\n"
        "• Имя и класс\n"
        "• Мир или сеттинг\n"
        "• Пожелания к сюжету\n\n"
        "Или просто напиши что-нибудь вроде «Начнём» и мастер придумает всё сам!"
    )
    if hasattr(update_or_query, 'message') and update_or_query.message:
        await update_or_query.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)
    elif hasattr(update_or_query, 'edit_message_text'):
        await update_or_query.edit_message_text(msg, parse_mode=ParseMode.MARKDOWN)
    else:
        await update_or_query.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)

async def callback_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    if q.data == "confirm_new":
        await _start_new_game(q, uid)
    elif q.data == "cancel_new":
        await q.edit_message_text("Хорошо, продолжаем текущую игру.")

async def cmd_char(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    await send_long(update, char_summary(S), parse_mode=ParseMode.MARKDOWN)

async def cmd_inv(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    await send_long(update, inv_summary(S), parse_mode=ParseMode.MARKDOWN)

async def cmd_party(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    await send_long(update, party_summary(S), parse_mode=ParseMode.MARKDOWN)

async def cmd_roll(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    expr = args[0] if args else "d20"
    adv = args[1] if len(args) > 1 else ""
    r = roll_dice(expr, adv)
    await update.message.reply_text(f"🎲 {r['text']}")

async def cmd_diary(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    diary = S.get("diary", [])
    if not diary:
        await update.message.reply_text("📖 Дневник пуст.")
        return
    lines = ["📖 *Дневник* (последние записи):"]
    for e in diary[-10:]:
        lines.append(f"• {e['text']}")
    await send_long(update, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)

async def cmd_threads(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    threads = S.get("threads", [])
    if not threads:
        await update.message.reply_text("🧵 Открытых сюжетных нитей нет.")
        return
    lines = ["🧵 *Сюжетные нити:*"]
    for t in threads:
        lines.append(f"• {t}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)

async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("✅ Да, сбросить всё", callback_data="confirm_reset")],
        [InlineKeyboardButton("❌ Отмена", callback_data="cancel_reset")],
    ]
    await update.message.reply_text(
        "⚠️ Это удалит героя, инвентарь, команду и всю историю. Уверен?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def callback_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    if q.data == "confirm_reset":
        reset(uid)
        await q.edit_message_text("✅ Сброшено. Напиши /new чтобы начать заново.")
    elif q.data == "cancel_reset":
        await q.edit_message_text("Отмена.")

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "⚔️ *Команды:*\n\n"
        "/new — новая игра\n"
        "/char — карточка героя\n"
        "/inv — инвентарь\n"
        "/party — команда\n"
        "/roll d20 — бросок (например: /roll 2d6+3)\n"
        "/diary — дневник\n"
        "/threads — сюжетные нити\n"
        "/reset — сбросить игру\n"
        "/help — эта справка\n\n"
        "Просто пиши что делает твой герой — мастер ответит."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)

# ---- main message handler ----
_in_progress: set[int] = set()

async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text or ""
    if not text.strip():
        return
    if uid in _in_progress:
        await update.message.reply_text("⏳ Мастер ещё думает, подожди...")
        return
    _in_progress.add(uid)
    thinking_msg = await update.message.reply_text("🎲 Мастер пишет сцену...")
    try:
        result = await do_turn(uid, text)
        await thinking_msg.delete()
        await send_long(update, result)
    except Exception as e:
        log.error("turn error uid=%s: %s", uid, e, exc_info=True)
        await thinking_msg.edit_text(f"❌ Ошибка: {e}")
    finally:
        _in_progress.discard(uid)

# ---- main ----
def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        print("❌ Укажи TELEGRAM_BOT_TOKEN в config.txt!")
        return

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("char", cmd_char))
    app.add_handler(CommandHandler("inv", cmd_inv))
    app.add_handler(CommandHandler("party", cmd_party))
    app.add_handler(CommandHandler("roll", cmd_roll))
    app.add_handler(CommandHandler("diary", cmd_diary))
    app.add_handler(CommandHandler("threads", cmd_threads))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CallbackQueryHandler(callback_handler, pattern="^(confirm|cancel)_new$"))
    app.add_handler(CallbackQueryHandler(callback_reset, pattern="^(confirm|cancel)_reset$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("🎲 D&D Мастер запущен!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

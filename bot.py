"""
D&D Мастер — Telegram бот с кнопками
"""
import asyncio, json, logging, os, re
from pathlib import Path
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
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
    # env vars override file (strip whitespace from values)
    for k in ["DEEPSEEK_API_KEY", "TELEGRAM_BOT_TOKEN", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]:
        val = os.environ.get(k, "").strip()
        if val:
            cfg[k] = val
    return cfg

CFG = load_config()
BOT_TOKEN = CFG.get("TELEGRAM_BOT_TOKEN", "").strip()

log.info("API KEY (last 6): ...%s", CFG.get("DEEPSEEK_API_KEY", "")[-6:])
log.info("BASE URL: %s", CFG.get("DEEPSEEK_BASE_URL", ""))
log.info("MODEL: %s", CFG.get("DEEPSEEK_MODEL", ""))

DS = DeepSeekClient(
    api_key=CFG.get("DEEPSEEK_API_KEY", "").strip(),
    base_url=CFG.get("DEEPSEEK_BASE_URL", "https://ai.starimg.ru/v1").strip(),
    model=CFG.get("DEEPSEEK_MODEL", "deepseek-v4-pro-0813").strip(),
)

# ---- keyboard helpers ----
def main_keyboard():
    """Постоянная клавиатура внизу."""
    return ReplyKeyboardMarkup(
        [
            ["⚔️ Мой герой", "🎒 Инвентарь", "👥 Команда"],
            ["🎲 Бросить d20", "📖 Дневник", "🧵 Нити сюжета"],
            ["➕ Новая игра", "❓ Помощь"],
        ],
        resize_keyboard=True,
        input_field_placeholder="Что делает твой герой?",
    )

def dice_keyboard():
    """Инлайн кнопки для бросков кубиков."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("d4", callback_data="roll_d4"),
            InlineKeyboardButton("d6", callback_data="roll_d6"),
            InlineKeyboardButton("d8", callback_data="roll_d8"),
            InlineKeyboardButton("d10", callback_data="roll_d10"),
        ],
        [
            InlineKeyboardButton("d12", callback_data="roll_d12"),
            InlineKeyboardButton("d20", callback_data="roll_d20"),
            InlineKeyboardButton("d100", callback_data="roll_d100"),
        ],
        [
            InlineKeyboardButton("2d6", callback_data="roll_2d6"),
            InlineKeyboardButton("2d6+3", callback_data="roll_2d6+3"),
            InlineKeyboardButton("d20+5", callback_data="roll_d20+5"),
        ],
    ])

def confirm_new_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Да, новая игра", callback_data="confirm_new")],
        [InlineKeyboardButton("❌ Отмена", callback_data="cancel_new")],
    ])

def confirm_reset_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Да, сбросить всё", callback_data="confirm_reset")],
        [InlineKeyboardButton("❌ Отмена", callback_data="cancel_reset")],
    ])

def game_action_keyboard():
    """Инлайн подсказки действий после ответа мастера."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎲 Бросить кубик", callback_data="show_dice"),
            InlineKeyboardButton("🧭 Осмотреться", callback_data="action_look"),
        ],
        [
            InlineKeyboardButton("💬 Заговорить с NPC", callback_data="action_talk"),
            InlineKeyboardButton("⚔️ Атаковать", callback_data="action_attack"),
        ],
        [
            InlineKeyboardButton("🏃 Отступить", callback_data="action_flee"),
            InlineKeyboardButton("🎒 Инвентарь", callback_data="show_inv"),
        ],
    ])

# ---- helpers ----
def chunk(text: str, size: int = 4000):
    while text:
        yield text[:size]
        text = text[size:]

async def send_long(update: Update, text: str, parse_mode=None, reply_markup=None):
    parts = list(chunk(text))
    for i, part in enumerate(parts):
        km = reply_markup if i == len(parts) - 1 else None
        await update.effective_message.reply_text(part, parse_mode=parse_mode, reply_markup=km)

# ---- state patch parser ----
def parse_state_block(raw: str) -> tuple:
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
    name = update.effective_user.first_name or "авантюрист"
    text = (
        f"⚔️ *Мастер подземелий* — D&D 5e\n\n"
        f"Привет, {name}! Я твой личный мастер игры на базе DeepSeek.\n\n"
        f"Просто напиши что делает твой герой — и мастер ответит.\n"
        f"Или нажми *➕ Новая игра* чтобы начать приключение!"
    )
    if S["ch"].get("name"):
        text += f"\n\n🧙 Твой герой: *{S['ch']['name']}*, {S['ch'].get('cls', '?')} — HP {S['ch']['hp']}/{S['ch']['maxHp']}"
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_keyboard())

async def cmd_new(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    if S["ch"].get("name") or S["msgs"]:
        await update.effective_message.reply_text(
            f"У тебя уже есть герой *{S['ch'].get('name', '?')}*. Начать новую игру?",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=confirm_new_keyboard()
        )
    else:
        await _start_new_game(update, uid)

async def _start_new_game(update_or_query, uid: int):
    msg = (
        "🎲 *Новая игра*\n\n"
        "Расскажи о своём герое — или просто напиши *«Начнём»* и мастер придумает всё сам!\n\n"
        "Можешь указать:\n"
        "• Имя и класс (например: Торин, гном-воин)\n"
        "• Мир или сеттинг\n"
        "• Пожелания к сюжету"
    )
    if hasattr(update_or_query, 'message') and update_or_query.message:
        await update_or_query.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN, reply_markup=main_keyboard())
    else:
        await update_or_query.edit_message_text(msg, parse_mode=ParseMode.MARKDOWN)

async def cmd_char(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    text = char_summary(S)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎒 Инвентарь", callback_data="show_inv"),
         InlineKeyboardButton("👥 Команда", callback_data="show_party")],
    ])
    await send_long(update, text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

async def cmd_inv(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    await send_long(update, inv_summary(S), parse_mode=ParseMode.MARKDOWN)

async def cmd_party(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S = load(uid)
    await send_long(update, party_summary(S), parse_mode=ParseMode.MARKDOWN)

async def cmd_roll(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.args:
        expr = ctx.args[0]
        adv = ctx.args[1] if len(ctx.args) > 1 else ""
        r = roll_dice(expr, adv)
        await update.message.reply_text(f"🎲 {r['text']}")
    else:
        await update.message.reply_text("Выбери кубик:", reply_markup=dice_keyboard())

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
    await update.message.reply_text(
        "⚠️ Это удалит героя, инвентарь, команду и всю историю. Уверен?",
        reply_markup=confirm_reset_keyboard()
    )

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "⚔️ *Как играть:*\n\n"
        "Просто пиши что делает твой герой — мастер ответит.\n\n"
        "*Кнопки:*\n"
        "⚔️ Мой герой — статы и характер\n"
        "🎒 Инвентарь — вещи\n"
        "👥 Команда — спутники\n"
        "🎲 Бросить d20 — кубики\n"
        "📖 Дневник — история\n"
        "🧵 Нити сюжета — активные линии\n"
        "➕ Новая игра — начать заново\n\n"
        "*Команды:*\n"
        "/roll 2d6+3 — бросок с формулой\n"
        "/reset — полный сброс"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_keyboard())

# ---- callback handler ----
async def callback_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    data = q.data

    if data == "confirm_new":
        reset(uid)
        await _start_new_game(q, uid)
    elif data == "cancel_new":
        await q.edit_message_text("Хорошо, продолжаем текущую игру.")
    elif data == "confirm_reset":
        reset(uid)
        await q.edit_message_text("✅ Сброшено. Нажми *➕ Новая игра* чтобы начать!", parse_mode=ParseMode.MARKDOWN)
    elif data == "cancel_reset":
        await q.edit_message_text("Отмена.")
    elif data == "show_dice":
        await q.message.reply_text("Выбери кубик:", reply_markup=dice_keyboard())
    elif data == "show_inv":
        S = load(uid)
        await q.message.reply_text(inv_summary(S), parse_mode=ParseMode.MARKDOWN)
    elif data == "show_party":
        S = load(uid)
        await q.message.reply_text(party_summary(S), parse_mode=ParseMode.MARKDOWN)
    elif data.startswith("roll_"):
        expr = data[5:]
        r = roll_dice(expr)
        await q.message.reply_text(f"🎲 {r['text']}")
    elif data.startswith("action_"):
        actions = {
            "action_look": "Осматриваюсь вокруг и изучаю обстановку.",
            "action_talk": "Пытаюсь заговорить с ближайшим персонажем.",
            "action_attack": "Атакую!",
            "action_flee": "Пытаюсь отступить и найти укрытие.",
        }
        action_text = actions.get(data, "")
        if action_text:
            await q.message.reply_text(f"_{action_text}_", parse_mode=ParseMode.MARKDOWN)
            if uid not in _in_progress:
                await _process_turn(q.message, uid, action_text)

# ---- main message handler ----
_in_progress: set = set()

async def _process_turn(message, uid: int, text: str):
    _in_progress.add(uid)
    thinking_msg = await message.reply_text("🎲 Мастер пишет сцену...")
    try:
        result = await do_turn(uid, text)
        await thinking_msg.delete()
        # Send with action buttons
        parts = list(chunk(result))
        for i, part in enumerate(parts):
            if i == len(parts) - 1:
                await message.reply_text(part, parse_mode=ParseMode.MARKDOWN, reply_markup=game_action_keyboard())
            else:
                await message.reply_text(part, parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        log.error("turn error uid=%s: %s", uid, e, exc_info=True)
        await thinking_msg.edit_text(f"❌ Ошибка: {e}")
    finally:
        _in_progress.discard(uid)

async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text or ""

    # Handle keyboard button presses
    if text == "⚔️ Мой герой":
        await cmd_char(update, ctx); return
    if text == "🎒 Инвентарь":
        await cmd_inv(update, ctx); return
    if text == "👥 Команда":
        await cmd_party(update, ctx); return
    if text == "🎲 Бросить d20":
        await update.message.reply_text("Выбери кубик:", reply_markup=dice_keyboard()); return
    if text == "📖 Дневник":
        await cmd_diary(update, ctx); return
    if text == "🧵 Нити сюжета":
        await cmd_threads(update, ctx); return
    if text == "➕ Новая игра":
        await cmd_new(update, ctx); return
    if text == "❓ Помощь":
        await cmd_help(update, ctx); return

    if not text.strip(): return

    if uid in _in_progress:
        await update.message.reply_text("⏳ Мастер ещё думает, подожди...")
        return

    await _process_turn(update.message, uid, text)

# ---- main ----
def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        print("❌ Укажи TELEGRAM_BOT_TOKEN в config.txt или переменных окружения!")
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
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("🎲 D&D Мастер запущен!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

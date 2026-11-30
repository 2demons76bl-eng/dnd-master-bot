"""D&D Мастер — Telegram бот"""
import asyncio, json, logging, os, re
from pathlib import Path
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)
from telegram.constants import ParseMode
from game_state import (
    load, save, reset, state_text, apply_patch, roll_dice, dice_pool,
    char_summary, inv_summary, party_summary,
    build_inv_context, build_party_context, build_world_context, build_context_reminder
)
from game_prompts import build_system_prompt
from deepseek_client import DeepSeekClient

from deepseek_client import DeepSeekClient
from game_prompts import build_system_prompt
from game_state import (
    load, save, reset, state_text, dice_pool,
    apply_patch, char_summary, inv_summary, party_summary,
    roll_dice,
)

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger(__name__)

# ── config ──────────────────────────────────────────────
def load_config() -> dict:
    cfg_path = Path(__file__).parent / "config.txt"
    cfg = {}
    if cfg_path.exists():
        for line in cfg_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                cfg[k.strip()] = v.strip()
    for k in ["DEEPSEEK_API_KEY", "TELEGRAM_BOT_TOKEN", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]:
        val = os.environ.get(k, "").strip()
        if val:
            cfg[k] = val
    return cfg

CFG = load_config()
BOT_TOKEN = CFG.get("TELEGRAM_BOT_TOKEN", "").strip()
log.info("API KEY ends: ...%s", CFG.get("DEEPSEEK_API_KEY", "")[-6:])
log.info("BASE URL: %s  MODEL: %s", CFG.get("DEEPSEEK_BASE_URL"), CFG.get("DEEPSEEK_MODEL"))

DS = DeepSeekClient(
    api_key=CFG.get("DEEPSEEK_API_KEY", "").strip(),
    base_url=CFG.get("DEEPSEEK_BASE_URL", "https://ai.starimg.ru/v1").strip(),
    model=CFG.get("DEEPSEEK_MODEL", "deepseek-v4-pro-0813").strip(),
)

# ── labels ──────────────────────────────────────────────
EVENT_LABELS = {
    "rare":     "🌙 Редкие (раз в 5-8 ходов)",
    "normal":   "☁️ Средние (раз в 3-4 хода)",
    "frequent": "⚡ Частые (каждые 1-2 хода)",
    "chaos":    "🌪 Хаос (в любой момент)",
}
DICE_SYS_LABELS = {
    "auto": "🎲 С кубиками (мастер решает когда)",
    "none": "📜 Без кубиков (нарративно)",
}
NARR_LABELS = {
    "literary":   "📖 Литературный",
    "normal":     "💬 Обычный",
    "colloquial": "🗣 Бытовой",
    "crude":      "🔞 Грубый",
}
LIMB_LABELS = {
    True:  "🩸 Включено",
    False: "🚫 Выключено",
}
RATING_LABELS = {
    "0+":   "🟢 0+ — семейное",
    "16+":  "🟡 16+ — тёмные темы",
    "18+":  "🔴 18+ — взрослое",
    "21+":  "🔞 21+ — без цензуры",
    "gore": "💀 GORE — жесть и ужас",
}
DYNAMIC_LABELS = {
    "balanced":  "⚖️ Баланс",
    "action":    "💥 Экшен",
    "narrative": "📜 Нарратив",
    "horror":    "👁 Хоррор",
    "sandbox":   "🗺 Песочница",
}
DIFF_LABELS = {
    "easy":   "😌 Лёгкая",
    "normal": "⚔️ Нормальная",
    "hard":   "🔥 Сложная",
    "brutal": "💀 Брутал / Iron Man",
}

# ── keyboards ────────────────────────────────────────────
def main_kb():
    return ReplyKeyboardMarkup([
        ["⚔️ Мой герой", "🎒 Инвентарь", "👥 Союзники"],
        ["🎲 Бросить кубик", "📖 Дневник", "🧵 Нити сюжета"],
        ["➕ Новая игра", "⚙️ Настройки", "❓ Помощь"],
    ], resize_keyboard=True, input_field_placeholder="Что делает твой герой?")

def dice_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("d4",  callback_data="roll_d4"),
         InlineKeyboardButton("d6",  callback_data="roll_d6"),
         InlineKeyboardButton("d8",  callback_data="roll_d8"),
         InlineKeyboardButton("d10", callback_data="roll_d10")],
        [InlineKeyboardButton("d12", callback_data="roll_d12"),
         InlineKeyboardButton("d20", callback_data="roll_d20"),
         InlineKeyboardButton("d100",callback_data="roll_d100")],
        [InlineKeyboardButton("2d6",   callback_data="roll_2d6"),
         InlineKeyboardButton("2d6+3", callback_data="roll_2d6+3"),
         InlineKeyboardButton("d20+5", callback_data="roll_d20+5")],
    ])

def action_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🧭 Осмотреться",    callback_data="act_look"),
         InlineKeyboardButton("💬 Говорить с NPC", callback_data="act_talk")],
        [InlineKeyboardButton("⚔️ Атаковать",      callback_data="act_attack"),
         InlineKeyboardButton("🏃 Отступить",      callback_data="act_flee")],
        [InlineKeyboardButton("🎲 Бросить кубик",  callback_data="show_dice"),
         InlineKeyboardButton("🎒 Инвентарь",      callback_data="show_inv")],
    ])

def rating_kb(current: str):
    rows = []
    for k, label in RATING_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_rating_{k}")])
    return InlineKeyboardMarkup(rows)

def dynamic_kb(current: str):
    rows = []
    for k, label in DYNAMIC_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_dyn_{k}")])
    return InlineKeyboardMarkup(rows)

def diff_kb(current: str):
    rows = []
    for k, label in DIFF_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_diff_{k}")])
    return InlineKeyboardMarkup(rows)

def narr_kb(current: str):
    rows = []
    for k, label in NARR_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_narr_{k}")])
    return InlineKeyboardMarkup(rows)

def limb_kb(current: bool):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(("✅ " if current else "") + "🩸 Включить отрубание конечностей",
                              callback_data="set_limb_true")],
        [InlineKeyboardButton(("✅ " if not current else "") + "🚫 Выключить",
                              callback_data="set_limb_false")],
    ])

def events_kb(current: str):
    rows = []
    for k, label in EVENT_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_ev_{k}")])
    return InlineKeyboardMarkup(rows)

def dice_sys_kb(current: str):
    rows = []
    for k, label in DICE_SYS_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_dice_{k}")])
    return InlineKeyboardMarkup(rows)

def narr_kb(current: str):
    rows = []
    for k, label in NARR_LABELS.items():
        mark = "✅ " if k == current else ""
        rows.append([InlineKeyboardButton(mark + label, callback_data=f"set_narr_{k}")])
    return InlineKeyboardMarkup(rows)

def settings_kb(opts: dict):
    r  = RATING_LABELS.get(opts.get("rating","18+"), "?")
    d  = DYNAMIC_LABELS.get(opts.get("dynamic","balanced"), "?")
    df = DIFF_LABELS.get(opts.get("diff","normal"), "?")
    ev = EVENT_LABELS.get(opts.get("events","normal"), "?")
    ds = DICE_SYS_LABELS.get(opts.get("dice_sys","auto"), "?")
    nr = NARR_LABELS.get(opts.get("narr_style","normal"), "?")
    lb = "🩸 Вкл" if opts.get("limb_loss") else "🚫 Выкл"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"Рейтинг: {r}",                 callback_data="open_rating")],
        [InlineKeyboardButton(f"Динамика: {d}",                callback_data="open_dynamic")],
        [InlineKeyboardButton(f"Сложность: {df}",              callback_data="open_diff")],
        [InlineKeyboardButton(f"События: {ev}",                callback_data="open_events")],
        [InlineKeyboardButton(f"Кубики: {ds}",                 callback_data="open_dice_sys")],
        [InlineKeyboardButton(f"Стиль: {nr}",                  callback_data="open_narr")],
        [InlineKeyboardButton(f"Конечности: {lb}",             callback_data="open_limb")],
        [InlineKeyboardButton("✅ Готово",                      callback_data="settings_done")],
    ])

def newgame_start_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚙️ Настроить параметры игры", callback_data="newgame_settings")],
        [InlineKeyboardButton("▶️ Начать с настройками по умолчанию", callback_data="newgame_go")],
    ])

def confirm_new_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Да, новая игра", callback_data="confirm_new")],
        [InlineKeyboardButton("❌ Отмена",         callback_data="cancel_new")],
    ])

def confirm_reset_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Да, сбросить всё", callback_data="confirm_reset")],
        [InlineKeyboardButton("❌ Отмена",           callback_data="cancel_reset")],
    ])

# ── helpers ──────────────────────────────────────────────
def chunk(text: str, size: int = 4000):
    while text:
        yield text[:size]
        text = text[size:]

async def send_long(update: Update, text: str, parse_mode=None, reply_markup=None):
    parts = list(chunk(text))
    for i, part in enumerate(parts):
        km = reply_markup if i == len(parts)-1 else None
        await update.effective_message.reply_text(part, parse_mode=parse_mode, reply_markup=km)

def parse_state_block(raw: str):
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
            log.warning("state parse: %s", e)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"^#{1,3}\s+", "", text, flags=re.MULTILINE)
    return text.strip(), patch

def opts_summary(opts: dict) -> str:
    r  = RATING_LABELS.get(opts.get("rating","18+"), "?")
    d  = DYNAMIC_LABELS.get(opts.get("dynamic","balanced"), "?")
    df = DIFF_LABELS.get(opts.get("diff","normal"), "?")
    ev = EVENT_LABELS.get(opts.get("events","normal"), "?")
    ds = DICE_SYS_LABELS.get(opts.get("dice_sys","auto"), "?")
    nr = NARR_LABELS.get(opts.get("narr_style","normal"), "?")
    lb = "🩸 Вкл" if opts.get("limb_loss") else "🚫 Выкл"
    return (f"Рейтинг: {r}\nДинамика: {d}\nСложность: {df}\n"
            f"События: {ev}\nКубики: {ds}\nСтиль: {nr}\nКонечности: {lb}")

# ── game turn ─────────────────────────────────────────────
async def do_turn(uid: int, player_text: str) -> str:
    S = load(uid)
    S["msgs"].append({"role": "user", "content": player_text})

    # Счётчик сообщений
    S["msg_count"] = S.get("msg_count", 0) + 1
    save(uid, S)

    history = S["msgs"][-12:]
    ctx   = state_text(S)
    pool  = dice_pool()
    opts  = S.get("opts", {})
    sys_p = build_system_prompt(opts)

    # Каждое 3-е сообщение добавляем напоминание о контексте
    reminder = ""
    if S["msg_count"] % 3 == 0:
        reminder = "\n\n" + build_context_reminder(S)

    system_prompt = sys_p + f"\n\nТЕКУЩЕЕ СОСТОЯНИЕ:\n{ctx}\n\n{pool}{reminder}"

    messages = [{"role": "system", "content": system_prompt}]
    for m in history[:-1]:
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": player_text})

    raw = await DS.chat(messages, temperature=0.85, max_tokens=1800)
    text, patch = parse_state_block(raw)

    rolls   = [str(r) for r in patch.get("rolls", [])]
    changes = apply_patch(S, patch)

    assistant_msg = ("".join(f"🎲 {r}\n" for r in rolls) + "\n" if rolls else "") + text
    S["msgs"].append({"role": "assistant", "content": assistant_msg, "chg": changes, "scene": S.get("scene","")})
    save(uid, S)

    out = []
    if rolls: out.append("\n".join(f"🎲 {r}" for r in rolls))
    out.append(text)
    if changes: out.append("_" + " · ".join(changes) + "_")
    return "\n\n".join(out)

# ── turn processor ────────────────────────────────────────
_in_progress: set = set()

async def _process_turn(message, uid: int, text: str):
    _in_progress.add(uid)
    thinking = await message.reply_text("🎲 Мастер пишет сцену...")
    try:
        result = await do_turn(uid, text)
        await thinking.delete()
        parts = list(chunk(result))
        for i, part in enumerate(parts):
            km = action_kb() if i == len(parts)-1 else None
            await message.reply_text(part, parse_mode=ParseMode.MARKDOWN, reply_markup=km)
    except Exception as e:
        log.error("turn uid=%s: %s", uid, e, exc_info=True)
        await thinking.edit_text(f"❌ Ошибка: {e}")
    finally:
        _in_progress.discard(uid)

# ── commands ──────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    S    = load(uid)
    name = update.effective_user.first_name or "авантюрист"
    text = (
        f"⚔️ *Мастер подземелий* — D&D 5e\n\n"
        f"Привет, {name}! Я твой личный мастер игры на базе DeepSeek V4 Pro.\n\n"
        f"Просто напиши что делает твой герой — и мастер ответит.\n"
        f"Или нажми *➕ Новая игра* чтобы начать приключение!"
    )
    if S["ch"].get("name"):
        o = S.get("opts", {})
        text += (f"\n\n🧙 Герой: *{S['ch']['name']}*, {S['ch'].get('cls','?')} "
                 f"— HP {S['ch']['hp']}/{S['ch']['maxHp']}\n"
                 f"⚙️ {opts_summary(o)}")
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_kb())

async def cmd_new(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    S   = load(uid)
    if S["ch"].get("name") or S["msgs"]:
        await update.effective_message.reply_text(
            f"У тебя уже есть герой *{S['ch'].get('name','?')}*. Начать новую игру?",
            parse_mode=ParseMode.MARKDOWN, reply_markup=confirm_new_kb())
    else:
        await _show_newgame_menu(update.effective_message, uid)

async def _show_newgame_menu(message, uid: int):
    S = load(uid)
    opts = S.get("opts", {"rating":"18+","dynamic":"balanced","diff":"normal"})
    text = (
        "🎲 *Новая игра*\n\n"
        f"Текущие настройки:\n{opts_summary(opts)}\n\n"
        "Настрой параметры или сразу начинай!"
    )
    await message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=newgame_start_kb())

async def cmd_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    S    = load(uid)
    opts = S.get("opts", {"rating":"18+","dynamic":"balanced","diff":"normal"})
    await update.effective_message.reply_text(
        f"⚙️ *Настройки игры*\n\n{opts_summary(opts)}",
        parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

async def cmd_char(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    S = load(update.effective_user.id)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🎒 Инвентарь", callback_data="show_inv"),
        InlineKeyboardButton("👥 Союзники",  callback_data="show_party"),
    ]])
    await send_long(update, char_summary(S), parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

async def cmd_inv(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await send_long(update, inv_summary(load(update.effective_user.id)), parse_mode=ParseMode.MARKDOWN)

async def cmd_party(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await send_long(update, party_summary(load(update.effective_user.id)), parse_mode=ParseMode.MARKDOWN)

async def cmd_roll(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.args:
        r = roll_dice(ctx.args[0], ctx.args[1] if len(ctx.args) > 1 else "")
        await update.message.reply_text(f"🎲 {r['text']}")
    else:
        await update.message.reply_text("Выбери кубик:", reply_markup=dice_kb())

async def cmd_diary(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    S = load(update.effective_user.id)
    diary = S.get("diary", [])
    if not diary:
        await update.message.reply_text("📖 Дневник пуст."); return
    lines = ["📖 *Дневник* (последние записи):"] + [f"• {e['text']}" for e in diary[-10:]]
    await send_long(update, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)

async def cmd_threads(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    S = load(update.effective_user.id)
    threads = S.get("threads", [])
    if not threads:
        await update.message.reply_text("🧵 Открытых сюжетных нитей нет."); return
    lines = ["🧵 *Сюжетные нити:*"] + [f"• {t}" for t in threads]
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)

async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "⚠️ Это удалит героя, инвентарь, команду и всю историю. Уверен?",
        reply_markup=confirm_reset_kb())

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "⚔️ *Как играть:*\n\n"
        "Просто пиши что делает твой герой.\n\n"
        "*Кнопки:*\n"
        "⚔️ Мой герой — статы\n🎒 Инвентарь\n👥 Союзники\n"
        "🎲 Бросить кубик\n📖 Дневник\n🧵 Нити сюжета\n"
        "➕ Новая игра\n⚙️ Настройки — рейтинг, динамика, сложность\n\n"
        "*Команды:*\n/roll 2d6+3 — бросок с формулой\n/reset — полный сброс"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_kb())

# ── callback handler ──────────────────────────────────────
async def callback_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    await q.answer()
    uid  = update.effective_user.id
    data = q.data
    S    = load(uid)
    opts = S.setdefault("opts", {"rating":"18+","dynamic":"balanced","diff":"normal"})

    # ── new game flow ──
    if data == "confirm_new":
        reset(uid)
        await q.edit_message_text("✅ Старая игра удалена.")
        await _show_newgame_menu(q.message, uid)

    elif data == "cancel_new":
        await q.edit_message_text("Хорошо, продолжаем текущую игру.")

    elif data == "newgame_settings":
        await q.edit_message_text(
            f"⚙️ *Настрой игру*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data == "newgame_go":
        await q.edit_message_text(
            "🎲 *Новая игра началась!*\n\n"
            f"{opts_summary(opts)}\n\n"
            "Расскажи о своём герое — или просто напиши «Начнём» и мастер придумает всё сам!",
            parse_mode=ParseMode.MARKDOWN)

    elif data == "settings_done":
        await q.edit_message_text(
            f"✅ Настройки сохранены.\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN)

    # ── settings menus ──
    elif data == "open_rating":
        await q.edit_message_text(
            "🔞 *Выбери рейтинг контента:*\n\n"
            "0+ — семейное, без насилия\n"
            "16+ — тёмные темы, кровь, смерть\n"
            "18+ — взрослые темы, жестокость, эротика\n"
            "21+ — без цензуры\n"
            "GORE — телесный ужас и хоррор",
            parse_mode=ParseMode.MARKDOWN, reply_markup=rating_kb(opts.get("rating","18+")))

    elif data == "open_dynamic":
        await q.edit_message_text(
            "💥 *Выбери динамику:*\n\n"
            "Баланс — исследование + социалка + экшен\n"
            "Экшен — постоянное движение и конфликты\n"
            "Нарратив — история, персонажи, медленный темп\n"
            "Хоррор — напряжение, паранойя, монстры\n"
            "Песочница — мир живёт сам, нет правильного пути",
            parse_mode=ParseMode.MARKDOWN, reply_markup=dynamic_kb(opts.get("dynamic","balanced")))

    elif data == "open_diff":
        await q.edit_message_text(
            "⚔️ *Выбери сложность:*\n\n"
            "Лёгкая — сниженные КС, герой не умирает с 0 HP\n"
            "Нормальная — правила D&D 5e как есть\n"
            "Сложная — высокие КС, тактичные враги, смерть\n"
            "Брутал — смерть с первого провала, без шансов",
            parse_mode=ParseMode.MARKDOWN, reply_markup=diff_kb(opts.get("diff","normal")))

    elif data == "open_events":
        await q.edit_message_text(
            "⚡ *Частота случайных событий:*\n\n"
            "🌙 Редкие — мир спокоен, события редки (раз в 5–8 ходов)\n"
            "☁️ Средние — живой мир, события каждые 3–4 хода\n"
            "⚡ Частые — постоянное давление, каждые 1–2 хода\n"
            "🌪 Хаос — событие может случиться в любой момент",
            parse_mode=ParseMode.MARKDOWN, reply_markup=events_kb(opts.get("events","normal")))

    elif data == "open_dice_sys":
        await q.edit_message_text(
            "🎲 *Система кубиков:*\n\n"
            "С кубиками — мастер сам решает когда бросать, исходы жёсткие по сложности\n"
            "Без кубиков — нарративный режим, мастер определяет исход по логике",
            parse_mode=ParseMode.MARKDOWN, reply_markup=dice_sys_kb(opts.get("dice_sys","auto")))

    elif data == "open_narr":
        await q.edit_message_text(
            "📖 *Стиль повествования:*\n\n"
            "Литературный — богатый язык, метафоры, художественность\n"
            "Обычный — чёткий и ясный, без излишеств\n"
            "Бытовой — разговорный, просторечия, живые NPC\n"
            "Грубый — прямолинейный, мат уместен, мир без прикрас",
            parse_mode=ParseMode.MARKDOWN, reply_markup=narr_kb(opts.get("narr_style","normal")))

    elif data == "open_limb":
        await q.edit_message_text(
            "🩸 *Отрубание конечностей:*\n\n"
            "Если включено — мастер отслеживает состояние каждой конечности.\n"
            "Травмы дают реальные штрафы: отрубленная рука = нельзя держать щит,\n"
            "потерянный палец = помеха к стрельбе из лука, сломанная нога = нельзя бежать.\n"
            "Болезни тоже накладывают эффекты.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=limb_kb(opts.get("limb_loss", False)))

    # ── setting values ──
    elif data.startswith("set_rating_"):
        opts["rating"] = data[len("set_rating_"):]
        save(uid, S)
        await q.edit_message_text(
            f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data.startswith("set_dyn_"):
        opts["dynamic"] = data[len("set_dyn_"):]
        save(uid, S)
        await q.edit_message_text(
            f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data.startswith("set_diff_"):
        opts["diff"] = data[len("set_diff_"):]
        save(uid, S)
        await q.edit_message_text(
            f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data.startswith("set_ev_"):
        opts["events"] = data[len("set_ev_"):]
        save(uid, S)
        await q.edit_message_text(
            f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data.startswith("set_dice_"):
        opts["dice_sys"] = data[len("set_dice_"):]
        save(uid, S)
        await q.edit_message_text(f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data.startswith("set_narr_"):
        opts["narr_style"] = data[len("set_narr_"):]
        save(uid, S)
        await q.edit_message_text(f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    elif data in ("set_limb_true", "set_limb_false"):
        opts["limb_loss"] = (data == "set_limb_true")
        save(uid, S)
        await q.edit_message_text(f"⚙️ *Настройки*\n\n{opts_summary(opts)}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=settings_kb(opts))

    # ── reset ──
    elif data == "confirm_reset":
        reset(uid)
        await q.edit_message_text("✅ Сброшено. Нажми *➕ Новая игра*!", parse_mode=ParseMode.MARKDOWN)
    elif data == "cancel_reset":
        await q.edit_message_text("Отмена.")

    # ── dice ──
    elif data == "show_dice":
        await q.message.reply_text("Выбери кубик:", reply_markup=dice_kb())
    elif data.startswith("roll_"):
        r = roll_dice(data[5:])
        await q.message.reply_text(f"🎲 {r['text']}")

    # ── info ──
    elif data == "show_inv":
        await q.message.reply_text(inv_summary(S), parse_mode=ParseMode.MARKDOWN)
    elif data == "show_party":
        await q.message.reply_text(party_summary(S), parse_mode=ParseMode.MARKDOWN)

    # ── quick actions ──
    elif data.startswith("act_"):
        actions = {
            "act_look":   "Осматриваюсь вокруг и изучаю обстановку.",
            "act_talk":   "Пытаюсь заговорить с ближайшим персонажем.",
            "act_attack": "Атакую!",
            "act_flee":   "Пытаюсь отступить и найти укрытие.",
        }
        action_text = actions.get(data, "")
        if action_text and uid not in _in_progress:
            await q.message.reply_text(f"_{action_text}_", parse_mode=ParseMode.MARKDOWN)
            await _process_turn(q.message, uid, action_text)

# ── message handler ───────────────────────────────────────
async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    text = update.message.text or ""

    btn_map = {
        "⚔️ Мой герой":     cmd_char,
        "🎒 Инвентарь":     cmd_inv,
        "👥 Союзники":      cmd_party,
        "📖 Дневник":       cmd_diary,
        "🧵 Нити сюжета":   cmd_threads,
        "❓ Помощь":        cmd_help,
    }
    if text in btn_map:
        await btn_map[text](update, ctx); return
    if text == "🎲 Бросить кубик":
        await update.message.reply_text("Выбери кубик:", reply_markup=dice_kb()); return
    if text == "➕ Новая игра":
        await cmd_new(update, ctx); return
    if text == "⚙️ Настройки":
        await cmd_settings(update, ctx); return

    if not text.strip(): return
    if uid in _in_progress:
        await update.message.reply_text("⏳ Мастер ещё думает..."); return

    await _process_turn(update.message, uid, text)

# ── main ──────────────────────────────────────────────────
def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        print("❌ Укажи TELEGRAM_BOT_TOKEN!"); return

    app = Application.builder().token(BOT_TOKEN).build()
    for cmd, fn in [("start",cmd_start),("new",cmd_new),("char",cmd_char),
                    ("inv",cmd_inv),("party",cmd_party),("roll",cmd_roll),
                    ("diary",cmd_diary),("threads",cmd_threads),
                    ("reset",cmd_reset),("help",cmd_help),("settings",cmd_settings)]:
        app.add_handler(CommandHandler(cmd, fn))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("🎲 D&D Мастер запущен!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

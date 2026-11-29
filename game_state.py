import json, os, random, math

SAVE_DIR = "saves"
os.makedirs(SAVE_DIR, exist_ok=True)

def _path(uid):
    return os.path.join(SAVE_DIR, f"{uid}.json")

DEFAULT_STATE = {
    "ch": {"name": "", "age": "", "cls": "", "lvl": 1, "hp": 10, "maxHp": 10,
           "gold": 0, "appearance": "", "outfit": "", "personality": "", "status": []},
    "inv": [], "party": [], "scene": "", "msgs": [], "diary": [],
    "summary": "", "threads": [], "dead": False, "finished": False, "arcDone": False,
    "world": {"name": "", "rules": "", "lore": "", "charLore": "", "wishes": ""},
    "opts": {"style": "neutral", "rating": "18+", "diff": "human"},
    "npcs": [], "pLog": [],
}

def load(uid: int) -> dict:
    p = _path(uid)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            # merge defaults for missing keys
            for k, v in DEFAULT_STATE.items():
                if k not in data:
                    data[k] = json.loads(json.dumps(v))
            ch_def = DEFAULT_STATE["ch"]
            for k, v in ch_def.items():
                if k not in data["ch"]:
                    data["ch"][k] = v
            return data
        except Exception:
            pass
    import copy
    return copy.deepcopy(DEFAULT_STATE)

def save(uid: int, state: dict):
    with open(_path(uid), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def reset(uid: int) -> dict:
    import copy
    s = copy.deepcopy(DEFAULT_STATE)
    save(uid, s)
    return s

# ---- dice ----
def roll_dice(expr: str, adv: str = "") -> dict:
    import re
    m = re.match(r'^(\d*)d(\d+)([+-]\d+)?$', expr.replace(' ', ''), re.I)
    if not m:
        return {"text": f"не понял выражение {expr}", "total": 0}
    n = min(int(m.group(1) or 1), 100)
    s = int(m.group(2))
    mod = int(m.group(3) or 0)

    def d():
        return [random.randint(1, s) for _ in range(n)]

    r = d()
    note = ""
    if adv and n == 1 and s == 20:
        r2 = d()
        pick = max(r[0], r2[0]) if adv == "adv" else min(r[0], r2[0])
        note = (" преимущество" if adv == "adv" else " помеха") + f" [{r[0]}, {r2[0]}]"
        r = [pick]
    total = sum(r) + mod
    crit = ""
    if n == 1 and s == 20:
        if r[0] == 20: crit = " — крит!"
        if r[0] == 1:  crit = " — провал!"
    mod_str = (("+" if mod > 0 else "") + str(mod)) if mod else ""
    return {
        "total": total,
        "text": f"{n}d{s}{mod_str}{note} → [{', '.join(map(str, r))}]{mod_str} = {total}{crit}"
    }

def dice_pool() -> str:
    rolls = [random.randint(1, 20) for _ in range(10)]
    return "ПУЛ БРОСКОВ (брать строго по порядку, не повторять): " + ", ".join(map(str, rolls))

# ---- state text ----
def state_text(S: dict) -> str:
    c = S["ch"]
    world = S.get("world", {})
    inv_str = "; ".join(f"{i['n']} ×{i['q']}{' (' + i['d'] + ')' if i.get('d') else ''}" for i in S["inv"]) or "пуст"
    party_str = "; ".join(
        f"{p['name']} ({p.get('role', '?')}, HP {p['hp']}/{p['maxHp']}"
        f"{', ' + ', '.join(p.get('status', [])) if p.get('status') else ''}"
        f"{'; характер: ' + p['pers'] if p.get('pers') else ''}; {p.get('appearance', 'без описания')})"
        for p in S["party"]
    ) or "нет"
    threads_str = "; ".join(S.get("threads", [])) or "нет"
    diary_str = " | ".join(d["text"] for d in S["diary"][-5:]) or "нет"
    summary_str = S.get("summary", "") or "нет"
    past_str = ""
    npcs_str = "; ".join(f"{n['name']} ({n.get('role', '')}; {n.get('pers', '')})" for n in S.get("npcs", [])) or "нет"

    lines = [
        f"Герой: {c['name'] or '?'}{', возраст ' + str(c['age']) if c.get('age') else ''}, {c['cls'] or '?'}, ур.{c['lvl']}.",
        f"HP {c['hp']}/{c['maxHp']}. Золото: {c['gold']}.",
        f"Внешность: {c.get('appearance') or 'не задана'}",
        f"Одежда: {c.get('outfit') or 'не задана'}",
        f"Характер: {c.get('personality') or 'не задан'}",
        f"Статусы: {', '.join(c.get('status', [])) or 'нет'}",
        f"Инвентарь: {inv_str}",
        f"Команда: {party_str}",
        f"Сцена: {S.get('scene') or '—'}",
        f"NPC: {npcs_str}",
        f"Сюжетные нити: {threads_str}",
        f"Дневник (последнее): {diary_str}",
        f"Пересказ: {summary_str}",
    ]
    if world.get("name"):    lines.append(f"Мир: {world['name']}")
    if world.get("rules"):   lines.append(f"Правила мира: {world['rules']}")
    if world.get("lore"):    lines.append(f"Лор: {world['lore']}")
    if world.get("wishes"):  lines.append(f"Пожелания игрока: {world['wishes']}")
    if S.get("opts"):
        o = S["opts"]
        lines.append(f"Стиль: {o.get('style', 'neutral')}, рейтинг: {o.get('rating', '18+')}, сложность: {o.get('diff', 'human')}")
    return "\n".join(lines)

# ---- apply state patch ----
def apply_patch(S: dict, p: dict) -> list:
    c = S["ch"]
    L = []
    if p.get("name"):      c["name"] = p["name"]
    if "diary" in p and p["diary"]:
        S["diary"].append({"t": len([m for m in S["msgs"] if m["role"] == "user"]), "text": str(p["diary"])})
    if "summary" in p and p["summary"]:
        S["summary"] = str(p["summary"])
    if "threads" in p:
        S["threads"] = [str(x).strip() for x in p["threads"] if x][:6]
    if "hero_dead" in p and p["hero_dead"] is True:
        S["dead"] = True; L.append("герой погиб")
    if "personality" in p and p["personality"] and p["personality"] != c.get("personality"):
        c["personality"] = str(p["personality"])
        S["pLog"].append({"t": len([m for m in S["msgs"] if m["role"] == "user"]),
                          "text": str(p.get("personality_why", "")) or "сдвиг характера"})
    for k in ["cls", "lvl", "maxHp", "gold"]:
        if p.get(k) is not None and p[k] != c.get(k):
            c[k] = p[k]
            L.append(("золото: " + str(p[k])) if k == "gold" else f"{k}: {p[k]}")
    if "hp" in p and p["hp"] is not None:
        new_hp = max(0, min(int(p["hp"]), c["maxHp"]))
        d = new_hp - c["hp"]
        c["hp"] = new_hp
        if d: L.append(f"HP {'+' if d > 0 else ''}{d}")
    if p.get("appearance") and p["appearance"] != c.get("appearance"):
        c["appearance"] = p["appearance"]; L.append("внешность обновлена")
    if p.get("outfit") and p["outfit"] != c.get("outfit"):
        c["outfit"] = p["outfit"]; L.append("одежда обновлена")
    if "status" in p and isinstance(p["status"], list):
        if p["status"] != c.get("status"):
            c["status"] = p["status"]
            L.append("статусы: " + (", ".join(p["status"]) or "нет"))
    # inventory
    fi = lambda n: next((x for x in S["inv"] if x["n"].lower() == str(n).lower()), None)
    for item in (p.get("inv_add") or []):
        if not item.get("n"): continue
        e = fi(item["n"])
        if e:
            e["q"] += item.get("q", 1)
            if item.get("d"): e["d"] = item["d"]
        else:
            S["inv"].append({"n": item["n"], "q": item.get("q", 1), "d": item.get("d", "")})
        L.append("+ " + item["n"])
    for item in (p.get("inv_remove") or []):
        e = fi(item["n"] if isinstance(item, dict) else item)
        if e:
            e["q"] -= item.get("q", 1) if isinstance(item, dict) else 1
            if e["q"] <= 0: S["inv"].remove(e)
            L.append("− " + (item["n"] if isinstance(item, dict) else item))
    # party
    for m in (p.get("party") or []):
        if not m.get("name"): continue
        e = next((x for x in S["party"] if x["name"].lower() == m["name"].lower()), None)
        if not e:
            e = {"name": m["name"], "role": "", "hp": 10, "maxHp": 10, "appearance": "", "status": [], "pers": ""}
            S["party"].append(e)
            L.append("в команде: " + m["name"])
        e.update(m)
    for n in (p.get("party_remove") or []):
        S["party"] = [x for x in S["party"] if x["name"].lower() != str(n).lower()]
        L.append("ушёл: " + n)
    if p.get("scene"): S["scene"] = p["scene"]
    # npcs
    if isinstance(p.get("npcs"), list):
        for n in p["npcs"]:
            if not n or not n.get("name"): continue
            e = next((x for x in S["npcs"] if x["name"].lower() == str(n["name"]).lower()), None)
            if e:
                if n.get("role"): e["role"] = str(n["role"])
                if n.get("pers"): e["pers"] = str(n["pers"])
            else:
                S["npcs"].append({"name": str(n["name"]), "role": str(n.get("role", "")), "pers": str(n.get("pers", ""))})
        if len(S["npcs"]) > 14: S["npcs"] = S["npcs"][-14:]
    return L

def char_summary(S: dict) -> str:
    c = S["ch"]
    if not c.get("name"):
        return "Герой не создан. Напишите /new чтобы начать."
    lines = [
        f"⚔️ *{c['name']}* — {c.get('cls', '?')}, ур. {c['lvl']}",
        f"❤️ HP: {c['hp']}/{c['maxHp']}",
        f"💰 Золото: {c['gold']}",
    ]
    if c.get("status"):
        lines.append("⚡ Статусы: " + ", ".join(c["status"]))
    if c.get("personality"):
        lines.append(f"🧠 Характер: {c['personality']}")
    if c.get("appearance"):
        lines.append(f"👁 Внешность: {c['appearance']}")
    if c.get("outfit"):
        lines.append(f"🧥 Одежда: {c['outfit']}")
    return "\n".join(lines)

def inv_summary(S: dict) -> str:
    if not S["inv"]:
        return "🎒 Инвентарь пуст."
    lines = ["🎒 *Инвентарь:*"]
    for it in S["inv"]:
        d = f" — {it['d']}" if it.get("d") else ""
        lines.append(f"• {it['n']} ×{it['q']}{d}")
    return "\n".join(lines)

def party_summary(S: dict) -> str:
    if not S["party"]:
        return "👥 Вы одни."
    lines = ["👥 *Команда:*"]
    for p in S["party"]:
        bar = "█" * int(p["hp"] / p["maxHp"] * 5) + "░" * (5 - int(p["hp"] / p["maxHp"] * 5))
        st = ""
        if p.get("status"): st = " | " + ", ".join(p["status"])
        lines.append(f"• *{p['name']}* ({p.get('role', '?')}) {bar} {p['hp']}/{p['maxHp']}{st}")
    return "\n".join(lines)

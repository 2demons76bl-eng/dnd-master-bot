import json, os, random, copy

SAVE_DIR = "saves"
os.makedirs(SAVE_DIR, exist_ok=True)

def _path(uid):
    return os.path.join(SAVE_DIR, f"{uid}.json")

DEFAULT_CH = {
    "name": "", "age": "", "cls": "", "lvl": 1,
    "hp": 10, "maxHp": 10,
    "mana": 0, "maxMana": 0,
    "str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10,
    "skills": {},
    "gold": 0,
    "appearance": "", "outfit": "", "personality": "", "status": [],
    "limbs": {
        "head": "цело", "torso": "цело",
        "left_arm": "цело", "right_arm": "цело",
        "left_leg": "цело", "right_leg": "цело"
    },
    "diseases": [],
    "portrait": "",
}

DEFAULT_STATE = {
    "ch": copy.deepcopy(DEFAULT_CH),
    "inv": [], "party": [], "scene": "", "msgs": [], "diary": [],
    "summary": "", "threads": [], "dead": False, "finished": False, "arcDone": False,
    "world": {"name": "", "rules": "", "lore": "", "charLore": "", "wishes": ""},
    "opts": {
        "rating": "18+", "dynamic": "balanced", "diff": "normal",
        "events": "normal", "dice_sys": "auto",
        "narr_style": "normal", "limb_loss": False,
    },
    "npcs": [], "pLog": [], "fallen": [], "past": [],
    "msg_count": 0,
}

def load(uid: int) -> dict:
    p = _path(uid)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            for k, v in DEFAULT_STATE.items():
                if k not in data:
                    data[k] = copy.deepcopy(v)
            for k, v in DEFAULT_CH.items():
                if k not in data["ch"]:
                    data["ch"][k] = copy.deepcopy(v)
            # ensure limbs exist
            if "limbs" not in data["ch"]:
                data["ch"]["limbs"] = copy.deepcopy(DEFAULT_CH["limbs"])
            if "diseases" not in data["ch"]:
                data["ch"]["diseases"] = []
            # ensure opts keys
            for k, v in DEFAULT_STATE["opts"].items():
                if k not in data.get("opts", {}):
                    data.setdefault("opts", {})[k] = v
            return data
        except Exception:
            pass
    return copy.deepcopy(DEFAULT_STATE)

def save(uid: int, state: dict):
    with open(_path(uid), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def reset(uid: int) -> dict:
    s = copy.deepcopy(DEFAULT_STATE)
    save(uid, s)
    return s

# ── dice ──────────────────────────────────────────────────
def roll_dice(expr: str, adv: str = "") -> dict:
    import re
    m = re.match(r'^(\d*)d(\d+)([+-]\d+)?$', expr.replace(' ', ''), re.I)
    if not m:
        return {"text": f"не понял: {expr}", "total": 0}
    n = min(int(m.group(1) or 1), 100)
    s = int(m.group(2))
    mod = int(m.group(3) or 0)
    def d(): return [random.randint(1, s) for _ in range(n)]
    r = d(); note = ""
    if adv and n == 1 and s == 20:
        r2 = d()
        pick = max(r[0], r2[0]) if adv == "adv" else min(r[0], r2[0])
        note = (" преимущество" if adv == "adv" else " помеха") + f" [{r[0]}, {r2[0]}]"
        r = [pick]
    total = sum(r) + mod
    crit = ""
    if n == 1 and s == 20:
        if r[0] == 20: crit = " — КРИТ!"
        if r[0] == 1:  crit = " — ПРОВАЛ!"
    mod_str = (("+" if mod > 0 else "") + str(mod)) if mod else ""
    return {"total": total, "text": f"{n}d{s}{mod_str}{note} -> [{', '.join(map(str,r))}]{mod_str} = {total}{crit}"}

def dice_pool() -> str:
    return "ПУЛ БРОСКОВ (брать строго по порядку, каждое число один раз): " + \
           ", ".join(str(random.randint(1, 20)) for _ in range(10))

# ── state text ────────────────────────────────────────────
LIMB_NAMES = {
    "head": "Голова", "torso": "Корпус",
    "left_arm": "Лев. рука", "right_arm": "Прав. рука",
    "left_leg": "Лев. нога", "right_leg": "Прав. нога",
}

def state_text(S: dict) -> str:
    c = S["ch"]
    world = S.get("world", {})
    opts = S.get("opts", {})

    inv_str = "; ".join(
        f"{i['n']} x{i['q']}{' (' + i['d'] + ')' if i.get('d') else ''}"
        for i in S["inv"]
    ) or "пуст"

    party_str = "; ".join(
        f"{p['name']} ({p.get('role','?')}, HP {p['hp']}/{p['maxHp']}"
        f"{', ' + ', '.join(p.get('status',[])) if p.get('status') else ''}"
        f"{'; ' + p['pers'] if p.get('pers') else ''}; {p.get('appearance','?')})"
        for p in S["party"]
    ) or "нет"

    # attributes
    attr_str = (f"СИЛ {c.get('str',10)} ЛОВ {c.get('dex',10)} ТЕЛ {c.get('con',10)} "
                f"ИНТ {c.get('int',10)} МДР {c.get('wis',10)} ХАР {c.get('cha',10)}")

    # skills
    skills = c.get("skills", {})
    skills_str = ", ".join(f"{k}: {v}" for k, v in skills.items()) or "нет"

    # mana
    mana_str = ""
    if c.get("maxMana", 0) > 0:
        mana_str = f"\nМана: {c.get('mana',0)}/{c.get('maxMana',0)}"

    # limbs
    limbs = c.get("limbs", {})
    limb_lines = []
    for k, name in LIMB_NAMES.items():
        state_l = limbs.get(k, "цело")
        if state_l != "цело":
            limb_lines.append(f"{name}: {state_l}")
    limbs_str = ", ".join(limb_lines) if limb_lines else "все целы"

    # diseases
    diseases = c.get("diseases", [])
    diseases_str = ", ".join(diseases) if diseases else "нет"

    threads_str = "; ".join(S.get("threads", [])) or "нет"
    diary_str = " | ".join(d["text"] for d in S["diary"][-5:]) or "нет"
    npcs_str = "; ".join(
        f"{n['name']} ({n.get('role','')}{'; ' + n['pers'] if n.get('pers') else ''})"
        for n in S.get("npcs", [])
    ) or "нет"

    lines = [
        f"Герой: {c['name'] or '?'}{', возраст ' + str(c['age']) if c.get('age') else ''}, {c.get('cls','?')}, ур.{c['lvl']}.",
        f"HP {c['hp']}/{c['maxHp']}.{mana_str} Золото: {c['gold']}.",
        f"Атрибуты: {attr_str}",
        f"Навыки: {skills_str}",
        f"Внешность: {c.get('appearance') or 'не задана'}",
        f"Одежда: {c.get('outfit') or 'не задана'}",
        f"Характер: {c.get('personality') or 'не задан'}",
        f"Статусы: {', '.join(c.get('status',[])) or 'нет'}",
        f"Конечности: {limbs_str}",
        f"Болезни: {diseases_str}",
        f"Инвентарь: {inv_str}",
        f"Команда: {party_str}",
        f"Сцена: {S.get('scene') or '--'}",
        f"NPC: {npcs_str}",
        f"Нити: {threads_str}",
        f"Дневник: {diary_str}",
        f"Пересказ: {S.get('summary') or 'нет'}",
    ]
    if world.get("name"):   lines.append(f"Мир: {world['name']}")
    if world.get("rules"):  lines.append(f"Правила: {world['rules']}")
    if world.get("lore"):   lines.append(f"Лор: {world['lore']}")
    if world.get("wishes"): lines.append(f"Пожелания: {world['wishes']}")
    if opts.get("limb_loss"):
        lines.append("НАСТРОЙКА: Отрубание конечностей ВКЛЮЧЕНО. Применяй к врагам и герою по ситуации.")
    return "\n".join(lines)

# ── apply patch ───────────────────────────────────────────
def apply_patch(S: dict, p: dict) -> list:
    c = S["ch"]; L = []

    if p.get("name"): c["name"] = p["name"]
    if p.get("diary"):
        S["diary"].append({"t": sum(1 for m in S["msgs"] if m["role"]=="user"), "text": str(p["diary"])})
    if p.get("summary"): S["summary"] = str(p["summary"])
    if "threads" in p:
        S["threads"] = [str(x).strip() for x in p["threads"] if x][:6]
    if p.get("hero_dead") is True:
        S["dead"] = True; L.append("герой погиб")
    if p.get("personality") and p["personality"] != c.get("personality"):
        c["personality"] = str(p["personality"])
        S.setdefault("pLog", []).append({
            "t": sum(1 for m in S["msgs"] if m["role"]=="user"),
            "text": str(p.get("personality_why","")) or "сдвиг характера"
        })

    # numeric fields
    for k in ["cls", "lvl", "maxHp", "gold", "maxMana",
              "str", "dex", "con", "int", "wis", "cha"]:
        if p.get(k) is not None and p[k] != c.get(k):
            c[k] = p[k]
            L.append(f"{k}: {p[k]}" if k != "gold" else f"золото: {p[k]}")

    if p.get("hp") is not None:
        new_hp = max(0, min(int(p["hp"]), c["maxHp"]))
        d = new_hp - c["hp"]; c["hp"] = new_hp
        if d: L.append(f"HP {'+' if d>0 else ''}{d}")

    if p.get("mana") is not None:
        new_m = max(0, min(int(p["mana"]), c.get("maxMana", 0)))
        d = new_m - c.get("mana", 0); c["mana"] = new_m
        if d: L.append(f"Мана {'+' if d>0 else ''}{d}")

    # skills dict patch
    if isinstance(p.get("skills"), dict):
        c.setdefault("skills", {}).update(p["skills"])
        L.append("навыки обновлены")

    if p.get("appearance") and p["appearance"] != c.get("appearance"):
        c["appearance"] = p["appearance"]; L.append("внешность")
    if p.get("outfit") and p["outfit"] != c.get("outfit"):
        c["outfit"] = p["outfit"]; L.append("одежда")
    if "status" in p and isinstance(p["status"], list):
        if p["status"] != c.get("status"):
            c["status"] = p["status"]
            L.append("статусы: " + (", ".join(p["status"]) or "нет"))

    # limbs
    if isinstance(p.get("limbs"), dict):
        c.setdefault("limbs", {}).update(p["limbs"])
        changed = [f"{LIMB_NAMES.get(k,k)}: {v}" for k,v in p["limbs"].items() if v != "цело"]
        if changed: L.append("ТРАВМЫ: " + ", ".join(changed))

    # diseases
    if isinstance(p.get("diseases_add"), list):
        c.setdefault("diseases", [])
        for d in p["diseases_add"]:
            if d and d not in c["diseases"]:
                c["diseases"].append(d); L.append(f"болезнь: {d}")
    if isinstance(p.get("diseases_remove"), list):
        for d in p["diseases_remove"]:
            if d in c.get("diseases", []):
                c["diseases"].remove(d); L.append(f"излечен от: {d}")

    # inventory
    fi = lambda n: next((x for x in S["inv"] if x["n"].lower()==str(n).lower()), None)
    for item in (p.get("inv_add") or []):
        if not item.get("n"): continue
        e = fi(item["n"])
        if e: e["q"] += item.get("q",1); e["d"] = item.get("d", e.get("d",""))
        else: S["inv"].append({"n":item["n"],"q":item.get("q",1),"d":item.get("d","")})
        L.append("+ " + item["n"])
    for item in (p.get("inv_remove") or []):
        nm = item["n"] if isinstance(item, dict) else item
        e = fi(nm)
        if e:
            e["q"] -= item.get("q",1) if isinstance(item,dict) else 1
            if e["q"] <= 0: S["inv"].remove(e)
            L.append("- " + nm)

    # party
    for m in (p.get("party") or []):
        if not m.get("name"): continue
        e = next((x for x in S["party"] if x["name"].lower()==m["name"].lower()), None)
        if not e:
            e = {"name":m["name"],"role":"","hp":10,"maxHp":10,"appearance":"","status":[],"pers":""}
            S["party"].append(e); L.append("в команде: "+m["name"])
        e.update(m)
    for n in (p.get("party_remove") or []):
        S["party"] = [x for x in S["party"] if x["name"].lower()!=str(n).lower()]
        L.append("ушёл: "+n)

    if p.get("scene"): S["scene"] = p["scene"]

    # npcs
    if isinstance(p.get("npcs"), list):
        for n in p["npcs"]:
            if not n or not n.get("name"): continue
            e = next((x for x in S["npcs"] if x["name"].lower()==str(n["name"]).lower()), None)
            if e:
                if n.get("role"): e["role"]=str(n["role"])
                if n.get("pers"): e["pers"]=str(n["pers"])
            else:
                S["npcs"].append({"name":str(n["name"]),"role":str(n.get("role","")),"pers":str(n.get("pers",""))})
        if len(S["npcs"])>14: S["npcs"]=S["npcs"][-14:]

    return L

# ── display helpers ───────────────────────────────────────
def char_summary(S: dict) -> str:
    c = S["ch"]
    if not c.get("name"):
        return "Герой не создан. Напиши /new чтобы начать."

    mana_line = f"\n\U0001f52e Мана: {c.get('mana',0)}/{c.get('maxMana',0)}" if c.get("maxMana",0)>0 else ""
    attr_line = (f"\nСИЛ {c.get('str',10)} | ЛОВ {c.get('dex',10)} | ТЕЛ {c.get('con',10)}"
                 f" | ИНТ {c.get('int',10)} | МДР {c.get('wis',10)} | ХАР {c.get('cha',10)}")

    skills = c.get("skills", {})
    skills_line = ("\n\U0001f3af Навыки: " + ", ".join(f"{k} {v:+}" for k,v in skills.items())) if skills else ""

    # limbs
    limbs = c.get("limbs", {})
    bad_limbs = [f"{LIMB_NAMES.get(k,k)}: {v}" for k,v in limbs.items() if v != "цело"]
    limbs_line = ("\n\U0001fa78 Травмы: " + ", ".join(bad_limbs)) if bad_limbs else ""

    diseases = c.get("diseases", [])
    diseases_line = ("\n☠️ Болезни: " + ", ".join(diseases)) if diseases else ""

    status_line = ("\n⚡ Статусы: " + ", ".join(c.get("status",[]))) if c.get("status") else ""

    lines = [
        f"⚔️ *{c['name']}* — {c.get('cls','?')}, ур. {c['lvl']}",
        f"❤️ HP: {c['hp']}/{c['maxHp']}{mana_line}",
        f"\U0001f4b0 Золото: {c['gold']}",
        attr_line,
        skills_line,
        status_line,
        limbs_line,
        diseases_line,
    ]
    if c.get("personality"): lines.append(f"\U0001f9e0 Характер: {c['personality']}")
    if c.get("appearance"):  lines.append(f"\U0001f441 Внешность: {c['appearance']}")
    if c.get("outfit"):      lines.append(f"\U0001f9e5 Одежда: {c['outfit']}")
    return "\n".join(x for x in lines if x)

def inv_summary(S: dict) -> str:
    if not S["inv"]: return "\U0001f392 Инвентарь пуст."
    lines = ["\U0001f392 *Инвентарь:*"]
    for it in S["inv"]:
        d = f" — {it['d']}" if it.get("d") else ""
        lines.append(f"• {it['n']} x{it['q']}{d}")
    return "\n".join(lines)

def party_summary(S: dict) -> str:
    if not S["party"]: return "\U0001f465 Вы одни."
    lines = ["\U0001f465 *Команда:*"]
    for p in S["party"]:
        bar = "█"*int(p["hp"]/max(p["maxHp"],1)*5) + "░"*(5-int(p["hp"]/max(p["maxHp"],1)*5))
        st = " | " + ", ".join(p.get("status",[])) if p.get("status") else ""
        lines.append(f"• *{p['name']}* ({p.get('role','?')}) {bar} {p['hp']}/{p['maxHp']}{st}")
    return "\n".join(lines)

# ── context builders ──────────────────────────────────────
def build_inv_context(S: dict) -> str:
    """Контекст инвентаря для нейронки."""
    if not S.get("inv"): return ""
    lines = ["ИНВЕНТАРЬ:"]
    for it in S["inv"]:
        d = f" ({it['d']})" if it.get("d") else ""
        lines.append(f"• {it['n']} x{it['q']}{d}")
    return "\n".join(lines)

def build_party_context(S: dict) -> str:
    """Контекст команды/союзников для нейронки."""
    if not S.get("party"): return ""
    lines = ["КОМАНДА/СОЮЗНИКИ:"]
    for p in S["party"]:
        status = f", статусы: {', '.join(p.get('status',[]))}" if p.get("status") else ""
        limbs = ""
        if p.get("limbs"):
            bad = [f"{LIMB_NAMES.get(k,k)}: {v}" for k,v in p["limbs"].items() if v != "цело"]
            if bad: limbs = f", травмы: {', '.join(bad)}"
        lines.append(f"• {p['name']} ({p.get('role','?')}) HP {p['hp']}/{p['maxHp']}{status}{limbs}")
    return "\n".join(lines)

def build_world_context(S: dict) -> str:
    """Контекст мира/лора для нейронки."""
    world = S.get("world", {})
    lines = []
    if world.get("name"):      lines.append(f"МИР: {world['name']}")
    if world.get("rules"):     lines.append(f"ПРАВИЛА: {world['rules']}")
    if world.get("lore"):      lines.append(f"ЛОР: {world['lore']}")
    if world.get("charLore"):  lines.append(f"ЛОР ГЕРОЯ: {world['charLore']}")
    if world.get("wishes"):    lines.append(f"ПОЖЕЛАНИЯ: {world['wishes']}")
    return "\n".join(lines)

def build_context_reminder(S: dict) -> str:
    """Полный контекст для 3-го сообщения в цепи."""
    lines = []

    # Персонаж
    c = S["ch"]
    if c.get("name"):
        lines.append(f"ПЕРСОНАЖ: {c['name']} ({c.get('cls','?')}, ур.{c['lvl']}) HP {c['hp']}/{c['maxHp']}")
        if c.get("maxMana",0) > 0:
            lines.append(f"Мана: {c.get('mana',0)}/{c['maxMana']}")
        attr = f"СИЛ {c.get('str',10)} ЛОВ {c.get('dex',10)} ТЕЛ {c.get('con',10)} ИНТ {c.get('int',10)} МДР {c.get('wis',10)} ХАР {c.get('cha',10)}"
        lines.append(f"Атрибуты: {attr}")
        if c.get("skills"):
            lines.append(f"Навыки: {', '.join(f'{k}:{v:+}' for k,v in c['skills'].items())}")
        if c.get("status"):
            lines.append(f"Статусы: {', '.join(c['status'])}")
        limbs = c.get("limbs", {})
        bad_limbs = [f"{LIMB_NAMES.get(k,k)}: {v}" for k,v in limbs.items() if v != "цело"]
        if bad_limbs:
            lines.append(f"Травмы: {', '.join(bad_limbs)}")
        if c.get("diseases"):
            lines.append(f"Болезни: {', '.join(c['diseases'])}")

    # Инвентарь
    inv_ctx = build_inv_context(S)
    if inv_ctx: lines.append(inv_ctx)

    # Команда
    party_ctx = build_party_context(S)
    if party_ctx: lines.append(party_ctx)

    # Мир
    world_ctx = build_world_context(S)
    if world_ctx: lines.append(world_ctx)

    # Нити и сцена
    if S.get("threads"):
        lines.append(f"НИТИ СЮЖЕТА: {'; '.join(S['threads'])}")
    if S.get("scene"):
        lines.append(f"СЦЕНА: {S['scene']}")

    return "\n".join(lines)

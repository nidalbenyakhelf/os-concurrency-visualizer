from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional


@dataclass
class ParsedAction:
    action_type: str
    payload: Dict[str, Any] = field(default_factory=dict)
    message: str = ""


OUT_OF_SCOPE_PATTERNS = [
    r"^\s*\d+\s*[\+\-\*/x×÷]\s*\d+\s*(=|\s*\?)?\s*$",
    r"(كم|ما)\s*(يساوي|حاصل|ناتج)?\s*\d+\s*(زائد|ناقص|في|على|ضرب|تقسيم)\s*\d+",
    r"(عاصمة|رئيس|تاريخ|طقس|كرة القدم|مباراة|طبخ|وصفة|شعر|ترجم|برمجة بايثون عامة|1\s*\+\s*1)",
]

PROJECT_KEYWORDS = [
    "منتج", "منتجين", "منتجون", "مستهلك", "مستهلكين", "مستهلكون",
    "مخزن", "سعة", "رف", "طباخ", "نادل", "ندل", "مطعم",
    "سيمافور", "semaphore", "semaphores", "mutex", "empty", "full",
    "قسم حرج", "منطقة حرجة", "critical section",
    "سباق", "race condition", "overflow", "underflow", "فيض", "نقص",
    "خيط", "خيوط", "thread", "threads", "running", "blocked", "محجوب", "يعمل",
    "سرعة", "سرعات", "أبطئ", "ابطئ", "بطئ", "سرّع", "سرع", "تأخير", "delay",
    "لون", "ألوان", "الوان", "ثيم", "theme", "خلفية", "أحمر", "أخضر", "أزرق", "برتقالي", "بنفسجي", "أصفر",
    "تشغيل", "إيقاف", "ايقاف", "خطوة", "step", "play", "pause",
    "سيناريو", "ضغط إنتاج", "ضغط استهلاك", "نافذة", "نوافذ", "سجل", "اشرح", "شرح", "خطوة بخطوة", "محاكاة"
]

COLOR_MAP: Dict[str, str] = {
    "أحمر": "#e05252",
    "احمر": "#e05252",
    "red": "#e05252",
    "أخضر": "#2f9e5b",
    "اخضر": "#2f9e5b",
    "green": "#2f9e5b",
    "أزرق": "#3b7ea1",
    "ازرق": "#3b7ea1",
    "blue": "#3b7ea1",
    "برتقالي": "#f28c28",
    "orange": "#f28c28",
    "بنفسجي": "#8b5cf6",
    "purple": "#8b5cf6",
    "أصفر": "#d99b16",
    "اصفر": "#d99b16",
    "yellow": "#d99b16",
    "وردي": "#d95d9c",
    "pink": "#d95d9c",
    "رمادي": "#64748b",
    "gray": "#64748b",
}


def is_in_project_scope(text: str) -> bool:
    q = text.strip().lower()
    if not q:
        return True
    for pat in OUT_OF_SCOPE_PATTERNS:
        if re.search(pat, q, flags=re.IGNORECASE):
            return False
    if any(k in q for k in PROJECT_KEYWORDS):
        return True
    # إذا كانت كلمة قصيرة جدًا مثل تحية أو سؤال عن الحالة داخل التطبيق
    if len(q.split()) <= 3 and not re.search(r"\d", q):
        return True
    return False


def _detect_roles(text: str) -> List[str]:
    roles: List[str] = []
    if any(w in text for w in ("producer", "producers", "منتج", "المنتجين", "المنتجون", "طباخ", "الطباخين")):
        roles.append("PRODUCER")
    if any(w in text for w in ("consumer", "consumers", "مستهلك", "المستهلكين", "المستهلكون", "نادل", "النادلين", "النُدُل")):
        roles.append("CONSUMER")
    if not roles and any(w in text for w in ("all", "both", "الكل", "الجميع", "السرعة", "السرعات")):
        roles = ["PRODUCER", "CONSUMER"]
    return roles


def _extract_color(text: str) -> Optional[str]:
    hex_match = re.search(r"#[0-9a-fA-F]{6}", text)
    if hex_match:
        return hex_match.group(0)
    for name, hex_val in COLOR_MAP.items():
        if re.search(rf"(^|\s|ال){re.escape(name)}(\s|$)", text):
            return hex_val
    return None


def parse_command(
    text: str,
    current_delays: Optional[Dict[str, float]] = None,
    current_counts: Optional[Dict[str, int]] = None,
) -> ParsedAction:
    cleaned = text.strip()
    lower = cleaned.lower()
    delays = current_delays or {"PRODUCER": 1.5, "CONSUMER": 1.8}
    counts = current_counts or {"PRODUCERS": 2, "CONSUMERS": 2}

    controls: List[Dict[str, Any]] = []
    theme_updates: Dict[str, Any] = {}
    notes: List[str] = []

    # 1) سيناريوهات جاهزة
    if any(w in lower for w in ("منتجون أكثر", "منتجين أكثر", "ضغط إنتاج", "امتلاء", "overflow")):
        controls.append({
            "action": "RECONFIGURE",
            "capacity": 4,
            "num_producers": 4,
            "num_consumers": 1,
            "producer_delay": 0.6,
            "consumer_delay": 2.6,
            "keep_playing": True,
        })
        notes.append("تفعيل سيناريو «منتجون أكثر» (4 منتجين مقابل 1 مستهلك، سعة 4) لظهور الامتلاء وحجب المنتجين `wait(empty)`.")

    elif any(w in lower for w in ("مستهلكون أكثر", "مستهلكين أكثر", "ضغط استهلاك", "تفريغ", "underflow")):
        controls.append({
            "action": "RECONFIGURE",
            "capacity": 4,
            "num_producers": 1,
            "num_consumers": 4,
            "producer_delay": 2.6,
            "consumer_delay": 0.6,
            "keep_playing": True,
        })
        notes.append("تفعيل سيناريو «مستهلكون أكثر» (1 منتج مقابل 4 مستهلكين، سعة 4) لظهور الفراغ وحجب المستهلكين `wait(full)`.")

    # 2) تعديل السرعات (يدعم الأوامر المركبة مثل: أبطئ المنتجين وسرّع المستهلكين)
    is_slower = any(w in lower for w in ("slow down", "slower", "أبطئ", "ابطئ", "بطئ", "خفف", "أبطأ"))
    is_faster = any(w in lower for w in ("speed up", "faster", "سرع", "سرّع", "زد السرعة", "أسرع", "زيادة السرعة"))

    # فحص جملة مركّبة تحتوي على إبطاء وتسريع معًا
    clauses = re.split(r"\s+و|\s*,|\s*ثم\s*", lower)
    speed_applied = False
    for clause in clauses:
        c_slow = any(w in clause for w in ("slow", "أبطئ", "ابطئ", "بطئ", "خفف"))
        c_fast = any(w in clause for w in ("fast", "سرع", "سرّع", "أسرع", "زد"))
        if c_slow or c_fast:
            roles = _detect_roles(clause)
            for role in roles:
                base = delays.get(role, 1.5)
                new_delay = round(max(0.2, min(6.0, base * (1.55 if c_slow else 0.62))), 2)
                controls.append({"action": "SET_SPEED", "role": role, "delay": new_delay})
                role_ar = "المنتجين" if role == "PRODUCER" else "المستهلكين"
                notes.append(f"{'إبطاء' if c_slow else 'تسريع'} {role_ar} إلى `{new_delay:.2f}s`.")
                speed_applied = True

    if not speed_applied and (is_slower or is_faster):
        for role in _detect_roles(lower):
            base = delays.get(role, 1.5)
            new_delay = round(max(0.2, min(6.0, base * (1.55 if is_slower else 0.62))), 2)
            controls.append({"action": "SET_SPEED", "role": role, "delay": new_delay})
            role_ar = "المنتجين" if role == "PRODUCER" else "المستهلكين"
            notes.append(f"{'إبطاء' if is_slower else 'تسريع'} {role_ar} إلى `{new_delay:.2f}s`.")

    # 3) تعديل السعة أو عدد الخيوط
    cap_match = re.search(r"(?:سعة|capacity|مربعات)\s*(?:إلى|=|:)?\s*(\d+)", lower)
    if cap_match:
        new_cap = max(2, min(12, int(cap_match.group(1))))
        controls.append({"action": "RECONFIGURE", "capacity": new_cap})
        notes.append(f"تغيير سعة المخزن إلى `{new_cap}`.")

    prod_match = re.search(r"(?:عدد\s*المنتجين|منتجين|producers)\s*(?:إلى|=|:)?\s*(\d+)", lower)
    cons_match = re.search(r"(?:عدد\s*المستهلكين|مستهلكين|consumers)\s*(?:إلى|=|:)?\s*(\d+)", lower)
    if prod_match or cons_match:
        controls.append({
            "action": "RECONFIGURE",
            "num_producers": max(1, min(6, int(prod_match.group(1)))) if prod_match else counts["PRODUCERS"],
            "num_consumers": max(1, min(6, int(cons_match.group(1)))) if cons_match else counts["CONSUMERS"],
        })
        notes.append("تحديث عدد خيوط المنتجين/المستهلكين.")

    # 4) التحكم بالألوان / الثيم
    color_hex = _extract_color(lower)
    if color_hex and any(w in lower for w in ("لون", "بدل", "غير", "غيّر", "color", "ثيم", "خلفية", "خانات", "running", "blocked")):
        if any(w in lower for w in ("خانات", "مخزن", "buffer", "slot")):
            theme_updates["filledSlotColor"] = color_hex
            notes.append(f"تغيير لون الخانات المشغولة إلى `{color_hex}`.")
        elif any(w in lower for w in ("خلفية", "background", "شاشة")):
            theme_updates["bgSage"] = color_hex
            notes.append(f"تغيير لون خلفية المنصة إلى `{color_hex}`.")
        elif "running" in lower or "يعمل" in lower:
            theme_updates["runningColor"] = color_hex
            notes.append(f"تغيير لون حالة RUNNING إلى `{color_hex}`.")
        elif "blocked" in lower or "محجوب" in lower:
            theme_updates["blockedColor"] = color_hex
            notes.append(f"تغيير لون حالة BLOCKED إلى `{color_hex}`.")
        else:
            theme_updates["accentPrimary"] = color_hex
            theme_updates["filledSlotColor"] = color_hex
            notes.append(f"تحديث اللون الرئيسي ولون الخانات إلى `{color_hex}`.")

    # 5) التشغيل / الإيقاف المؤقت / الخطوة
    if any(w in lower for w in ("step", "خطوة", "تقدم")):
        controls.append({"action": "STEP", "steps": 1})
        notes.append("تنفيذ خطوة واحدة حقيقية في المحاكاة (`STEP FORWARD`).")
    elif any(w in lower for w in ("pause", "إيقاف مؤقت", "ايقاف مؤقت", "أوقف", "اوقف", "توقف")):
        controls.append({"action": "PAUSE"})
        notes.append("إيقاف المحاكاة مؤقتًا (`PAUSE`).")
    elif any(w in lower for w in ("play", "start", "تشغيل", "شغّل", "شغل", "استمر")):
        controls.append({"action": "PLAY"})
        notes.append("تشغيل المحاكاة (`PLAY`).")

    # 6) فتح/إغلاق النوافذ
    win_map = {
        "سجل": "win-logs",
        "logs": "win-logs",
        "خيوط": "win-threads",
        "threads": "win-threads",
        "سرعة": "win-controls",
        "سعة": "win-controls",
        "تحكم": "win-controls",
        "مساعد": "win-assistant",
    }
    if any(w in lower for w in ("افتح", "اعرض", "أظهر", "اظهر", "أغلق", "اغلق", "أخف", "اخف")):
        is_close = any(w in lower for w in ("أغلق", "اغلق", "أخف", "اخف", "إغلاق"))
        for key, win_id in win_map.items():
            if key in lower:
                theme_updates.setdefault("windows", {})[win_id] = not is_close
                notes.append(f"{'إغلاق' if is_close else 'فتح'} نافذة `{win_id}`.")
                break

    if controls or theme_updates:
        return ParsedAction(
            "CONTROL_AND_THEME",
            {"controls": controls, "theme": theme_updates, "query": cleaned},
            "تم تنفيذ الأوامر:\n- " + "\n- ".join(notes),
        )

    return ParsedAction("EXPLAIN", {"query": cleaned}, "")

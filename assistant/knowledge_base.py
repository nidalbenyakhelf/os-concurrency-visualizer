import json
import os
from typing import Any, Dict, List, Optional
from urllib.error import URLError
from urllib.request import Request, urlopen

from assistant.intent_parser import is_in_project_scope

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")

STRICT_SYSTEM_PROMPT = """أنت مساعد ذكي محلي مخصص حصريًا لمشروع محاكاة التزامن في أنظمة التشغيل (مشكلة المنتج والمستهلك Producer–Consumer باستعمال Semaphores: empty و full و mutex ومخزن محدود Bounded Buffer، وقصة مطبخ المطعم: طباخون ونُدُل ورفّ تقديم بسعة محدودة).

قواعد صارمة لا يجوز مخالفتها أبدًا:
1. أنت لا تعرف ولا تجيب عن أي شيء خارج هذا المشروع نهائيًا (حتى لو سُئلت عن الرياضيات البسيطة مثل 1 + 1 أو أي معرفة عامة). إذا كان السؤال خارج المشروع، أجب فقط بأنك مخصص لمشروع محاكاة التزامن (Producer–Consumer) فقط ولا تجيب عن مواضيع خارج المشروع.
2. اشرح المفاهيم وحالة المحاكاة بوضوح وبأسلوب خطوة بخطوة (1، 2، 3...) مع ربط الشرح بالبيانات الحية للمحاكاة وبالمصطلحات التقنية (empty، full، mutex، Critical Section، Race Condition، Overflow، Underflow، RUNNING، BLOCKED).
3. اجعل إجاباتك دقيقة ومباشرة وبالعربية مع الإبقاء على المصطلحات التقنية الإنجليزية عند الحاجة.
"""


def _summarize_live_state(state: Optional[Dict[str, Any]]) -> str:
    if not state or not state.get("workers"):
        return ""
    buf = state.get("buffer", [])
    cap = state.get("capacity", 4)
    mode = state.get("mode", "PAUSE")
    tick = state.get("tick", 0)
    empty_c = state.get("empty_count", 0)
    full_c = state.get("full_count", 0)
    mutex_owner = state.get("mutex_owner") or "FREE"

    workers_lines = []
    for wid, w in state["workers"].items():
        workers_lines.append(
            f"- {wid} ({w.get('role')}): {w.get('state')} | الخطوة: {w.get('last_action')} | السبب: {w.get('reason')}"
        )

    logs = state.get("logs", [])[-4:]
    return (
        f"الحالة الحالية للمحاكاة:\n"
        f"- الوضع: {mode} | Tick: #{tick}\n"
        f"- المخزن (رف التقديم): {len(buf)}/{cap} -> {buf}\n"
        f"- السيمافور: empty={empty_c}, full={full_c}, mutex={mutex_owner}\n"
        f"- الخيوط:\n" + "\n".join(workers_lines) + "\n"
        f"- آخر الأحداث:\n" + "\n".join(logs)
    )


def _call_local_llama(
    query: str,
    state_summary: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Optional[str]:
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": STRICT_SYSTEM_PROMPT},
    ]
    if state_summary:
        messages.append({"role": "system", "content": state_summary})

    if history:
        for msg in history[-6:]:
            role = msg.get("role")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": query})

    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.2},
    }).encode("utf-8")

    req = Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            reply = (data.get("message") or {}).get("content", "").strip()
            return reply or None
    except (URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _fallback_step_by_step_answer(query: str, state: Optional[Dict[str, Any]] = None) -> str:
    q = query.lower().strip()
    live = _summarize_live_state(state)

    if any(k in q for k in ("خطوة بخطوة", "اشرح", "كيف يعمل", "ماذا يحدث", "حالة", "step", "explain")):
        buf = (state or {}).get("buffer", [])
        cap = (state or {}).get("capacity", 4)
        empty_c = (state or {}).get("empty_count", cap)
        full_c = (state or {}).get("full_count", 0)
        mutex_owner = (state or {}).get("mutex_owner") or "متاح (FREE)"
        return (
            "شرح التنفيذ خطوة بخطوة في محاكاة المنتج والمستهلك (Producer–Consumer):\n"
            "1. **قيد السعة (`empty` / `full`):** ينفّذ المنتِج `wait(empty)` قبل الإضافة لمنع `Buffer Overflow`، وينفّذ المستهلِك `wait(full)` قبل السحب لمنع `Buffer Underflow`.\n"
            "2. **الدخول إلى القسم الحرج (`wait(mutex)`):** يأخذ الخيط قفل `mutex` لضمان عدم تداخل خيطين في المخزن في نفس اللحظة ومنع `Race Condition`.\n"
            "3. **التعديل على المخزن (`Buffer`):** يُضاف عنصر أو يُسحب عنصر من المخزن المحدود.\n"
            "4. **تحرير القفل والإشارة (`signal`):** يُحرَّر `mutex` ثم يُنفَّذ `signal(full)` بعد الإنتاج أو `signal(empty)` بعد الاستهلاك.\n\n"
            f"الوضع اللحظي الآن: المخزن `{len(buf)}/{cap}`، `empty={empty_c}`، `full={full_c}`، `mutex={mutex_owner}`."
        )

    return (
        "أنا مساعد مخصص لمشروع **محاكاة التزامن (Producer–Consumer)** فقط.\n"
        "يمكنني شرح `empty` و`full` و`mutex` و`Critical Section` و`Race Condition` و`Overflow/Underflow` خطوة بخطوة، "
        "أو تنفيذ أوامر التحكم بالسرعات والسعة والخيوط والألوان والنوافذ."
        + (f"\n\n{live}" if live else "")
    )


def answer_concept(
    query: str,
    state: Optional[Dict[str, Any]] = None,
    history: Optional[List[Dict[str, str]]] = None,
) -> str:
    if not is_in_project_scope(query):
        return (
            "عذرًا، أنا نموذج مخصص لمشروع **محاكاة التزامن (Producer–Consumer)** فقط، "
            "ولا أجيب عن أي أسئلة أو معلومات خارج هذا المشروع."
        )

    state_summary = _summarize_live_state(state)
    llm_reply = _call_local_llama(query, state_summary=state_summary, history=history)
    if llm_reply:
        return llm_reply

    return _fallback_step_by_step_answer(query, state=state)

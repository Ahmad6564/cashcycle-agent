"""Chase message templates and the optional LLM-polish prompt (blueprint 5.4).

Messages are built deterministically from templates so the Collector works with
no LLM. When a client is available, a polish step may tighten tone within hard
constraints (facts unchanged, <= 120 words, no threats); the template output is
always the fallback.
"""

from __future__ import annotations

from string import Template

PROMPT_VERSION = "1.0"

# Tone phrase per cadence level, English.
_TONE_EN = {
    "friendly": "A quick friendly heads-up that",
    "polite": "A gentle reminder that",
    "firm": "We'd appreciate your prompt attention:",
    "formal": "This is a formal reminder that",
}
_TONE_AR = {
    "friendly": "تذكير ودّي بأن",
    "polite": "تذكير لطيف بأن",
    "firm": "نرجو سرعة الاهتمام:",
    "formal": "هذا تذكير رسمي بأن",
}

_BODY_EN = Template(
    "$opener invoice $number for $amount "
    "(PO $po) was due on $due_date.\n"
    "Could you confirm it is scheduled in your next payment run? "
    "If anything is missing from our side, tell us and we will send it the same day.\n\n"
    "Kind regards,\n$supplier Accounts"
)
_BODY_AR = Template(
    "$opener الفاتورة رقم $number بمبلغ $amount "
    "(أمر شراء $po) كان استحقاقها في $due_date.\n"
    "نرجو تأكيد إدراجها ضمن دفعتكم القادمة. "
    "وإن كان ينقصنا أي مستند فأخبرونا لنرسله في نفس اليوم.\n\n"
    "مع خالص التقدير،\nحسابات $supplier"
)


def build_subject(number: str, amount: str, due_date: str) -> str:
    return f"Invoice {number} — {amount} due {due_date}"


def build_body(
    *,
    language: str,
    tone: str,
    number: str,
    amount: str,
    po: str,
    due_date: str,
    supplier: str,
) -> str:
    tmpl = _BODY_AR if language == "ar" else _BODY_EN
    opener = (_TONE_AR if language == "ar" else _TONE_EN).get(
        tone, _TONE_EN["polite"]
    )
    return tmpl.substitute(
        opener=opener, number=number, amount=amount, po=po or "—",
        due_date=due_date, supplier=supplier,
    )


POLISH_SYSTEM = (
    "You tighten a dunning (payment-reminder) email for an SME's accounts team. "
    "Keep every fact identical, keep it under 120 words, stay courteous, never "
    "threaten. Return JSON only: {\"subject\": str, \"body\": str}."
)


__all__ = ["POLISH_SYSTEM", "PROMPT_VERSION", "build_body", "build_subject"]

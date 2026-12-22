from __future__ import annotations

import re
from typing import Any

from app.services.combat import allowed_numbers_from_events
from app.services.llm import _is_degenerate

_RESULT_NUMBER = r"(?<![\w+\-−])(?<![+\-−]\s)\d+(?!\s*[dд]\d)"
_RESULT_NUMBER_RE = re.compile(_RESULT_NUMBER)
_ROLL_WORD_FORMS = (
    r"(?:бросок|броска|броски|бросил|бросила|бросило|бросили|"
    r"выбросил|выбросила|выбросило|выбросили)"
)
_ALWAYS_FABRICATION_PATTERNS = (
    re.compile(
        rf"\bитог\w*\s+атаки\b\s*[:=—–-]?\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bпротив\s+ac\b\s*[:=—–-]?\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bурон\w*\b[^\n.!?]{{0,15}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bинициатив\w*\b\s*[:=—–-]?\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:восстановил\w*|восстановлено|вернул\w*|возвратил\w*)\b"
        rf"[^\n.!?]{{0,20}}{_RESULT_NUMBER}\s*"
        rf"(?:хит\w*|ячейк\w*|кост\w*|очк\w*|заряд\w*|"
        rf"применени\w*|использовани\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:восстановил\w*|восстановлено|вернул\w*|возвратил\w*)\b"
        rf"[^\n.!?]{{0,20}}"
        rf"(?:хит\w*|ячейк\w*|кост\w*|очк\w*|заряд\w*|"
        rf"применени\w*|использовани\w*)"
        rf"[^\n.!?]{{0,12}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bярост\w*\b[^\n.!?]{{0,30}}"
        rf"(?:бонус\w*|урон\w*|добавля\w*|даёт|дает|прибав\w*)"
        rf"[^\n.!?]{{0,15}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bярост\w*\b[^\n.!?]{0,15}[+\-−]\s*\d+",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:остал\w*|остаётся)\b[^\n.!?]{{0,20}}{_RESULT_NUMBER}\s*"
        rf"(?:применени\w*|использовани\w*|очк\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:применени\w*|использовани\w*|очк\w*\s+фокус\w*)\b"
        rf"[^\n.!?]{{0,25}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
)
_ROLL_FABRICATION_PATTERNS = (
    re.compile(
        rf"\bитог\w*\s+(?:проверки|броска)\b\s*[:=—–-]?\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bитог\b\s*[:=]\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b{_ROLL_WORD_FORMS}\b[^\n.!?]{{0,25}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bd20\b[^\n.!?]{{0,20}}{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bпротив\s+(?:dc|сложност\w*)\b\s*[:=—–-]?\s*{_RESULT_NUMBER}",
        re.IGNORECASE,
    ),
)
_UNTRANSLATED_TERMS_RE = re.compile(
    r"\b(?:pact|patron|warlock)\b|\bпатрон\w*",
    re.IGNORECASE,
)
_MIXED_SCRIPT_RE = re.compile(
    r"(?:[A-Za-z]+[А-Яа-яЁё]+|[А-Яа-яЁё]+[A-Za-z]+)"
)
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")
_CYRILLIC_LETTER_RE = re.compile(r"[А-Яа-яЁё]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_ENGLISH_STOPWORDS = frozenset(
    {
        "the",
        "you",
        "your",
        "this",
        "that",
        "what",
        "how",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "she",
        "they",
        "them",
        "their",
        "there",
        "here",
        "will",
        "would",
        "could",
        "should",
        "when",
        "where",
        "who",
        "why",
        "just",
        "very",
        "wait",
        "please",
        "sorry",
        "hello",
        "yes",
    }
)

def _has_untranslated_terms(content: str) -> bool:
    return _UNTRANSLATED_TERMS_RE.search(content) is not None


def _is_capitalized_latin(token: str) -> bool:
    return (
        token[0].isupper()
        and _LATIN_WORD_RE.fullmatch(token) is not None
    )


def _has_language_corruption(content: str) -> bool:
    if _MIXED_SCRIPT_RE.search(content):
        return True
    latin_letters = len(_LATIN_LETTER_RE.findall(content))
    cyrillic_letters = len(_CYRILLIC_LETTER_RE.findall(content))
    if latin_letters >= 20 and latin_letters > cyrillic_letters * 2:
        return True
    tokens = re.findall(r"[A-Za-zА-Яа-яЁё]+", content)
    for index, token in enumerate(tokens):
        if _LATIN_WORD_RE.fullmatch(token) is None:
            continue
        if len(token) < 3:
            continue
        is_lower = token.islower()
        if is_lower:
            previous = tokens[index - 1] if index > 0 else ""
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if _is_capitalized_latin(previous) and _is_capitalized_latin(
                following
            ):
                continue
            return True
        if token.casefold() in _ENGLISH_STOPWORDS:
            return True
    return False


def _has_language_problems(content: str) -> bool:
    return _has_untranslated_terms(content) or _has_language_corruption(content)


def _is_usable_assistant_reply(content: str) -> bool:
    return not _is_degenerate(content, "stop") and not _has_language_problems(
        content
    )


def _has_fabricated_mechanics(
    content: str,
    roll: dict[str, Any] | None = None,
    combat: dict[str, Any] | None = None,
) -> bool:
    allowed = allowed_numbers_from_events(combat)
    banned_patterns = (
        (*_ALWAYS_FABRICATION_PATTERNS, *_ROLL_FABRICATION_PATTERNS)
        if roll is None and combat is None
        else _ALWAYS_FABRICATION_PATTERNS
    )
    for pattern in banned_patterns:
        for match in pattern.finditer(content):
            numbers = _RESULT_NUMBER_RE.findall(match.group(0))
            if not numbers:
                return True
            if any(int(value) not in allowed for value in numbers):
                return True
    if roll is None and combat is None:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            if "инициатив" not in line.casefold():
                continue
            window = " ".join(lines[index : index + 6])
            if len(_RESULT_NUMBER_RE.findall(window)) >= 2:
                return True
    return False

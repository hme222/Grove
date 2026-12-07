"""A short filter for words that can never be right to send to another person.

It is a first line, not a guarantee: whole words only (so gardening words are safe), simple disguises undone, a plain
refusal, and a log line that says where and who, never what. Reports and blocking handle everything it cannot.
The word list is the plain text file `blocked_terms.txt`, so it can be reviewed and extended without touching code.
"""
import logging
import re
import unicodedata
from pathlib import Path
from typing import Iterable, List, Optional

from fastapi import HTTPException

import security_log

REFUSAL = "That has words that aren’t allowed here. Please reword it and try again."
# Only substitutions that spell a letter far more often than they end a sentence or mean something else.
_LEET = str.maketrans({"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_FILE = Path(__file__).with_name("blocked_terms.txt")

_terms: Optional[List[str]] = None
_patterns: Optional[list] = None


def _load() -> List[str]:
    out = []
    for line in _FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip().lower()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def set_terms(terms: Optional[Iterable[str]]) -> None:
    """Replace the list (tests use harmless stand-ins). None goes back to the shipped file."""
    global _terms, _patterns
    _terms = [t.strip().lower() for t in terms] if terms is not None else None
    _patterns = None


def terms() -> List[str]:
    global _terms
    if _terms is None:
        _terms = _load()
    return _terms


def _compiled() -> list:
    global _patterns
    if _patterns is None:
        _patterns = [re.compile(r"\b" + r"\s+".join(re.escape(w) for w in t.split()) + r"s?\b") for t in terms() if t]
    return _patterns


def _normalized(text: str, one: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("'", "").replace("’", "")
    text = text.translate(_LEET).replace("1", one)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _joined(spaced: str) -> str:
    """"b l o r p" -> "blorp": runs of four or more single letters are one word typed with gaps."""
    out, run = [], []
    for tok in spaced.split():
        if len(tok) == 1 and tok.isalpha():
            run.append(tok)
            continue
        if run:
            out.append("".join(run) if len(run) >= 4 else " ".join(run))
            run = []
        out.append(tok)
    if run:
        out.append("".join(run) if len(run) >= 4 else " ".join(run))
    return " ".join(out)


def find_blocked(text) -> bool:
    if not text or not str(text).strip():
        return False
    patterns = _compiled()
    for one in ("i", "l"):
        plain = _normalized(str(text), one)
        for candidate in (plain, _joined(plain)):
            if any(p.search(candidate) for p in patterns):
                return True
    return False


def check(text, surface: str, user_id: str) -> None:
    """Refuse, plainly, text with a blocked word. Logs the place and the person, never the words."""
    if find_blocked(text):
        security_log.event("content.refused", logging.WARNING, surface=surface, user_id=user_id)
        raise HTTPException(status_code=400, detail=REFUSAL)

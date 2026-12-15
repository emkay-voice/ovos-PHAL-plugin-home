"""Finding what the user means by a name – without knowing the language.

The skill takes away the words around the name ("turn on", "in the",
"please"); what reaches us is a name as the user said it: "lampen over
bordet", "køkkenet", "the floor lamp". We match it against the names and
aliases in the home with rules that work in most languages:

* case, punctuation and accents in the user's own spelling are kept apart
  from the words: "Køkken" and "køkken" are the same word;
* a word matches a longer or shorter form of itself, so the Danish/Swedish
  definite forms ("lampen", "køkkenet") and plurals ("lamps") find "lampe",
  "køkken", "lamp";
* a word with a small typo still matches (a ratio over 0.8).
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_WORD = re.compile(r"[\w]+", re.UNICODE)

#: a whole match must score at least this
THRESHOLD = 0.75
#: two matches closer than this are too close to choose between
MARGIN = 0.1
#: a score this high is the name or an alias said exactly, word for word
EXACT = 0.999


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", (text or "").casefold())
    return _WORD.findall(text)


def word_score(a: str, b: str) -> float:
    if a == b:
        return 1.0
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) <= 3:
        return 0.9
    r = SequenceMatcher(None, a, b).ratio()
    return r if r >= 0.8 else 0.0


def covers(query: list[str], name: list[str]) -> float:
    """How well the query's words cover the name's words (0..1).

    Every word of the name must be found in the query; words in the query
    that aren't in the name cost a little (they may be a room, or noise).
    """
    if not name or not query:
        return 0.0
    found = []
    for n in name:
        best = max((word_score(q, n) for q in query), default=0.0)
        if best == 0.0:
            return 0.0
        found.append(best)
    score = sum(found) / len(found)
    extra = max(0, len(query) - len(name))
    return score * (0.97 ** extra)


def score(query: str | list[str], names: list[str]) -> float:
    """The best score of a query against a thing's name and aliases."""
    q = words(query) if isinstance(query, str) else query
    best = 0.0
    for name in names:
        n = words(name)
        if not n:
            continue
        whole = SequenceMatcher(None, " ".join(q), " ".join(n)).ratio()
        best = max(best, covers(q, n), whole if whole >= 0.85 else 0.0)
    return best


def mentioned(query: list[str], names: list[str]) -> bool:
    """True if all the words of one of the names are in the query."""
    for name in names:
        n = words(name)
        if n and all(max((word_score(q, w) for q in query), default=0.0) >= 0.9 for w in n):
            return True
    return False


def without(query: list[str], names: list[str]) -> list[str]:
    """The query without the words of the names (a room said with a device)."""
    drop = set()
    for name in names:
        for w in words(name):
            for i, q in enumerate(query):
                if word_score(q, w) >= 0.9:
                    drop.add(i)
    return [q for i, q in enumerate(query) if i not in drop]

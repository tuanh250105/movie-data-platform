"""Shared pickle-safe text feature transforms for Sentiment Analysis (M1)."""
import re

_CONTRACTIONS = [
    (re.compile(r"\bcan't\b", re.I), "cannot"),
    (re.compile(r"\bwon't\b", re.I), "will not"),
    (re.compile(r"\bshan't\b", re.I), "shall not"),
    (re.compile(r"\b([a-z]+)n't\b", re.I), r"\1 not"),
]

_NEGATION_CUES = {
    "not", "no", "never", "neither", "nor", "nothing", "none",
    "nobody", "nowhere", "cannot", "without", "hardly", "barely", "scarcely",
}

_CLAUSE_BREAKS = {
    ".", ",", "!", "?", ";", ":", "but", "however", "although",
    "though", "yet", "while", "whereas", "except", "still", "instead",
}

_SKIP_IN_SCOPE = {
    "a", "an", "the", "of", "to", "in", "on", "at", "for", "with",
    "this", "that", "these", "those", "it", "its", "is", "was", "were",
    "be", "been", "being", "very", "really", "so", "too", "quite", "just",
    "even", "any", "at", "all",
}

_TOKEN_RE = re.compile(r"[a-zA-Z']+|[.,!?;:]")


def apply_negation_scope(text: str, max_scope: int = 4) -> str:
    """
    Tags up to `max_scope` content words following a negation cue with `NOT_`
    until a punctuation or adversative clause break is reached.
    Example: 'This movie is not a waste of time.' -> '... not a NOT_waste of NOT_time .'
    """
    if not isinstance(text, str) or not text:
        return ""
    s = text.lower()
    for pat, repl in _CONTRACTIONS:
        s = pat.sub(repl, s)

    tokens = _TOKEN_RE.findall(s)
    out = []
    remaining = 0
    for tok in tokens:
        if tok in _CLAUSE_BREAKS:
            remaining = 0
            if tok.isalpha():
                out.append(tok)
            continue
        if tok in _NEGATION_CUES:
            remaining = max_scope
            out.append(tok)
            continue
        if remaining > 0:
            if tok in _SKIP_IN_SCOPE:
                out.append(tok)
            else:
                out.append(f"NOT_{tok}")
                remaining -= 1
        else:
            out.append(tok)
    return " ".join(out)


def transform_negation_corpus(texts):
    """Top-level pickle-safe callable for sklearn FunctionTransformer."""
    return [apply_negation_scope(t) for t in texts]

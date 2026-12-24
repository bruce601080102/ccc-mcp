"""The one-line name a task is listed under, like a git commit subject.

ChatGPT is asked to write it when it starts a change, and a person may rename it. When neither happened (older
tasks, or a caller that gave none) it is taken from the requirement: its first sentence without the bracketed
asides and the leading filler. Nothing is decided from a title; the requirement stays as written."""

import re

LIMIT = 60
_LEAD = re.compile(
    r"^(?:[#>*\-\s]+|please\s+|can you\s+|could you\s+|help me\s+|i (?:want|need) (?:you )?to\s+|let'?s\s+|"
    r"(?:the )?user (?:has )?(?:confirmed|asked|wants|requested)(?: that| to)?[:,]?\s+|"
    r"使用者(?:已經|已)?(?:確認|要求|希望|授權|同意)(?:要|開始)?[：:，,]?\s*|"
    r"幫我們(?:的)?|幫我|請你|請|麻煩你|麻煩|我想要|我想|我要|可以幫我|能不能幫我)+(?![\s，,]*[的之們])",
    re.IGNORECASE,
)
_ASIDE = re.compile(r"（[^（）]*）|\([^()]*\)|【[^【】]*】")
_SENTENCE_END = re.compile(r"[。！？!?；;\n]|\.(?=\s|$)")


def short_title(requirement, limit=LIMIT):
    """A title from the requirement itself, or "" when it has no words."""
    first = next((line.strip() for line in str(requirement or "").splitlines() if line.strip()), "")
    text = _LEAD.sub("", _ASIDE.sub("", first)).strip()
    text = (_SENTENCE_END.split(text, maxsplit=1)[0] or text).strip(" ,.:;，。：；、-")
    if len(text) > limit:
        # cut at the last pause that still leaves something to read, else cut the words
        pause = max(text.rfind(mark, 0, limit) for mark in ("，", ", ", "：", ": ", "、"))
        text = text[:pause] if pause >= limit // 3 else text[: limit - 1].rstrip() + "…"
    return text.strip(" ,.:;，。：；、-") or first[:limit]

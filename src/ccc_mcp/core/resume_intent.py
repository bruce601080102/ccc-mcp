"""Local comparison against examples of continuing, discussing and starting over."""
import re

from .memory_match import fold, phrase_similarity

# Examples cover intent, not project vocabulary. Score both alternatives before
# looking at any project history. Ties and weak matches never select a room.
_RESUME = (
    "繼續", "接續", "接著做", "繼續做", "繼續下去", "接著往下做", "往下做",
    "接續上次對話", "接續上次的對話", "接著剛才的做", "接續上一個對話", "繼續上一個聊天室的內容", "延續上次討論",
    "接續上次的進度", "上次沒做完的接著做", "接著上次沒做完的工作", "把之前沒做完的做完", "繼續上次的工作", "接著上一段對話",
    "從上次停下來的地方繼續", "從剛剛聊到一半的地方接著做", "接回前面的話題",
    "回到上一個聊天室繼續", "接著前面的進度往下做", "剛才那個接著弄",
    "resume", "continue", "go on", "pick up where we left off", "continue the previous chat",
    "resume our last conversation", "continue from last time", "resume the previous task",
)
_DISCUSS = (
    "接續上次對話的格式", "沿用之前的設定", "上次對話", "上次對話的內容", "上一個對話", "上一個聊天室的內容", "上次的進度", "剛剛聊了什麼", "列出之前沒做完的",
    "說明如何繼續", "如何接續上一個對話", "摘要上一個對話", "找出前面的話題",
    "開始新的對話", "換個話題", "previous chat", "last conversation", "summarize the previous chat",
)
_VETO = re.compile(
    r"[?？「」『』`]|然後|刪除|清除|格式|風格|範例|規則|語氣|取消|重述|列出|查看|查詢|不要|不必|不用|不需|不想|不接|不繼|別|先停|忽略|重來|重新開始|另開|"
    r"為什|怎[樣麼]|如何|能否|可否|能不能|有沒有|是否|會不會|可不可以|嗎|什麼|解釋|說明|摘要|總結|翻譯|"
    r"\b(?:not|never|don't|stop|ignore|why|how|what|can|could|would|explain|summari[sz]e|translate)\b", re.I)
_PREFIX = re.compile(r"^(?:(?:好(?:的|啊)?|那就|請|麻煩你?|幫我|我想要?|please )[ ,]*)+")


def _canonical(text):
    # Normalize interchangeable fragments in both examples and input. A match
    # here never triggers a handoff by itself.
    text = re.sub("上(?:一?[則段輪個場回條篇])|前一[則段輪個場回條篇]|前面|之前", "上次", text)
    text = re.sub("聊天室|聊天|對談", "對話", text)
    text = re.sub("繼續|接著|接回|延續|承接", "接續", text)
    return text.replace("剛剛", "剛才").replace("弄完", "做完")


_POSITIVE = frozenset(map(_canonical, _RESUME))
_NEGATIVE = frozenset(map(_canonical, _DISCUSS))


def scores(prompt):
    """Return evidence for continuation and for a competing interpretation."""
    if len(prompt) > 96:
        return 0., 0.
    text = fold(prompt).strip(" .!,").translate(str.maketrans("继续对话个则讨论别吗", "繼續對話個則討論別嗎"))
    if not text or _VETO.search(text):
        return 0., 0.
    text = _PREFIX.sub("", text.strip("。"))
    text = re.sub(r"(?<=[一-鿿])[ ,]+(?=[一-鿿])", "", text).rstrip("啊吧喔。")
    if not text or len(text) > 48:
        return 0., 0.
    text = _canonical(text)
    score = max(phrase_similarity(text, example) for example in _POSITIVE)
    alternative = max(phrase_similarity(text, example) for example in _NEGATIVE)
    return score, alternative


def resume_intent(prompt):
    score, alternative = scores(prompt)
    return score >= .74 and score - alternative >= .06

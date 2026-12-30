"""Resolve explicit field revisions locally, without rewriting the source conversations."""
import re

from .memory_match import fold, setting, units

# Keep the whole subject (including any tenant or scope) in the identity. Fuzzy
# similarity selects evidence, but is never enough to erase a different field.
_SCOPE = re.compile(r"(?:正式|生產|生产|測試|测试|開發|开发|預備|预备|驗收|验收)(?:環境|环境)|"
                    r"\b(?:production|staging|development|sandbox|dev|prod|qa)\b")
_CHANGE = re.compile(r"^(.{2,64}?)(?:又?改(?:成|為|为|回|由)|調整為|调整为|更新為|更新为|改用|設為|设为|"
                     r"\s+(?:is now|changed to|updated to|set to)\s+|\s+is\s+|為|为|是|[：:])\s*(.{1,64})$")
_CANCEL = re.compile(r"^(?:(?:取消|撤銷|撤销|廢止|废止|撤回|revoke |remove )(.{2,64})|"
                     r"(.{2,64}?)(?:已取消|取消|已失效|作廢|作废|不再適用|不再适用| is revoked))$")
_UNCERTAIN = re.compile(r"[?？]|如果|假設|假如|假设|倘若|例如|舉例|考慮|可能|建議|建议|暫時|暂时|"
                        r"\b(?:if|assuming|suppose|maybe|might|example|temporarily|unless|could|would)\b")
# "在" alone can describe an activity or a condition. Only resolve locations
# when the subject explicitly identifies a place, address or path.
_LOCATION = re.compile(r"^(.{0,56}?(?:地點|地点|地址|位置|會場|会场|場地|场地|路徑|路径|目錄|目录|服務處|服务处|接待處|接待处|辦公室|办公室))"
                       r"(?:位於|位于|設在|设在|在|搬到|移到|改到|遷至|迁至|移至|改至|改為|改为|改成|是|為|为)\s*.+$")
_CAPACITY = re.compile(r"^(.{0,32}?每[一-鿿])(?:裝得下|装得下|可裝|可装|能裝|能装|可容納|可容纳|能坐|可坐|容量)\s*\d+")
_MEASURE = re.compile(r"^(.{2,40}?(?:限重|上限|下限|間隔|间隔|期限|時限|时限|容量|時長|时长))\s*\d")
_LABEL = re.compile(r"(?:代號|代号|編號|编号|識別碼|识别码|前綴|前缀|分支|幣別|币别|窗口|駕駛|驾驶|站|locale|identifier|code)$")
# The same expense, document or process may have several independent roles.
# Preserve the action in the identity so changing a reviewer keeps the owner.
_ASSIGNMENT = re.compile(r"^(.{2,48}?)(?:改由|交由|由)([一-鿿a-z0-9_-]{1,20})"
                         r"(負責|负责|審核|审核|核准|支付|負擔|承担|保管|維護|维护|簽收|签收|管理|驗收|验收)$")
_PREFACE = re.compile(r"(?:順帶|順便|再|先|補充)?(?:說|講|提|提醒|補充)(?:一[句下點]|一下子)?[，。；;]?")
_SPLIT = re.compile(r"[^。，；;！？!?]+[。，；;！？!?]?")

def _field(clause):
    clause = clause.strip().rstrip("。，；;.!！")
    key = setting(clause)
    if key:
        return key
    text = fold(clause)
    if match := _CANCEL.fullmatch(text):
        name = match[1] or match[2]
    elif match := _LOCATION.fullmatch(text):
        name = match[1]
    elif match := _ASSIGNMENT.fullmatch(text):
        name = match[1] + " " + match[3]
    elif match := _CHANGE.fullmatch(text):
        name = match[1]
        verb = text[match.end(1):match.start(2)].strip()
        # Two descriptions ("layout is responsive", "layout is accessible")
        # can both hold. Require an explicit change or a scalar value.
        if verb in {"is", "為", "为", "是", ":"} and not (
                re.match(r"[-+]?\d|true\b|false\b", match[2])
                or (_LABEL.search(name) and re.fullmatch(r"[\w.-]{1,32}", match[2]))):
            return ""
    elif match := _MEASURE.match(text):
        name = match[1]
    elif match := _CAPACITY.match(text):
        name = match[1] + "容量"
    else:
        return ""
    name = name.strip().removeprefix("the ")
    # Preserve the exact spelling of environment keys, including their scope.
    if "_" in name and (pos := clause.lower().find(name)) >= 0:
        return clause[pos:pos + len(name)]
    if name in {"this", "that", "it", "這個", "那個", "这个", "那个"}:
        return ""
    return name if len(name) >= 2 else ""


_SENTENCE = re.compile(r"(?<=[。！])|(?<=\.)\s+")
_REPLY = re.compile(r"^(?:請|请)?只(?:要|需)?(?:回覆|回复|回答|輸出|输出|寫|写|回)|"
                    r"^(?:please )?(?:reply|return|answer|output|respond)(?: with)? only\b", re.I)


def subject_terms(text, tokenize):
    if _UNCERTAIN.search(fold(text)):
        return set()
    return tokenize(" ".join(_SCOPE.sub("", fold(_field(p))) for p in _SPLIT.findall(text)))


def fact_prefix(line):
    """Separate complete facts from a follow-up question or one-off reply format."""
    if not re.search(r"[?？只]|\bonly\b", line, re.I):
        return line
    line = line.rstrip()
    sentences = _SENTENCE.split(line)
    if not sentences[-1]:
        sentences.pop()
    end = len(sentences)
    if end > 1 and _REPLY.match(sentences[-1].strip()):
        end -= 1
    if end > 1 and re.search(r"[?？]", sentences[end - 1]):
        end -= 1
    if not 0 < end < len(sentences):
        return line
    # Never import a hypothetical, a dangling question or part of a secret.
    boundary = list(_SENTENCE.finditer(line))[end - 1]
    prefix = line[:boundary.start()].rstrip()
    if _UNCERTAIN.search(fold(prefix)) or not any(_field(p) for p in _SPLIT.findall(prefix)):
        return line
    return prefix


class ActiveRules:
    """Resolve only source-backed statements, in authority then newest-first order."""
    def __init__(self, request):
        self.query = fold(request)
        self.scopes = set(_SCOPE.findall(self.query))
        self.latest = {}
        self.fields = {}
        self.revised = set()

    def observe(self, records):
        history = re.search(r"變更歷程|歷史版本|历次变更|歷次變更|歷史紀錄|version history|change history", self.query)
        for record in records:
            kind, _, text, _ = record
            if (not history and kind in ("project rule", "prior request", "chat statement")
                    and not _UNCERTAIN.search(fold(text))):
                parts = [(p, _field(p)) for p in _SPLIT.findall(text)]
                if any(k for _, k in parts):
                    self.fields[record] = parts
                    for i in reversed(range(len(parts))):
                        key = parts[i][1]
                        if key:
                            if key in self.latest:
                                self.revised.add(key)
                            self.latest.setdefault(key, (record, i))
            yield record

    def linked_location(self, ranked):
        """If a matched instruction also named a venue, check for a later move by that exact name."""
        if not re.search(r"哪|何處|何处|位置|地點|地点|地址|\bwhere\b", self.query):
            return ""
        places = {key for _, _, _, stamp, kind, src, text in ranked[:4]
                  for part, key in self.fields.get((kind, src, text, stamp), ())
                  if key and key not in self.query and _LOCATION.fullmatch(fold(part.rstrip("，。；;")))}
        return next(iter(places)) if len(places) == 1 else ""

    def follow_move(self, key, records):
        previous, _ = self.latest[key]
        if previous[0] == "project rule":
            return
        for kind, src, text, stamp in records:
            if (kind not in ("chat statement", "prior request") or stamp <= previous[3]
                    or _UNCERTAIN.search(fold(text))):
                continue
            for part in reversed(_SPLIT.findall(text)):
                if _field(part) == key:
                    # Do not import unrelated clauses, or expand the filtered
                    # quote into a dialogue that includes them.
                    updated = ("prior request", src, part, stamp)
                    self.fields[updated] = [(part, key)]
                    self.latest[key] = (updated, 0)
                    return

    def _single_assignment(self):
        """Narrow an exact who-question only if no other subject or condition remains."""
        if not re.search(r"誰|谁|哪位|何人", self.query):
            return ""
        for key in self.latest:
            subject, _, action = key.rpartition(" ")
            if subject and subject in self.query and action in self.query:
                rest = self.query.replace(subject, "", 1).replace(action, "", 1)
                if re.fullmatch(r"(?:請問|请问|目前|現在|现在|是|由|誰|谁|哪位|何人|的|呢|[?？。\s])+", rest):
                    return key
        return ""

    def prioritize(self, ranked, tokenize):
        """Use matches as pointers. Keep unaffected clauses, with their own provenance."""
        if not self.fields:
            return sorted(ranked, key=lambda r: r[4] not in ("decision", "project rule"))
        # Two revisions of one subject are not two unrelated weak matches.
        # Resolve just one unambiguous, named subject on a short question.
        if not ranked and len(self.query) <= 80 and re.search(r"誰|谁|哪位|何人", self.query):
            found = [k for k in self.revised if re.match(r"[一-鿿]{2}", k) and self.query.startswith(k[:2])
                     and re.search(r"窗口|負責人|负责人|聯絡人|联系人|承辦人|承办人|代表|主管|駕駛|驾驶", k)]
            if len(found) == 1 and len({k for k in self.latest if k.startswith(found[0][:2])}) == 1:
                (kind, source, text, stamp), _ = self.latest[found[0]]
                ranked = [(0, False, 1, stamp, kind, source, text)]
        pinned, rest = [], []
        assignment = self._single_assignment()
        emitted = set()
        # A shared environment or part of an already matched name isn't another
        # requested setting. Keep independent hints (including units) for multi-part queries.
        subjects = {_SCOPE.sub("", fold(key)).strip() for key in self.latest}
        direct = {s for s in subjects if len(s) >= 2 and s in self.query}
        other = _SCOPE.sub("", self.query)
        for name in sorted(direct, key=lambda s: (-len(s), s)):
            other = other.replace(name, " ")
        hints = tokenize(other) if direct else set()
        measures = units(other) if direct else set()

        pending = [(False, (e, s, w), (k, src, t, at)) for e, s, w, at, k, src, t in reversed(ranked)]
        while pending:
            required, score, record = pending.pop()
            if record in emitted:
                continue
            emitted.add(record)
            kind, source, text, stamp = record
            parts = self.fields.get(record)
            if parts:
                if direct and not required and kind != "project rule" and all(
                    key and _SCOPE.sub("", fold(key)).strip() not in direct for _, key in parts
                ) and not (hints & tokenize(text) or measures & units(text)):
                    continue
                keep = []
                for i, (part, key) in enumerate(parts):
                    if (assignment and key != assignment and kind != "project rule"
                            and _ASSIGNMENT.fullmatch(fold(part.strip().rstrip("。，；;.!！")))):
                        continue
                    scope = set(_SCOPE.findall(fold(key))) if key and self.scopes else set()
                    if scope and not self.scopes.intersection(scope):
                        continue
                    if kind != "project rule" and key and self.latest[key] != (record, i):
                        pending.append((True, score, self.latest[key][0]))
                        continue
                    keep.append(part)
                if not keep:
                    continue
                if len(keep) != len(parts):
                    text = "".join(keep).strip()
                    if _PREFACE.fullmatch(text):
                        continue
                    # Do not expand a filtered quote back into superseded dialogue.
                    if kind == "chat statement":
                        kind = "prior request"
            target = pinned if required or kind in ("decision", "project rule") else rest
            target.append((*score, stamp, kind, source, text))
        return pinned + rest

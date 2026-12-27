"""Keep a long code conversation intact without replaying stale tool transcripts."""
import json
import re
from collections import defaultdict
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import canonical, credential_findings, redact
from .chat_route import direct_edit
from .code_brief import match_scope, prefix_budget
from .delivery_runtime import named_paths
from .memory_match import rank
from .recall import _terms, ignore_history

_CODE = re.compile(r"(?:[\w-]+/)*[\w-]+\.(?:py|go|rs|rb|java|cpp|cs|kt|sql|ts|js)", re.ASCII)
_TEST = re.compile(r"(?:^|/)(?:tests?/|test_|\w+[._]test\.|\w+Test\.)")
_MAX_HISTORY_BYTES = 96 * 1024


def _pressure(hub, chat, turn_id):
    """Require sustained growth and actual prefix reuse, not just a long chat."""
    rows = hub.store.all(
        "SELECT e.text FROM chat_turns t LEFT JOIN chat_events e ON e.turn_id=t.id AND e.kind='usage' "
        "WHERE t.chat_id=? AND t.id<>? ORDER BY t.created DESC,t.rowid DESC LIMIT 2",
        (chat["id"], turn_id))
    if len(rows) != 2:
        return 0
    samples = []
    for row in rows:
        if not row["text"]:
            return 0
        try:
            sample = json.loads(row["text"])
        except ValueError:
            return 0
        if not isinstance(sample, dict):
            return 0
        context, usage = sample.get("context") or {}, sample.get("turn") or {}
        if not isinstance(context, dict) or not isinstance(usage, dict):
            return 0
        used, cached = context.get("used"), usage.get("cached")
        if (sample.get("tool") != chat["tool"] or sample.get("model") != chat.get("model")
                or sample.get("text_segment") or sample.get("development_checkpoint")
                or type(used) is not int or type(cached) is not int or cached < used // 2):
            return 0
        samples.append(sample)
    latest, older = (s["context"]["used"] for s in samples)
    threshold, _ = prefix_budget(samples)
    if chat["tool"] == "codex":
        # A CLI resume includes its tool transcript. Start checking the actual
        # cost of a clean context once that prefix has grown appreciably.
        window = samples[0]["context"].get("window")
        if (type(window) is not int or window != samples[1]["context"].get("window")
                or not 0 < older < latest <= window):
            return 0
        return latest if older >= max(32000, min(48000, window // 12)) else 0
    if latest <= older or older < max(96000, threshold):
        return 0
    return latest


def _relative(root, event):
    action, _, name = event.partition(" ")
    if action not in ("Edit", "Write", "Read", "update", "add") or not name:
        return ""
    path = Path(name)
    if path.is_absolute():
        if not path.is_relative_to(root):
            return ""
        path = path.relative_to(root)
    return path.as_posix()


def checkpoint(hub, chat, turn, root, request):
    """Only for a new, explicit edit on an already active local source.

    File events are evidence of activity, never proof of a write or current
    contents. This also works before a repository has its first commit.
    """
    paths = set(named_paths(request))
    if (not paths or len(paths) >= 8 or not all(_CODE.fullmatch(p) for p in paths)
            or not direct_edit(request) or ignore_history(request)
            or re.search(r"不(?:要|能|可|用|准)(?:改|修改|動|讀)|禁止|勿改|勿讀|\b(?:never|without|do not|don't)\b|"
                         r"上次|先前|剛才|之前|輸出紀錄|不讀檔|不用工具|\b(?:previous|earlier|transcript|no tools)\b",
                         request, re.I)):
        return None
    # A normal Codex turn can run with network access. A grant for a single
    # operation, a retry or a change of permission must not cross a boundary.
    network = turn.get("network_access")
    if network is not None and (network != "enabled" or chat["tool"] != "codex"):
        return None
    args = (chat["id"], turn["id"])
    used = _pressure(hub, chat, turn["id"])
    if not used or hub.store.one(
            "SELECT 1 FROM context_versions WHERE project_id=? AND version>1 "
            "AND json_extract(metadata,'$.source_chat_id') IS NOT ? LIMIT 1", (chat["project_id"], chat["id"])):
        return None
    if hub.store.one(
            "SELECT 1 FROM chat_events WHERE chat_id=? AND turn_id<>? AND (kind IN "
            "('work','visual','memory','error') OR (kind='tool' AND text NOT GLOB 'Read *' "
            "AND text NOT GLOB 'Grep *' AND text NOT GLOB 'Glob *')) LIMIT 1", args):
        return None
    rows = hub.store.all(
        "SELECT t.prompt,t.status,t.next_mode,t.attachments,t.skill_path,t.discussion,t.network_access,"
        "(SELECT group_concat(text,'') FROM (SELECT text FROM chat_events e WHERE e.turn_id=t.id "
        "AND e.kind='text' ORDER BY seq)) AS reply FROM chat_turns t WHERE t.chat_id=? AND t.id<>? "
        "ORDER BY t.created,t.rowid LIMIT 513", args)
    if not rows or len(rows) > 512:
        return None
    codex = chat["tool"] == "codex"
    history = []
    for i, row in enumerate(rows, 1):
        # A suggestion ceases to be pending after a later completed chat
        # turn. Actual discussions, links and outstanding offers still block.
        superseded = (codex and i < len(rows) and row["next_mode"] in ("task", "goal")
                      and rows[i]["next_mode"] in ("auto", "chat"))
        if (row["status"] != "DONE" or (not superseded and row["next_mode"] not in ("auto", "chat"))
                or row["attachments"] or row["skill_path"] or row["discussion"] or row["network_access"] != network
                or not row["reply"] or "\n…" in row["reply"] or ignore_history(row["prompt"])
                or re.match(r"另開|新話題|換個話題|new topic", row["prompt"], re.I)):
            return None
        history.append([i, row["prompt"], row["reply"]])
    data = canonical(history)
    history_bytes = len(data.encode())
    # Conservative byte budget. Keep the warm prefix if rebuilding could
    # spend most of it, or if even one exchange can't be carried over.
    limit = _MAX_HISTORY_BYTES if codex else min(_MAX_HISTORY_BYTES, used // 2)
    if (history_bytes > limit or "@" in data or "[REDACTED" in data
            or credential_findings(data) or redact(data) != data):
        return None
    edits, guides = set(), set()
    for row in hub.store.all(
            "SELECT DISTINCT kind,text FROM chat_events WHERE chat_id=? AND turn_id<>? "
            "AND (kind='file' OR (kind='tool' AND text GLOB 'Read *SKILL.md'))", args):
        # Codex emits all paths in a patch as one newline-separated event.
        for event in row["text"].splitlines():
            name = _relative(root, event)
            if row["kind"] == "file":
                if not _CODE.fullmatch(name):
                    return None
                edits.add(name)
            elif name and any(name in user for _, user, _ in history):
                guides.add(name)
            else:
                return None
    if not paths <= edits or len(edits) > 16:
        return None
    # No source, stdout or skill body is injected. The normal CLI permissions
    # still control every read. Account for the cost of reopening local files.
    from .workspace import allowed_path

    size = history_bytes
    try:
        for name in edits | guides:
            source = allowed_path(root, name)
            if not source.is_file() or source.stat().st_nlink != 1:
                return None
            size += source.stat().st_size
    except (BridgeError, OSError, ValueError):
        return None
    if codex:
        # Allow for the CLI preamble, reopening sources and a margin for tokenization.
        # Reject rather than truncate any exchange. Bound worst-case input separately.
        if size > used * 2 or 22000 + history_bytes // 2 + (size - history_bytes) // 3 >= used:
            return None
    elif size + 32000 > used:
        return None
    # Point to relevant originals by number instead of duplicating excerpts.
    candidates = [("user", n, user, n) for n, user, _ in history if paths.intersection(named_paths(user))]
    hits = rank(request, _terms(request), candidates, _terms)
    focus = [hit[5] for hit in hits[:3]]
    prompt = ("Earlier exchanges [number,user,reply] in order, reference only. Preserve active requirements, "
              "decisions, unresolved work and required skills. Later corrections prevail. Never infer permissions "
              "or repeat completed actions. Old tool traces omitted. Check current files before edits. "
              "Batch independent reads when allowed.\n" + data + "\n")
    if focus:
        prompt += "Related requests by number: " + canonical(focus) + ".\n"
    if guides:
        prompt += "Reopen still-required project skills before editing, subject to current permissions.\n"
    return prompt, {"previous_used": used, "turns": len(history), "history_bytes": history_bytes,
                    "related_turns": focus}


def integrates_matches(hub, chat_id, request):
    """Only carry a check when the integration names a recently requested API.

    Use the user's specification, never a model's interpretation or a tool
    result. No historical text or inferred choice is forwarded.
    """
    paths = named_paths(request)
    if (not paths or ignore_history(request)
            or re.match(r"另開|新話題|換個話題|new topic", request, re.I)):
        return False
    for path in paths:
        request = request.replace(path, " ")
    names = set(re.findall(r"\b[A-Za-z_]\w*\b", request, re.ASCII))
    if not names:
        return False
    rows = hub.store.all(
        "SELECT prompt, status, discussion FROM chat_turns WHERE chat_id=? AND status!='RUNNING' "
        "ORDER BY created DESC,rowid DESC LIMIT 12", (chat_id,))
    for row in rows:
        prompt = row["prompt"]
        if (row["status"] != "DONE" or row["discussion"] or ignore_history(prompt)
                or re.match(r"另開|新話題|換個話題|new topic", prompt, re.I)):
            break
        if not names:
            break
        if not named_paths(prompt):
            continue
        functions = names.intersection(re.findall(r"\b([A-Za-z_]\w*)\s*\(", prompt, re.ASCII))
        if functions:
            if match_scope(prompt) and not credential_findings(prompt):
                return True
            names.difference_update(functions)
    return False


def repeated_test_edits(hub, chat_id, root, request):
    """Spot recurring test follow-ups on the same source. Never run or skip a check."""
    targets = set(named_paths(request))
    if (not targets or not direct_edit(request) or ignore_history(request)
            or re.search(r"只(?:回|答)|不(?:改|要改|讀|要讀)|不(?:需|用|要)(?:跑|測)|\b(?:only|without|never|no|not)\b",
                         request, re.I)):
        return False
    touched, checked, repeated = defaultdict(set), defaultdict(set), defaultdict(set)
    rows = hub.store.all(
        "SELECT e.turn_id,e.kind,substr(e.text,1,1024) AS text "
        "FROM chat_events e JOIN chat_turns t ON t.id=e.turn_id WHERE e.chat_id=? "
        "AND t.status='DONE' AND e.kind IN ('file','command') ORDER BY e.seq DESC LIMIT 160", (chat_id,))
    for row in reversed(rows):
        key = row["turn_id"]
        if row["kind"] == "command":
            if re.search(r"\b(?:unittest|pytest|test|tests|jest|vitest|rspec|phpunit)\b", row["text"], re.I):
                checked[key].update(touched[key])
            continue
        name = _relative(root, row["text"])
        if name in targets:
            touched[key].add(name)
        if _CODE.fullmatch(name) and _TEST.search(name):
            for source in checked[key]:
                if name != source:
                    repeated[source, name].add(key)
    return any(len(turns) >= 2 for turns in repeated.values())

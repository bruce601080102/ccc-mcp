"""Per-step checkpoints from the current developer's CLI commentary."""
import json
import re


def batch(cards, instruction):
    # The handoff may repeat the same numbered list in its previous feedback.
    sent = set(re.findall(r"^\d+\. \[([^\]\n]+)\] (.+)\n   -> ", instruction, re.M))
    assigned = {}
    for card in cards:
        claim = card["text"]
        if not claim or card.get("environment") or card.get("state") not in ("open", "sent"):
            continue
        compact = " ".join(claim.split())
        if (card.get("phase_id"), compact) in sent:
            assigned[card["id"]] = compact
        elif instruction.count(claim) == 1:
            assigned[card["id"]] = claim
    return assigned


def decorate(cards, execution):
    if not execution:
        return
    states = json.loads(execution["options"]).get("issue_progress")
    if execution["status"] == "RUNNING" and execution.get("instruction"):
        assigned = batch(cards, execution["instruction"])
        # Older workers may only report the security subset. Never invent a current card.
        states = {**dict.fromkeys(assigned, "pending"), **(states or {})}
    for card in cards:
        state = (states or {}).get(card["id"])
        if state:
            card["progress"] = state if execution["status"] == "RUNNING" or state == "done" else "unconfirmed"


class IssueProgress:
    def __init__(self, cards, instruction, save, done=None, active=()):
        self.save = save
        self.buffer = b""
        self.states = dict(done or {})
        self.instruction = instruction
        self.numbered = []
        assigned = batch(cards, instruction)
        for key in sorted(assigned, key=lambda k: k not in active):
            if key in self.states:
                continue
            claim = assigned[key]
            self.states[key] = "active" if key in active else "pending"
            self.numbered.append(key)
            label = f"#{len(self.numbered)} {claim}"
            if instruction.count(claim) > 1:
                pattern = rf"^(\d+\. \[[^\]\n]+\] ){re.escape(claim)}(?=\n   -> )"
                self.instruction = re.sub(pattern, lambda m: m[1] + label, self.instruction, flags=re.M)
            else:
                self.instruction = self.instruction.replace(claim, label, 1)
        if self.numbered:
            self.instruction += (
                "\nFor numbered fixes, emit a short standalone assistant commentary line CCC START 1 "
                "before working on #1 and CCC DONE 1 when fixed (use each item's number). "
                "Use CCC WAIT 1 if blocked. No extra tool calls. Keep final JSON unchanged."
            )

        if self.numbered and self.numbered[0] in active:
            self.instruction += " Resume interrupted item #1 first from its current partial changes."

    def __call__(self, channel, data):
        if channel:
            return
        lines = (self.buffer + data).split(b"\n")
        self.buffer = lines.pop()[-262144:]
        for line in lines:
            try:
                event = json.loads(line)
                if event.get("type") == "assistant":
                    for part in event["message"]["content"]:
                        if part.get("type") == "text":
                            self.message(part["text"])
                elif event.get("type") == "item.completed" and event["item"]["type"] == "agent_message":
                    self.message(event["item"]["text"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue

    def message(self, text):
        for line in text.splitlines():
            match = re.fullmatch(r"CCC (START|DONE|WAIT) ([1-9]\d{0,3})", line.strip())
            if not match or int(match[2]) > len(self.numbered):
                continue
            key = self.numbered[int(match[2]) - 1]
            state = {"START": "active", "DONE": "done", "WAIT": "waiting"}[match[1]]
            if self.states[key] != state:
                self.states[key] = state
                try:
                    self.save(self.states.copy())
                except Exception:
                    pass  # A display update must never interrupt the worker.

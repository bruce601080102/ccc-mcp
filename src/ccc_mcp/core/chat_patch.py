"""One literal edit with proof of the input version, when the caller handles testing."""
import ast
import re
from dataclasses import dataclass
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import credential_findings, digest, redact
from .chat_document import INCOMPLETE
from .delivery_runtime import named_paths
from .workspace import allowed_path

UNCONFIRMED = "The edit could not be verified. Ask the AI to check the current file before continuing."


@dataclass(frozen=True)
class FilePatch:
    path: str
    marker: str
    grant: str
    expected_sha256: str
    attach: bool

    def instruction(self):
        guidance = ("Keep the input contract, including all valid representations. "
                    "Prefer a simple single pass without redundant copies when safe. ")
        if self.attach:
            return (
                f"Return one patch for @{self.path} . The local editor validates and applies it. "
                "Keep valid inputs and unrelated code. Use the attached file directly. "
                "Output only the following lines (literal code, no fences or commentary):\n"
                f"{self.marker}\noriginal file in full\n=======\nupdated file in full\n{self.marker}"
            )
        return (
            guidance + f"Read {self.path} in full. For one edit return only this format, including both {self.marker} lines. "
            "Use literal code with exact indentation, no line numbers. The app applies the edit. "
            "For other work use normal tools.\n"
            f"{self.marker}\nunique original lines\n=======\nreplacement lines\n{self.marker}"
        )

    def parse(self, answer, root):
        prefix = self.marker + "\n"
        end = "\n" + self.marker
        answer = answer.rstrip()
        if not answer.startswith(prefix) or not answer.endswith(end):
            raise BridgeError(INCOMPLETE)
        blocks = answer[len(prefix):-len(end)].split("\n=======\n")
        if len(blocks) != 2 or any(not b.strip() or self.marker in b or "<<<<<<< SEARCH" in b
                                   or ">>>>>>> REPLACE" in b for b in blocks):
            raise BridgeError(INCOMPLETE)
        try:
            with allowed_path(root, self.path).open("rb") as source:
                raw = source.read(8193)
            if len(raw) > 8192 or digest(raw) != self.expected_sha256:
                raise BridgeError(INCOMPLETE)
            old, new = blocks
            if self.attach and self.echoes_source(answer):
                # The newline before the delimiter can also be the file terminator.
                old, new = old.removesuffix("\n"), new.removesuffix("\n")
            text = raw.decode()
            if old == new or text.count(old) != 1 or "\r" in new or len(new.encode()) > 32_768:
                raise BridgeError(INCOMPLETE)
            left, _, right = text.partition(old)
            if (left and not left.endswith("\n")) or (right and not right.startswith("\n")):
                raise BridgeError(INCOMPLETE)
            body = left + new + right
            ast.parse(body)
            return body
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise BridgeError(INCOMPLETE) from exc

    def resembles_patch(self, answer):
        return "<<<<<<< SEARCH" in answer or "\n=======\n" in answer or "[[file-" in answer

    def echoes_source(self, answer):
        if not self.attach:
            return False
        header, _, rest = answer.partition("\n")
        old, separator, _ = rest.partition("\n=======\n")
        return (header == self.marker and bool(separator)
                and digest((old.removesuffix("\n") + "\n").encode()) == self.expected_sha256)


def source_for_edit(root, request, access, snapshot):
    """Only consider explicitly requested changes to one tracked, small local source file."""
    # Consumption limits on an iterator are separate from restrictions on reading source.
    # Match only the exact object of the verb. File, attachment and privacy restrictions
    # anywhere else in the original request still veto automatic attachment.
    permissions = request
    if re.search(r"\b(?:iterables?|iterators?|generators?)\b", request, re.I):
        permissions = re.sub(
            r"\b(?:never|do not|don't) read (?:the |an? )?(?:next|extra|another) (?:element|item|entry|value)"
            r"(?=\s+(?:after|once|when|if|beyond)\b|[.,;]|$)", "", request, flags=re.I)
    if not (access.get("mode") == "read-write" and access.get("authorization_id")
            and re.match(r"^(?:請)?(?:幫我)?(?:實作|完成|修改|修正|修好|更新|修復|(?:please )?(?:implement|fix|edit|update)\b)", request, re.I)
            and not re.search(r"別讀|不(?:要|可|能|允許|准)?讀|不.{0,3}讀取(?:檔|原始)|不.{0,3}傳|不可外流|限本機|不.{0,4}(?:上傳|分享|附加|外送|提供|外洩)|本機限定|機密|敏感|隱私|不可外傳|"
                              r"\b(?:private|secret|sensitive|confidential|local[- ]only|(?:not|never|no|don.t) (?:read|upload|send|share|attach|include|transmit))\b", permissions, re.I)
            and not re.search(r"[/\\?？]|不要改|別改|不改|禁止|討論|先別|先不|計畫|規劃|\b(?:plan|discuss|instead)\b", request, re.I)):
        return None
    # Additional paths can only be in the delegated verification instructions.
    edit_request = re.split(r"驗收由|測試由|由主機|由外部|由我|tests? run externally", request, maxsplit=1, flags=re.I)[0]
    names = named_paths(edit_request)
    if (len(names) != 1 or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,90}\.py", names[0])
            or not re.search(r"(?<![\w.-])" + re.escape(names[0]) + r"(?=\.(?:\s|$)|(?![\w.-]))", request)):
        return None
    path = names[0]
    before = snapshot.get(path)
    if not isinstance(before, str):
        return None
    try:
        if any((root / name).exists() for name in ("AGENTS.md", "CLAUDE.md", ".claude")):
            return None
        with allowed_path(root, path).open("rb") as source:
            raw = source.read(8193)
        if len(raw) > 8192 or b"\r" in raw or digest(raw) != before:
            return None
        source = raw.decode()
        if credential_findings(source) or redact(source) != source or re.search(
                r"(?:^|_)(?:secrets?|tokens?|auth|credentials?|passwords?|settings|config)(?:_|\.)", path, re.I):
            return None
        if not source.strip() or len(source.splitlines()) > 1000 or max(map(len, source.splitlines())) > 1500:
            return None
        ast.parse(source)
    except (BridgeError, OSError, ValueError, SyntaxError, RecursionError):
        return None
    return path, before, raw


def candidate(root, request, turn_id, access, snapshot):
    if not (re.search(r"不(?:需要|用)自行跑測試|不必跑測試|不用自己測試|\b(?:do not run tests|tests? run externally)\b", request, re.I)
            and re.search(r"只改|只修改|僅改|僅修改|(?:change|edit|modify) only\b|only (?:change|edit|modify)\b", request, re.I)):
        return None
    source = source_for_edit(root, request, access, snapshot)
    if not source:
        return None
    path, before, raw = source
    return FilePatch(path, "[[file-" + turn_id[-10:] + "]]", access["authorization_id"], before,
                     len(raw) <= 512 and raw.endswith(b"\n") and not raw.endswith(b"\n\n"))


class ReadEvidence:
    """Match a full native Read request to its successful result. No shell or prior writes."""
    def __init__(self, root, path):
        self.target = Path(root) / path
        self.pending = set()
        self.read = False
        self.unsafe = False
        self.read_attempted = False
        self.edit_id = None
        self.edited = False
        self.root = root

    def confirms_applied(self, delivery, answer):
        """A successful native write may be followed by a receipt. Never apply it again."""
        if not self.edited or self.unsafe or answer.count(delivery.marker) != 2:
            return False
        _, block, _ = answer.split(delivery.marker)
        if not delivery.echoes_source(delivery.marker + block):
            return False
        _, split, replacement = block.partition("\n=======\n")
        if not split or "\n=======\n" in replacement or not replacement.endswith("\n"):
            return False
        expected = (replacement.rstrip("\n") + "\n").encode()
        if not replacement.strip() or digest(expected) == delivery.expected_sha256:
            return False
        try:
            with allowed_path(self.root, delivery.path).open("rb") as f:
                return f.read(len(expected) + 1) == expected
        except (BridgeError, OSError):
            return False

    def observe(self, event):
        msg = event.get("message")
        blocks = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(blocks, list):
            return
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if event.get("type") == "assistant" and block.get("type") == "tool_use":
                tool = block.get("name")
                args, key = block.get("input"), block.get("id")
                path = args.get("file_path") if isinstance(args, dict) else None
                matches = isinstance(key, str) and isinstance(path, str) and self.target.parent / path == self.target
                if tool == "Read":
                    self.read_attempted = True
                    if matches and set(args) == {"file_path"}:
                        self.pending.add(key)
                elif tool in ("Write", "Edit") and matches and not self.edit_id:
                    self.edit_id = key
                elif tool not in ("Grep", "Glob"):
                    self.unsafe = True
            if (self.edit_id and event.get("type") == "user" and block.get("type") == "tool_result"
                    and block.get("tool_use_id") == self.edit_id and not block.get("is_error")):
                self.edited = True
            if (event.get("type") == "user" and block.get("type") == "tool_result"
                    and isinstance(block.get("tool_use_id"), str) and block.get("tool_use_id") in self.pending and block.get("content") and not block.get("is_error")):
                self.read = True

"""One-turn handoff for an explicitly named, new text file. No model-selected destination."""
import ast
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..infra.errors import BridgeError
from .delivery_runtime import named_paths
from .table_export import TableExport, delimited, export_spec, unique_fields
from .workspace import allowed_path

INCOMPLETE = "The new file was incomplete. Ask the AI to create it again."
CONFLICT = "Could not save the new file. Check write access and whether the file already exists."


def _invalid_number(_):
    raise BridgeError(INCOMPLETE)


@dataclass(frozen=True)
class NewDocument:
    path: str
    marker: str
    grant: str
    export: TableExport | None = None

    def instruction(self):
        if self.export:
            return self.export.instruction(self.marker)
        table = self.path.endswith((".csv", ".tsv"))
        query = (" For a query over a given schema, return the query only, no setup DDL or demo data. "
                 "Distinguish row selection from final output order." if self.path.endswith(".sql") else "")
        payload = ("a JSON array of equal-length string arrays. One quoted field stays ONE cell even with commas. "
                   "Match values to headers. Preserve identifiers as data, not spreadsheet coordinates. "
                   "We encode delimiters"
                   if table else f"the exact raw file content, then {self.marker} on its own line")
        return (
            f"\nFor this request only, if {self.path} is the sole deliverable and needs no tools, "
            f"return ONLY {self.marker} on its own line, then {payload}. "
            "The app saves this new file. No fences, route tag or commentary in this case. "
            "Otherwise use normal tools and reply normally. Never skip requested checks." + query
        )

    def parse(self, answer, root=None):
        head, sep, rest = answer.partition("\n")
        body, end, tail = rest.rpartition("\n")
        # A complete JSON table already contains an unambiguous end delimiter.
        if not end or tail.strip() != self.marker:
            if not self.export and not self.path.endswith((".csv", ".tsv")):
                raise BridgeError(INCOMPLETE)
            body = rest
        if (head.strip() != self.marker or not sep or not body.strip()
                or self.marker in body or body.lstrip().startswith("```")):
            raise BridgeError(INCOMPLETE)
        try:
            if len(body.encode()) > 200_000:
                raise BridgeError(INCOMPLETE)
            if self.export:
                spec = json.loads(body, object_pairs_hook=unique_fields, parse_constant=_invalid_number)
                return self.export.render(root, self.path, spec)
            if self.path.endswith((".csv", ".tsv")):
                rows = json.loads(body)
                if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
                        or any(not isinstance(row, list) or len(row) != len(rows[0])
                               or not all(isinstance(v, str) for v in row) for row in rows)):
                    raise BridgeError(INCOMPLETE)
                return delimited(self.path, rows)
            if self.path.endswith(".json"):
                json.loads(body, object_pairs_hook=unique_fields, parse_constant=_invalid_number)
            if self.path.endswith(".py"):
                ast.parse(body)
        except (ValueError, SyntaxError, RecursionError, csv.Error) as exc:
            raise BridgeError(INCOMPLETE) from exc
        return body + "\n"


def candidate(root, request, turn_id, access, snapshot=None):
    # No inference from an assistant's response, history, attachment, or tool output.
    names = named_paths(request)
    conversion = len(names) == 2 and re.match(
        r"^(?:請|请)?(?:把|將|将|(?:please )?(?:convert|transform) +) *" + re.escape(names[0])
        + r" *(?:轉成|轉換成|转换成|to |into )", request, re.I)
    if not conversion and not re.match(r"^(?:請|请)?(?:幫我|帮我)?(?:新增|建立|撰寫|寫一[份支個]|產生|创建|新建|生成|"
                    r"(?:please )?(?:create|write|generate)\b)", request, re.I):
        return None
    restrictions = re.sub(r"無 *BOM|不可含", "", request, flags=re.I) if conversion else request
    if conversion:
        # The export path is read-only on the source. Only absorb a complete
        # source-preservation clause. Never remove a veto about the destination.
        restrictions = re.sub(
            r"(?:^|(?<=[.。，、；,;!！\n]))\s*"
            r"(?:(?:原始?|來源|輸入)(?:檔案?|文件|資料)\s*(?:不得|不可|不能|不要|禁止|不准)\s*(?:改動|變更|修改|更動|覆寫|覆蓋|刪除)"
            r"|(?:do not|never) (?:edit|modify|overwrite|delete) (?:the )?(?:source|original|input)(?: file)?)"
            r"\s*(?=[。，、；,;!！.\n]|$)", " ", restrictions, flags=re.I)
    elif names and names[0].lower().endswith(".sql"):
        # A row-count exclusion in a query describes the result, not an
        # instruction to skip writing the query. Leave every file verb intact.
        restrictions = re.sub(
            r"(?<![a-z0-9_])(?:null|空值|空白值|缺失值|重複值|重複資料|重複紀錄)\s*"
            r"不(?:得|能|可)\s*(?=計入|算入|算作|算成|算(?!法)|納入|列入|統計|加總|累計)",
            " ", restrictions, flags=re.I)
    # Data invariants don't withdraw a request to create the file. Keep the prompt intact,
    # including every negation about file operations, tests and tools.
    if not conversion and names and names[0].lower().endswith((".py", ".sql")):
        restrictions = re.sub(
            r"不(?:能|可以?|得)\s*(?:為|是|等於)\s*(?:空值?|負數|布林值?|(?:NULL|None|bool|true|false|0)\b)"
            r"|不(?:能|可以?|得)\s*(?:大於|小於|超過|低於|高於|多於|少於)"
            r"|不(?:能|可以?|得)\s*重複(?:計算|計入|扣|加總|計數|統計|累計|列出)"
            r"|\b(?:is|are|must be|must|should)\s+not\s+(?:be\s+)?(?:null|empty|negative|zero|bool|boolean)\b"
            r"|\b(?:do not|must not|never)\s+(?:double[- ]count|count twice)\b",
            " ", restrictions, flags=re.I | re.ASCII)
    if re.search(r"[?？/\\]|別寫|(?:禁止|不得)\s*(?:寫|建立|新增|存檔|生成|修改|產生|刪除|讀|存取(?!\s*(?:網路|網際網路|外網))|覆寫|覆蓋)|不[要能可必用准]|勿|先不|先別|暫時|討論|規劃|如何|是否|測試|驗證|執行|讀取|指定格式|"
                 r"\b(?:bom|crlf|lf|no|not|never|test|tests|verify|read|run|plan|explain|instead|without writing)\b", restrictions, re.I):
        return None
    if not conversion and len(names) != 1:
        return None
    for name in names:
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,90}\.(?:py|sql|json|csv|tsv)", name):
            return None
        if not re.search(r"(?<![\w.-])" + re.escape(name) + r"(?=\.(?:\s|$)|(?![\w.-]))", request):
            return None
    if conversion and not all(name.endswith((".csv", ".tsv", ".json")) for name in names):
        return None
    if access.get("mode") != "read-write" or not access.get("authorization_id"):
        return None
    try:
        target = allowed_path(Path(root), names[-1])
        if target.exists() or any((Path(root) / name).exists() for name in ("CLAUDE.md", "AGENTS.md", ".claude")):
            return None
    except (BridgeError, OSError):
        return None
    export = None
    if conversion:
        export = export_spec(Path(root), request.replace(names[-1], ""), names[0], (snapshot or {}).get(names[0]))
        if export is None:
            return None
    return NewDocument(names[-1], "[[file-" + turn_id[-10:] + "]]", access["authorization_id"], export)


def save(hub, turn, document, answer):
    reason = INCOMPLETE
    if getattr(document, "expected_sha256", None):
        reason = "The edit no longer matches the file. Ask the AI to read the latest version and try again."
    elif document.export:
        reason = "The source or selected columns could not be verified. Check the column names and try again."
    if hub._chat_cancelled(turn["id"]):
        return "STOPPED", None, ""
    try:
        root = Path(hub.project(turn["project_id"])["root"])
        body = document.parse(answer, root)
        if hub._chat_cancelled(turn["id"]):
            return "STOPPED", None, ""
    except (ValueError, BridgeError, OSError):
        return "FAILED", reason, ""
    try:
        turn["chat_edit"] = hub.write_authorized_project_file(
            turn["project_id"], document.path, body, expected_sha256=getattr(document, "expected_sha256", None),
            fresh=True, chat_grant=document.grant)
    except (OSError, BridgeError):
        return "FAILED", CONFLICT, ""
    return "DONE", None, document.path

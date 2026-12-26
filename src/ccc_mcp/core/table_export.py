"""Data-only projection of small flat tables. Paths and available fields come from the user."""
import csv
import io
import json
import re
from dataclasses import dataclass

from ..infra.errors import BridgeError
from ..infra.security import digest
from .workspace import allowed_path

_LIMIT = 200_000


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


def _rows(data, suffix):
    text = data.decode("utf-8-sig")
    if suffix == ".json":
        rows = json.loads(text, object_pairs_hook=unique_fields)
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise ValueError
        keys = list(rows[0])
        if any(not isinstance(r, dict) or r.keys() != rows[0].keys() for r in rows):
            raise ValueError
        return keys, rows
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="," if suffix == ".csv" else "\t", strict=True)
    keys = next(reader, [])
    if not all(keys) or len(set(keys)) != len(keys):
        raise ValueError
    return keys, [dict(zip(keys, row, strict=True)) for row in reader]


def delimited(path, rows):
    stream = io.StringIO(newline="")
    csv.writer(stream, delimiter="," if path.endswith(".csv") else "\t").writerows(rows)
    return stream.getvalue()


@dataclass(frozen=True)
class TableExport:
    source: str
    sha: str
    fields: tuple
    operations: frozenset

    def instruction(self, marker):
        steps = {
            "last": "last = field name to keep the last row per key",
            "sum": "sum = signed integer field to total by the other fields",
            "order": "order = array of ascending text sort fields",
            "dict": "dict = true for a two-field JSON key-value map",
        }
        keys = ["fields = array of column names in output order"]
        keys.extend(hint for name, hint in steps.items() if name in self.operations)
        return (
            f"Translate the user's export request to a data mapping. Source columns verified: {','.join(self.fields)}. "
            "The app checks the input, quotes cells (including tabs and newlines), and writes UTF-8 without BOM. "
            f"Output only {marker} on line 1 and one JSON object on line 2 with exactly these keys: "
            + "; ".join(keys) + ". No tools for this mapping. If insufficient, use normal tools instead and omit the mapping."
        )

    def read(self, root):
        path = allowed_path(root, self.source)
        if not path.is_file() or path.stat().st_size > _LIMIT:
            raise ValueError
        with path.open("rb") as f:
            raw = f.read(_LIMIT + 1)
        if digest(raw) != self.sha or len(raw) > _LIMIT:
            raise ValueError
        return _rows(raw, path.suffix)

    def render(self, root, destination, spec):
        if not isinstance(spec, dict) or set(spec) != {"fields", *self.operations}:
            raise ValueError
        fields = spec["fields"]
        if not isinstance(fields, list) or len(fields) != len(self.fields) or any(k not in fields for k in self.fields):
            raise ValueError
        _, records = self.read(root)
        rows = [{k: r[k] for k in fields} for r in records]
        if "last" in spec:
            key = spec["last"]
            if key not in fields or any(not isinstance(r[key], str) for r in rows):
                raise ValueError
            rows = list({r[key]: r for r in rows}.values())
        if "sum" in spec:
            key = spec["sum"]
            if key not in fields:
                raise ValueError
            groups = {}
            for r in rows:
                if not re.fullmatch(r"[+-]?[0-9]+", str(r[key])):
                    raise ValueError
                group = tuple(r[k] for k in fields if k != key)
                if not all(isinstance(v, str) for v in group):
                    raise ValueError
                total = groups.setdefault(group, {**r, key: 0})
                total[key] += int(r[key])
            rows = list(groups.values())
        if "order" in spec:
            order = spec["order"]
            if (not isinstance(order, list) or not order or any(k not in fields for k in order)
                    or any(not isinstance(r[k], str) for r in rows for k in order)):
                raise ValueError
            rows.sort(key=lambda r: tuple(r[k] for k in order))
        if "dict" in spec:
            if spec["dict"] is not True or len(fields) != 2 or not destination.endswith(".json"):
                raise ValueError
            a, b = fields
            if any(not isinstance(r[a], str) for r in rows):
                raise ValueError
            result = {r[a]: r[b] for r in rows}
            if len(result) != len(rows):
                raise ValueError
        else:
            result = rows
        if destination.endswith(".json"):
            return json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        return delimited(destination, [fields, *(list(row.values()) for row in rows)])


def export_spec(root, request, source, sha):
    """Only allow columns already named by the person, never send source rows to the model."""
    if not sha or re.search(r"降冪|倒序|由大|過濾|篩選|排除|改名|條件|空白|補值|忽略|捨入|小數|日期|格式化|"
                             r"\b(?:desc\w*|filter|rename|skip|missing|format|date|round|exclude)\b", request, re.I):
        return None
    try:
        keys, rows = TableExport(source, sha, (), frozenset()).read(root)
    except (OSError, BridgeError, ValueError, RecursionError, csv.Error):
        return None
    if not rows or not keys or len(keys) > 64 or len(rows) > 5000:
        return None
    words = set(re.findall(r"[a-zA-Z_][a-zA-Z_0-9]*", request.replace(source, "")))
    fields = tuple(k for k in keys if k in words and len(k) <= 64)
    if not fields or any(type(r[k]) not in (str, int) for r in rows for k in fields):
        return None
    # Never mistake a named exclusion for a request to publish the field.
    if any(name in fields for clause in re.findall(r"(?:不可含|不含|移除|刪除|omit|except|without)[^。；\n]*", request, re.I)
           for name in re.findall(r"[a-zA-Z_][a-zA-Z_0-9]*", clause)):
        return None
    if len(fields) != len(keys) and not re.search(r"只有|只取|只列|只保留|\bonly\b", request, re.I):
        return None
    rules = {"sum": r"合計|總和|總數|加總|\bsum\b",
             "last": r"最後一筆|最後一列|\bkeep (?:the )?last\b",
             "order": r"排序|升冪|小到大|\b(?:sort|ascending)\b",
             "dict": r"為鍵|字典|鍵值對|\b(?:dictionary|key-value)\b"}
    ops = frozenset(k for k, pattern in rules.items() if re.search(pattern, request, re.I))
    if {"sum", "last"} <= ops:
        return None
    return TableExport(source, sha, fields, ops)

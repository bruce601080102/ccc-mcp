"""Select only from locally advertised runtimes. No model calls during planning or display."""
import json
import re
import tempfile
import time
from collections import defaultdict

import portalocker

from ..adapters import model_catalog
from ..adapters.agents import create_adapter
from ..infra.errors import BridgeError
from ..infra.telemetry import audit_scope, invocation_counts
from .configuration import EFFORTS
from .context import identifier


def history(bridge, project):
    """Compare the same role and risk. Charge unsuccessful launches to eventual successes."""
    rows = bridge.store.all("""
        SELECT e.agent,e.role,e.status,p.status AS phase_status,p.id AS run,
               (julianday(e.finished)-julianday(e.created))*86400 AS seconds,
               json_extract(e.result,'$.invocation') AS audit, f.risk
        FROM agent_executions e JOIN goal_phase_runs p
        ON e.project_id=p.project_id AND e.task_id=p.task_id
        JOIN (SELECT project_id,goal_id,version,phase_id,json_extract(content,'$.risk') AS risk
              FROM goal_plan_phases) f ON f.project_id=p.project_id AND f.goal_id=p.goal_id
              AND f.version=p.plan_version AND f.phase_id=p.phase_id
        WHERE e.project_id=? AND e.adapter='real' AND e.status IN ('SUCCEEDED','FAILED')
        AND p.status IN ('PASSED','EXHAUSTED') ORDER BY e.created DESC LIMIT 200""", (project,))
    stats = defaultdict(lambda: [0, 0, set(), 0])
    for row in rows:
        audit = json.loads(row["audit"] or "{}") or {}
        asked = audit.get("requested") or {}
        if not asked.get("model") or (not asked.get("effort") and row["agent"] != "gemini"):
            continue
        counts = invocation_counts(audit)
        key = (row["agent"], row["role"], row["risk"], asked["model"], asked.get("effort"))
        item = stats[key]
        # A launch without metering still affects reliability. Its cost is unknown, never free.
        if not counts or any(not c or c.get("incomplete") or c.get("estimated") for c in counts):
            item[0] = None
        elif item[0] is not None:
            item[0] += sum(c["total"] for c in counts)
        item[1] += max(1, len(counts))
        seconds = dict(row).get("seconds")
        if item[3] is not None:
            item[3] = item[3] + seconds if seconds and seconds > 0 else None
        if row["status"] == "SUCCEEDED" and row["phase_status"] == "PASSED":
            item[2].add(row["run"])
    return [dict(provider=p, role=r, risk=risk, model=m, effort=e, launches=n, passed=len(ok),
                 tokens=total // len(ok) if ok and total is not None else None,
                 seconds=round(duration / len(ok), 2) if duration and ok else None)
            for (p, r, risk, m, e), (total, n, ok, duration) in stats.items()]


def detect(bridge, project, refresh=False):
    catalog = model_catalog.provider_models(refresh=refresh)
    choices = {}
    for provider, found in catalog.items():
        if found["source"] != "cli" or provider not in ("claude", "codex", "gemini"):
            continue
        models = {m["id"]: sorted(set(m.get("efforts") or (found["efforts"] if provider == "claude" else [])) & EFFORTS[provider])
                  for m in found["models"] if not m.get("local") and m.get("advertised", True)
                  and re.fullmatch(r"[\w][\w.-]{0,159}", m["id"])}
        if not models:
            continue
        choices[provider] = {"models": models, "defaults": found.get("defaults") or {}}
    return {"choices": choices, "history": history(bridge, project)}


def pick(runtime, role, risk, profile):
    provider = runtime.get("provider")
    config = profile.get("choices", {}).get(provider, {})
    models = config.get("models", {})
    if not models or runtime.get("model") or runtime.get("effort"):
        return runtime, "configured"
    if config.get("defaults", {}).get("model") or config.get("defaults", {}).get("effort"):
        return runtime, "configured"
    level = risk
    if role in ("SEC", "AR", "SR"):
        level = "high"
    levels = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra", "ultracode"]
    samples = [item for item in profile.get("history", [])
               if item["provider"] == provider and item["role"] == role and item["risk"] == risk
               and ((provider == "gemini" and item["model"] in models)
                    or (item["effort"] in levels[levels.index(level):]
                        and item["effort"] in models.get(item["model"], [])))]
    # Only prefer measured results after three distinct accepted phases and >=80% success.
    good = [i for i in samples if i.get("tokens") is not None and i["passed"] >= 3 and i["passed"] * 5 >= i["launches"] * 4]
    if good and level != "high":
        # Quality first. Compare time and tokens only among equally reliable choices.
        best = max(i["passed"] / i["launches"] for i in samples if i["launches"])
        peers = [i for i in good if i["passed"] / i["launches"] == best]
        if peers:
            fastest = min(i.get("seconds") or 0 for i in peers)
            cheapest = max(1, min(i["tokens"] for i in peers))
            def cost(i):
                return i["tokens"] / cheapest + (i["seconds"] / fastest if fastest else 0)
            winner = min(peers, key=cost)
            return dict(runtime, model=winner["model"], effort=winner["effort"]), "history"
    avoid = {i["model"] for i in samples if i["launches"] >= 2 and i["passed"] * 5 < i["launches"] * 4}
    if provider == "gemini":
        # The CLI controls thinking. Prefer its router until there is accepted evidence.
        # For high-risk work, use the latest listed Pro, never promote a cheap model on cost alone.
        pro = [name for name in models if re.fullmatch(r"gemini-[0-9.]+-pro", name) and name not in avoid]
        selected = max(pro, key=lambda name: tuple(map(int, re.findall(r"\d+", name)))) if level == "high" and pro else "auto"
        if selected not in models or selected in avoid:
            return runtime, "configured"
        return dict(runtime, model=selected, effort=None), "catalog"
    names = [name for name in models if level in models[name] and name not in avoid]
    if provider == "claude":
        alias = {"low": "haiku", "medium": "sonnet", "high": "opus"}[level]
        model = alias if alias in names else "sonnet" if level == "low" and "sonnet" in names else None
    else:
        small = [name for name in names if re.search(r"\b(mini|nano)\b", name)]
        model = next(iter(small if level == "low" and small else [n for n in names if n not in small]), None)
    if not model:
        return runtime, "configured"
    return dict(runtime, model=model, effort=level), "catalog"


def probe(bridge, project, goal, provider):
    """One explicit, metered CLI request. Never execute generated code or send project data."""
    if provider not in ("codex", "claude", "gemini"):
        raise BridgeError("Choose Codex, Claude Code or Gemini CLI")
    with bridge.store.connect() as conn:
        row = bridge._goal(conn, project, goal)
    if row["cancelled"]:
        raise BridgeError("Goal not found")
    lock = bridge.home / "locks"
    lock.mkdir(exist_ok=True)
    try:
        with portalocker.Lock(lock / f"probe-{identifier(project)}.lock", timeout=0):
            # The sample uses a private directory and never edits project memory.
            # Serialize samples with each other, independently of project work.
            bridge.check_token_limit(project, goal)
            profile = detect(bridge, project)
            settings, _ = pick(dict(provider=provider, model=None, effort=None, quota_fallback=None),
                               "RD", "low", profile)
            if not profile["choices"].get(provider, {}).get("models"):
                raise BridgeError("No verified model catalog is available.")
            package = dict(project_id="probe", task_id="PROBE", role="SA", report_schema="translation_note",
                           read_only=True, target_agent=provider, agent_settings=settings, workspace_mode="project",
                           language="en", context_version=1, content={"texts": ["sum(range(7))", "'ab' * 3"]})
            audit = {"provider": provider, "requested": settings}
            start = time.monotonic()
            ok = False
            try:
                with tempfile.TemporaryDirectory(prefix="ccc-probe-") as folder, audit_scope(
                    audit, retry_check=bridge.retry_check(project, goal)
                ):
                    result = create_adapter(provider, bridge.home).run(
                        package, "Predict each Python expression without tools. Return only the two output "
                        "strings in texts, in order. No quotes around the string value.", folder, 45, lambda: False)
                    ok = result.get("texts") == ["21", "ababab"]
            finally:
                counts = invocation_counts(audit)
                detail = dict(counts=counts, cli_starts=audit.get("cli_starts", 0), passed=ok,
                              seconds=round(time.monotonic() - start, 1), model=settings["model"],
                              effort=settings["effort"])
                with bridge.store.transaction() as conn:
                    bridge._event(conn, project, goal, "probe_usage", provider, detail)
            return detail
    except portalocker.exceptions.LockException as exc:
        raise BridgeError("A model check is already running.") from exc

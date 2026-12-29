"""Read account entitlements separately from local model and chat usage."""
import asyncio
import math
import re
import tempfile
import time
from datetime import UTC, datetime

from . import vscode_copilot
from .agents.copilot import CopilotRuntime
from .runtime_profiles import Profiles


def _windows(snapshots):
    priority = ("premium_interactions", "chat", "completions")
    for key in dict.fromkeys((*priority, *snapshots)):
        item = snapshots.get(key)
        if not item or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", key):
            continue
        unlimited = item.is_unlimited_entitlement or item.entitlement_requests == -1
        left = item.remaining_percentage
        if not unlimited and not (math.isfinite(left) and 0 <= left <= 100):
            continue
        reset = None
        if item.reset_date:
            try:
                date = datetime.fromisoformat(item.reset_date)
                reset = int((date if date.tzinfo else date.replace(tzinfo=UTC)).timestamp())
            except (ValueError, OverflowError, OSError):
                pass
        yield dict(kind=key, unlimited=unlimited, used_percent=None if unlimited else 100 - left,
                   used=item.used_requests, total=item.entitlement_requests, resets_at=reset)


async def _read(home):
    runtime = await asyncio.to_thread(CopilotRuntime, home, "github-account")
    with tempfile.TemporaryDirectory() as folder:
        client = await asyncio.to_thread(runtime.client, folder, folder, download=False)
        try:
            from copilot.generated.rpc import AccountGetQuotaRequest

            await runtime.start_client(client)
            request = AccountGetQuotaRequest(git_hub_token=runtime.secret or None)
            result = await client.rpc.account.get_quota(request, timeout=8)
            return list(_windows(result.quota_snapshots))
        finally:
            await client.force_stop()


class CopilotPlan:
    """One lookup per console, shared by all tabs. Never launch Copilot for a local-only user."""
    def __init__(self, home):
        self.profiles = Profiles(home)
        self.lock = asyncio.Lock()
        self.cached = self.owner = None
        self.until = 0

    def _account(self):
        if not self.profiles.path.exists():
            return None
        with self.profiles.db() as db:
            prefs = dict(db.execute("SELECT k,v FROM prefs"))
        if prefs.get("account"):
            return prefs["account"], prefs.get("account_auth"), prefs.get("default_network"), prefs.get("runtime")

    async def refresh(self):
        direct, editor = await asyncio.gather(self._direct(), vscode_copilot.quota())
        return {**direct, "editor": editor} if editor else direct

    async def _direct(self):
        async with self.lock:
            try:
                owner = await asyncio.to_thread(self._account)
                if not owner:
                    self.owner = self.cached = None
                    return {"status": "signed_out"}
                if self.owner == owner and time.monotonic() < self.until:
                    return self.cached
                self.owner = owner
                self.cached = {"status": "unavailable"}
                self.until = time.monotonic() + 60
                async with asyncio.timeout(15):
                    rows = await _read(self.profiles.home)
                if owner != await asyncio.to_thread(self._account):
                    self.until = 0
                    return {"status": "unavailable"}
                if rows:
                    now = time.time()
                    ttl = min([300] + [max(10, r["resets_at"] - now) for r in rows if (r["resets_at"] or 0) > now])
                    self.until = time.monotonic() + ttl
                    self.cached = dict(status="ready", windows=rows, captured_at=int(now))
                return self.cached
            except Exception:
                return {"status": "unavailable"}

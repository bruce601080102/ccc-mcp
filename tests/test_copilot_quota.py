import asyncio
import sys
from types import SimpleNamespace as NS

from starlette.testclient import TestClient

from ccc_mcp.adapters import copilot_quota
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.interfaces.web import create_app


def test_copilot_quota_requires_console_login_and_uses_no_model(tmp_path, monkeypatch):
    app = create_app(tmp_path, token="t")
    profiles = Profiles(tmp_path)
    calls = []

    class Client:
        async def start(self):
            calls.append("start")

        async def get_auth_status(self):
            return NS(isAuthenticated=True, login="demo")

        async def force_stop(self):
            calls.append("stop")

        async def get_quota(self, request, timeout):
            assert request.git_hub_token is None
            calls.append("query")
            premium = NS(entitlement_requests=300, remaining_percentage=76.0, used_requests=72,
                         is_unlimited_entitlement=False, reset_date="2035-01-01T00:00:00Z")
            chat = NS(entitlement_requests=-1, remaining_percentage=0, used_requests=12,
                      is_unlimited_entitlement=True, reset_date=None)
            return NS(quota_snapshots={"chat": chat, "premium_interactions": premium})

    def client(self, root, folder, download):
        assert not download
        obj = Client()
        obj.rpc = NS(account=obj)
        return obj

    monkeypatch.setitem(sys.modules, "copilot.generated.rpc", NS(AccountGetQuotaRequest=NS))
    monkeypatch.setattr(copilot_quota.CopilotRuntime, "client", client)
    url = "/api/copilot-quota"
    with TestClient(app) as browser:
        assert browser.get(url).status_code == 401
        browser.headers["X-CCC-UI-Token"] = "t"
        assert browser.get(url).json() == {"status": "signed_out"}
        assert not calls
        with profiles.db() as db:
            db.executemany("INSERT INTO prefs VALUES(?,?)", [("account", "demo"), ("account_auth", "copilot")])
        result = browser.get(url).json()
        assert "demo" not in str(result)
        premium, chat = result["windows"]
        assert premium["used_percent"] == 24 and premium["resets_at"] == 2051222400
        assert chat["unlimited"] and chat["used_percent"] is None
        assert browser.get(url).json() == result
        assert calls == ["start", "query", "stop"]
        with profiles.db() as db:
            db.execute("UPDATE prefs SET v='another' WHERE k='account'")
        assert browser.get(url).json() == {"status": "unavailable"}
        assert calls[-2:] == ["start", "stop"]
        with profiles.db() as db:
            db.execute("DELETE FROM prefs WHERE k='account'")
        assert browser.get(url).json() == {"status": "signed_out"}


async def test_copilot_quota_offline_tabs_share_one_failure(tmp_path, monkeypatch):
    plan = copilot_quota.CopilotPlan(tmp_path)
    with plan.profiles.db() as db:
        db.execute("INSERT INTO prefs VALUES('account','demo')")
    calls = []

    async def offline(home):
        calls.append(home)
        await asyncio.sleep(0)
        raise OSError("private proxy error")

    monkeypatch.setattr(copilot_quota, "_read", offline)
    results = await asyncio.gather(plan.refresh(), plan.refresh())
    assert results == [{"status": "unavailable"}] * 2
    assert len(calls) == 1

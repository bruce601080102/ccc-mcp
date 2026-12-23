"""GitHub device sign-in using the SDK's own application and protected credential store."""
import asyncio
import tempfile
import uuid

from ..adapters.agents.copilot import sdk_client
from ..infra.errors import BridgeError

_pending = {}
_EXPIRED = "Authorization expired. Sign in again."
_FAILED = "GitHub sign-in failed. Check your network and the Copilot installation."
_INCOMPATIBLE = "Copilot cannot start on this system. Update the OS or select a compatible Copilot runtime."


async def _deny(*args):
    from copilot.generated.rpc import PermissionDecisionReject
    return PermissionDecisionReject()


async def _authorize(profiles, env, code):
    """One SDK advance handles the entire wait. Browser polls never start another flow."""
    try:
        prefs = profiles.state()["prefs"]
        with tempfile.TemporaryDirectory() as folder:
            client = await asyncio.to_thread(sdk_client, profiles, prefs, env, folder, folder, account=True)
            try:
                from copilot.generated.rpc import (
                    AuthLoginAdvanceRequest,
                    AuthLoginBeginRequest,
                    AuthLoginCancelRequest,
                    AuthLoginMethod,
                    LoginProviderKind,
                )

                async with asyncio.timeout(35):
                    await client.start()
                    session = await client.create_session(
                        working_directory=folder, available_tools=[], enable_config_discovery=False,
                        enable_session_store=False, enable_skills=False, skip_custom_instructions=True,
                        on_permission_request=_deny)
                    login = session.rpc.accounts.login
                    first = await login.begin(AuthLoginBeginRequest(
                        LoginProviderKind.GITHUB_DOT_COM, method=AuthLoginMethod.DEVICE_CODE))
                step = first.step
                if (step.kind.value != "device-code" or not step.user_code
                        or step.verification_uri != "https://github.com/login/device"):
                    raise BridgeError(_FAILED)
                code.set_result(step.user_code)
                timeout = min(900, step.expires_in or 900)
                try:
                    answer = await asyncio.wait_for(
                        login.advance(AuthLoginAdvanceRequest(first.flow_id), timeout=timeout), timeout)
                except (TimeoutError, asyncio.CancelledError):
                    await login.cancel(AuthLoginCancelRequest(first.flow_id), timeout=3)
                    raise
                result = answer.result
                if result and result.status.value == "needs-plaintext-consent":
                    raise BridgeError("Unlock the system credential store and sign in again. Plaintext storage is disabled.")
                if not result or result.status.value != "completed" or not result.login:
                    raise BridgeError(_FAILED)
                account = result.login
            finally:
                await client.force_stop()
        with profiles.db() as db:
            db.executemany("INSERT OR REPLACE INTO prefs VALUES(?,?)", [
                ("account", account), ("account_auth", "copilot")])
        return {"account": account}
    except BridgeError as exc:
        return {"error": str(exc)}
    except TimeoutError:
        return {"error": _EXPIRED if code.done() else _FAILED}
    except Exception as exc:
        return {"error": _INCOMPATIBLE if "dlopen" in str(exc).lower() else _FAILED}


def cancel(service):
    old = _pending.pop(service, None)
    if old:
        old[1].cancel()


def poll(service, key):
    current = _pending.get(service)
    if not current or current[0] != key:
        raise BridgeError(_EXPIRED)
    task = current[1]
    if not task.done():
        return {"interval": 2}
    _pending.pop(service)
    result = task.result()
    if result.get("error"):
        raise BridgeError(result["error"])
    return result


async def begin(profiles, env):
    loop = asyncio.get_running_loop()
    code = loop.create_future()
    service = profiles.service
    key = "sdk-" + uuid.uuid4().hex
    task = loop.create_task(_authorize(profiles, env, code))
    current = _pending[service] = (key, task)

    def release_waiter(_):
        # A second browser can cancel before the coroutine even starts.
        if not code.done():
            code.set_result(None)

    task.add_done_callback(release_waiter)

    def expire():
        if _pending.get(service) is current:
            cancel(service)

    loop.call_later(1200, expire)
    value = await code
    if _pending.get(service) is not current:
        raise BridgeError(_EXPIRED)
    if not value:
        return poll(service, key)
    return {"key": key, "code": value, "interval": 2}


async def logout(profiles, env, prefs):
    with tempfile.TemporaryDirectory() as folder:
        client = await asyncio.to_thread(sdk_client, profiles, prefs, env, folder, folder, account=True)
        try:
            from copilot.generated.rpc import AccountLogoutRequest, UserAuthInfo

            async with asyncio.timeout(20):
                await client.start()
                status = await client.get_auth_status()
                if status.isAuthenticated and status.login == prefs.get("account"):
                    info = UserAuthInfo(status.host or "https://github.com", status.login)
                    await client.rpc.account.logout(AccountLogoutRequest(auth_info=info))
        finally:
            await client.force_stop()

"""Import a VS Code model group or network settings without executing editor configuration."""
import json
import re
import uuid

from ..infra.errors import BridgeError

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*.*?\*/|\u00a0', re.S)
_COMMA = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])')
_FIELDS = {"id", "name", "url", "apiType", "requestHeaders", "contextWindow", "maxInputTokens",
           "maxOutputTokens", "supportsReasoningEffort", "reasoningEffortFormat", "apiKey"}
_NETWORK = {"http.proxy", "http.proxySupport", "http.noProxy", "http.useLocalProxyConfiguration"}


def jsonc(text):
    if not isinstance(text, str) or len(text) > 1_000_000:
        raise ValueError
    # Pasting a fragment from a rich-text editor may add non-breaking indentation
    # and escape a leading wildcard. Keep ordinary string contents intact.
    text = _TOKEN.sub(lambda m: m[0].replace('"\\*', '"*', 1) if m[0].startswith('"\\*') else
                      m[0] if m[0].startswith('"') else " ", text.lstrip("\ufeff"))
    text = _COMMA.sub(lambda m: "" if m[0] == "," else m[0], text)
    if text.lstrip().startswith('"'):
        text = "{" + text.rstrip().removesuffix(",") + "}"
    return json.loads(text)


def address(url):
    value = url.strip()
    link = re.fullmatch(r"\[(https?://[^\]]+)\]\([^)]+\)", value)
    return link[1] if link else value


def parse_models(source, skipped):
    if isinstance(source, dict) and "vendor" not in source:
        return
    groups = source if isinstance(source, list) else [source]
    for group in groups:
        if group.get("vendor") != "customendpoint":
            if "vendor" in group:
                skipped.add("vendor")
            continue
        settings = group.get("settings", {})
        for item in group["models"]:
            if item.get("apiType", "chat-completions") != "chat-completions":
                raise BridgeError("Only chat-completions endpoints can be imported")
            skipped.update(set(item) - _FIELDS)
            if item.get("reasoningEffortFormat", "chat-completions") != "chat-completions":
                raise BridgeError("Only chat-completions endpoints can be imported")
            key = item["id"]
            effort = settings.get(key, {}).get("reasoningEffort", "")
            levels = item.get("supportsReasoningEffort", [effort] if effort else [])
            secret = item.get("apiKey", group.get("apiKey", ""))
            if not isinstance(secret, str) or secret.startswith(("\x24{", "\x24(")):
                raise BridgeError("Enter a literal key or omit it and add it later")
            url = address(item["url"]).rstrip("/").removesuffix("/chat/completions")
            yield dict(name=item.get("name") or key, model=key, provider="compatible", url=url,
                       auth="api_key" if secret else "none", efforts=levels, effort=effort,
                       context=item.get("contextWindow", 0), max_input=item.get("maxInputTokens", 0),
                       output=item.get("maxOutputTokens", 0)), secret, item.get("requestHeaders")


def import_settings(store, text, settings="", network="", default_network=False):
    skipped = set()
    created = []
    try:
        source = jsonc(text) if text.strip() else {}
        config = source if isinstance(source, dict) and "vendor" not in source else {}
        if settings.strip():
            config = {**config, **jsonc(settings)}
        groups = config.get("github.copilot.chat.customOAIModels", source)
        models = list(parse_models(groups, skipped))
        if len(models) > 64:
            raise ValueError
        skipped.update(k for k in config if k.startswith(("http.", "chat.", "github.copilot."))
                       and k not in _NETWORK and k != "github.copilot.chat.customOAIModels")
        net = None
        if _NETWORK.intersection(config):
            proxy = address(config.get("http.proxy", ""))
            bypass = config.get("http.noProxy", [])
            if not isinstance(bypass, list):
                raise ValueError
            mode = "proxy" if proxy else "system"
            if config.get("http.proxySupport") == "off" or (
                    not proxy and config.get("http.useLocalProxyConfiguration") is False):
                mode = "direct"
            net = dict(name="VS Code", mode=mode, proxy=proxy, bypass=",".join(bypass))
            if config.get("http.proxySupport", "override") not in ("override", "off"):
                skipped.add("http.proxySupport")
        if not net and not models:
            raise BridgeError("No supported model or network settings found")
        with store.db() as db:
            def add(kind, data, secret=None, headers=None):
                key = uuid.uuid4().hex
                created.append((key, bool(secret), bool(headers)))
                return store.save(kind, "", data, secret, headers=headers, transaction=db, new_id=key)

            if net:
                network = add("network", net)
                if default_network is True:
                    db.execute("INSERT OR REPLACE INTO prefs VALUES('default_network',?)", (network,))
            for data, secret, headers in models:
                add("model", dict(data, network=network), secret, headers)
        return {"models": len(models), "network": bool(net), "skipped": sorted(skipped)}
    except Exception as exc:
        for key, secret, headers in created:
            for suffix, needed in (("", secret), (":headers", headers)):
                if needed:
                    try:
                        store.secret(key + suffix, "")
                    except BridgeError:
                        pass
        if isinstance(exc, BridgeError):
            raise
        raise BridgeError("Check the VS Code JSON and model fields") from None


def editor_proxy():
    """Only consider the operator's proxy. Workspace settings cannot redirect account traffic."""
    from .agents.editor_sources import document
    from .mcp_servers import _app_support
    from .runtime_profiles import endpoint

    config = document(_app_support("Code") / "User" / "settings.json")
    if config.get("http.proxySupport", "override") != "override":
        return {}
    try:
        proxy = address(config["http.proxy"])
        endpoint(proxy, True)
    except (BridgeError, KeyError, AttributeError):
        return {}
    bypass = config.get("http.noProxy", [])
    if not isinstance(bypass, list) or not all(isinstance(item, str) for item in bypass):
        return {}
    return {"http.proxy": proxy, "http.noProxy": bypass, "http.proxySupport": "override"}


def use_editor_proxy(profiles, expected):
    config = editor_proxy()
    if not config or expected != config["http.proxy"] or profiles.state()["prefs"].get("default_network"):
        raise BridgeError("Network settings changed. Reopen settings and try again.")
    return import_settings(profiles, "", json.dumps(config), default_network=True)

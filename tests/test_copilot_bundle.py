import io
import tarfile
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest

from ccc_mcp.adapters import copilot_bundle
from ccc_mcp.adapters.agents import copilot
from ccc_mcp.infra.errors import BridgeError


def _sdk(root, target):
    return NS(CLI_VERSION="1.0.112", get_runtime_platform=lambda: target, get_cache_dir=lambda _: root,
              _runtime_bundle_lock=lambda _: nullcontext())


@pytest.mark.parametrize("target", ["win32-x64", "win32-arm64", "darwin-arm64", "linux-x64"])
def test_sdk_runtime_uses_matching_cache_and_respects_external_executable(tmp_path, monkeypatch, target):
    root = tmp_path / "Test 目錄"
    sdk = _sdk(root, target)
    folder = root / "prebuilds" / target
    windows = target.startswith("win32")
    name = "copilot-runtime.exe" if windows else "copilot-runtime"
    checked = []
    monkeypatch.setattr(copilot.platform, "mac_ver", lambda: ("13.5.0",))
    sdk._runtime_bundle_is_complete = lambda path, exe: checked.append((path, exe)) or (path / exe).is_file()
    with pytest.raises(BridgeError):
        copilot.runtime_command(None, {}, sdk, download=False)
    folder.mkdir(parents=True)
    (folder / name).touch()
    assert copilot.runtime_command(None, {}, sdk, download=False) == (None if windows else str(folder / name), ())
    assert checked == [(folder, name)] * 2
    custom = str(root / name)
    assert copilot.runtime_command(None, {"runtime": custom}, sdk) == (custom, ())


def _archive(*names):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name in names:
            file = tarfile.TarInfo("package/" + name)
            file.size = 1
            archive.addfile(file, io.BytesIO(b"x"))
    return data.getvalue()


def test_older_mac_uses_standalone_node_and_verified_cli_only_once(tmp_path, monkeypatch):
    sdk = _sdk(tmp_path, "darwin-arm64")
    monkeypatch.setattr(copilot.platform, "mac_ver", lambda: ("13.4.1",))
    node = str(tmp_path / "Node 22" / "node")
    items = [{"executable": str(tmp_path / "Other.app" / "Contents" / "node"), "short_version": "24"},
             {"executable": str(tmp_path / "node"), "short_version": "20"}]
    monkeypatch.setattr("ccc_mcp.adapters.runtime.discover_runtimes", lambda _: items)
    with pytest.raises(BridgeError, match="Node.js 22"):
        copilot.runtime_command(None, {}, sdk)
    items.append({"executable": node, "short_version": "22"})
    calls = []

    def fetch(version, platform):
        calls.append((version, platform))
        return _archive("app.js", "cli-main.js", "package.json")

    sdk._fetch_verified_release_package = fetch
    copilot_bundle.ensure_script(sdk)
    copilot_bundle.ensure_script(sdk)
    assert calls == [(sdk.CLI_VERSION, "darwin-arm64")]
    path, args = copilot.runtime_command(None, {}, sdk, download=False)
    assert path == node and args == (str(copilot_bundle.script_root(sdk) / "app.js"),)


def test_bad_cli_bundle_is_never_published(tmp_path):
    sdk = _sdk(tmp_path, "darwin-x64")
    sdk._fetch_verified_release_package = lambda *_: _archive("../escape")
    with pytest.raises(ValueError, match="Unexpected"):
        copilot_bundle.ensure_script(sdk)
    assert not copilot_bundle.script_root(sdk).exists()

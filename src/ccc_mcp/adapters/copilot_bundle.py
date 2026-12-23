"""Provision the pinned SDK bundle in a child with the selected proxy and CA.

The native macOS host needs 13.5. On older Macs retain the same release's Node
entrypoint and its assets, which the SDK's hostless extraction normally omits.
"""
import io
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


def script_root(cli):
    return cli.get_cache_dir(cli.CLI_VERSION) / "node-cli" / cli.CLI_VERSION / cli.get_runtime_platform()


def installed(root):
    return all((root / name).is_file() for name in ("app.js", "cli-main.js", "package.json", ".complete"))


def _unpack(data, root):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if member.isdir():
                continue
            if (not member.isfile() or len(parts) < 2 or parts[0] != "package" or ".." in parts
                    or "\\" in member.name or ":" in member.name):
                raise ValueError("Unexpected Copilot package entry")
            target = root.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
            target.chmod(member.mode & 0o755)


def ensure_script(cli):
    root = script_root(cli)
    root.parent.mkdir(parents=True, exist_ok=True)
    with cli._runtime_bundle_lock(root):
        if installed(root):
            return
        data = cli._fetch_verified_release_package(cli.CLI_VERSION, cli.get_runtime_platform())
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            stage = Path(tmp) / "bundle"
            _unpack(data, stage)
            (stage / ".complete").touch()
            if not installed(stage):
                raise ValueError("Incomplete Copilot package")
            if root.exists():
                root.rename(Path(tmp) / "incomplete")
            stage.rename(root)


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    from copilot import _cli_download

    if sys.argv[2] == "node":
        ensure_script(_cli_download)
    else:
        _cli_download.ensure_runtime_wrapper()

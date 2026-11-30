import json


class BridgeError(Exception):
    """A safe, actionable domain error."""


class VersionConflict(BridgeError):
    pass


class PermissionDenied(BridgeError):
    pass


class ContractDriftBlocked(PermissionDenied):
    """A pinned role was frozen under a fixed contract that has since changed incompatibly."""


class AgentCancelled(BridgeError):
    pass


class AgentTimeout(BridgeError):
    pass


def _reported_errors(stdout):
    """The error messages a CLI printed as JSON lines on its output (`codex exec --json` says why
    it failed there, and nothing on stderr). Only error events are read, never the rest."""
    found = []
    for line in (stdout or "").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict) or item.get("type") not in ("error", "turn.failed"):
            continue
        error = item.get("error")
        message = error.get("message") if isinstance(error, dict) else item.get("message")
        if isinstance(message, str) and message.strip() and message.strip() not in found:
            found.append(message.strip())
    return "; ".join(found)


class AgentProcessError(BridgeError):
    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr
        said = "; ".join(part for part in (_reported_errors(stdout), (stderr or "").strip()) if part)
        super().__init__(f"Agent exited {returncode}: {said[:2000]}")

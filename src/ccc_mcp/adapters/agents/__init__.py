from typing import Protocol

from .base import BaseAgentAdapter
from .claude import ClaudeCodeAdapter
from .codex import CodexAdapter
from .copilot import CopilotAdapter
from .fake import FakeAgentAdapter
from .gemini import GeminiAdapter

# Worker-dispatched providers only. "fake" is selected by adapter kind, not provider,
# and "chatgpt" is interactive (handled by prepare_chatgpt_execution), never dispatched
# through this registry, so neither belongs here.
ADAPTERS: dict[str, type[BaseAgentAdapter]] = {
    "copilot": CopilotAdapter,
    "codex": CodexAdapter,
    "claude": ClaudeCodeAdapter,
    "gemini": GeminiAdapter,
}

class AgentRuntime(Protocol):
    """One conversation turn. Implementations own their sessions and tool loop."""

    async def execute(self, prompt, root, emit, cancelled, timeout): ...


def builtin_runtime(home, model, *, servers=None) -> AgentRuntime:
    from .copilot import CopilotRuntime

    return CopilotRuntime(home, model, servers=servers, project_chat=True)


def create_adapter(provider, home):
    return ADAPTERS[provider](home) if provider == "copilot" else ADAPTERS[provider]()


__all__ = ["ADAPTERS", "create_adapter", "CopilotAdapter", "BaseAgentAdapter", "ClaudeCodeAdapter", "CodexAdapter", "FakeAgentAdapter", "GeminiAdapter"]

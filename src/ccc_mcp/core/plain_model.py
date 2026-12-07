"""What a plain-language rewrite of a stopped stage may say. Kept apart so the CLI adapters can name it."""

from typing import Literal

from .models import StrictModel


class PlainItem(StrictModel):
    level: Literal["must", "important", "info", "no_action"]
    title: str
    effect: str
    action: str


class PlainNote(StrictModel):
    summary: str
    items: list[PlainItem]


class TranslationNote(StrictModel):
    texts: list[str]


class EnvironmentFix(StrictModel):
    """What a test that failed to run says about the computer it ran on, and the one change that would let it run."""

    cause: Literal["environment", "code", "unknown"]
    explanation: str
    fix: Literal["set_runtime", "install", "none"]
    language: str | None = None
    executable: str | None = None
    install_command: list[str] | None = None

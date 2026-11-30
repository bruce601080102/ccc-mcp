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

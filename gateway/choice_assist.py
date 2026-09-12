"""Choice Assist session-mode state for interactive sessions.

This module is deliberately lightweight: it only tracks whether Choice Assist
is enabled for a session (``off`` / ``on`` / ``once``), with expiry and
chat/topic/user binding.  It does NOT render prompts, own a pending-interaction
registry, or send pickers.

The actual user-interaction contract is handled by the native ``clarify`` tool
(see ``gateway/run.py::_clarify_callback_sync`` and ``tools/clarify_tool.py``),
which already provides a visible Telegram inline keyboard as a second message,
a blocking wait for a verified user response, typed-reply fallback, ``Other``
freeform input, timeout sentinels, and session-boundary cleanup.

Interactive Runtime uses this state to decide whether to call ``clarify`` at an
eligible response point: when the session mode is ``on`` or ``once``, the agent
offers 2-4 visible directions via ``clarify``; otherwise it ends the turn with a
concrete response point and typed input only.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional


@dataclass
class ChoiceAssistState:
    mode: str = "off"  # off, on, once
    expires_at: float = 0.0
    chat_id: str = ""
    topic_id: Optional[str] = None
    user_id: Optional[str] = None

    def enabled(self, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        return self.mode in {"on", "once"} and (not self.expires_at or now < self.expires_at)

    def consume(self) -> None:
        if self.mode == "once":
            self.mode = "off"


class ChoiceAssist:
    """Per-session Choice Assist mode store (mode + binding + expiry only)."""

    def __init__(self, expiry_seconds: float = 900):
        self.expiry_seconds = expiry_seconds
        self._states: dict[str, ChoiceAssistState] = {}

    def set_mode(self, key: str, mode: str, *, chat_id: str, topic_id=None, user_id=None) -> str:
        mode = (mode or "").lower()
        if mode not in {"on", "off", "once"}:
            return "Usage: choices on|off|once"
        self._states[key] = ChoiceAssistState(
            mode,
            time.time() + self.expiry_seconds,
            str(chat_id),
            str(topic_id) if topic_id is not None else None,
            str(user_id) if user_id is not None else None,
        )
        return f"Choice Assist {mode}."

    def state_for(self, key: str) -> Optional[ChoiceAssistState]:
        state = self._states.get(key)
        if state and not state.enabled():
            self._states.pop(key, None)
            return None
        return state

    def enabled(self, key: str, now: Optional[float] = None) -> bool:
        state = self.state_for(key)
        return state is not None and state.enabled(now)

    def consume_once(self, key: str) -> None:
        state = self._states.get(key)
        if state is not None:
            state.consume()

    def runtime_directive(self, key: str) -> str:
        """Return the ephemeral agent instruction for an active session."""
        state = self.state_for(key)
        if state is None or not state.enabled():
            return ""
        return (
            f"[Choice Assist mode is {state.mode} for this session. At an eligible "
            "concrete decision point, finish the prose beat and then call the native "
            "`clarify` tool with 2-4 materially distinct choices. Do not merely print "
            "choices or state that Choice Assist is on. If there is no eligible "
            "decision point, no picker is required. Never invent a choice or advance "
            "after a delivery-failure or timeout sentinel.]"
        )

    def record_clarify_response(self, key: str, response: str) -> bool:
        """Consume ``once`` only after a real, non-sentinel user response."""
        value = (response or "").strip()
        if not value or (value.startswith("[") and value.endswith("]")):
            return False
        self.consume_once(key)
        return True

"""File-backed call context registry bridging `br-caller call` and `br-caller serve`."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from br_caller.storage import sanitize_call_id


class CallContextSpec(BaseModel):
    """Configuration for a scheduled or active outbound call."""

    call_id: str
    to_number: str
    goal: str
    language: str = "PT-BR"
    tts_provider: str | None = None
    caller_name: str = "Lucas"
    target_name: str | None = None
    extra_context: str | None = None
    twilio_call_sid: str | None = None
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )


class CallRegistry:
    """Stores pending/active call goals on disk so CLI and server processes stay in sync."""

    def __init__(self, calls_dir: Path) -> None:
        self.pending_dir = calls_dir / "_registry"
        self.pending_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def generate_call_id(prefix: str = "call") -> str:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        short = uuid.uuid4().hex[:6]
        return f"{prefix}_{ts}_{short}"

    def _spec_path(self, call_id: str) -> Path:
        return self.pending_dir / f"{sanitize_call_id(call_id)}.json"

    def save(self, spec: CallContextSpec) -> Path:
        path = self._spec_path(spec.call_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)
        return path

    def get(self, call_id: str) -> CallContextSpec | None:
        path = self._spec_path(call_id)
        if not path.exists():
            return None
        try:
            return CallContextSpec.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return None

    def update_twilio_sid(self, call_id: str, twilio_call_sid: str) -> CallContextSpec | None:
        spec = self.get(call_id)
        if spec is None:
            return None
        spec.twilio_call_sid = twilio_call_sid
        self.save(spec)
        return spec

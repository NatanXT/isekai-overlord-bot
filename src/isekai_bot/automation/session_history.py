"""Local bounded session history store for automation observability (R0.1.0-O)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from isekai_bot.automation.models import ForgeWorkflowProgress


@dataclass(frozen=True, slots=True)
class AutomationSessionRecord:
    """Summary record of a single or continuous automation session."""

    run_id: str
    started_at: str
    ended_at: str
    mode: str
    profile_id: str
    rarity_id: str | None
    final_state: str
    cycles_completed: int
    equipments_found: int
    equipments_equipped: int
    equipments_sold: int
    equipments_waiting: int
    elapsed_s: float
    closure_reason: str


class SessionHistoryStore:
    """Persists bounded automation session records atomically in DATA_ROOT/metadata."""

    def __init__(self, metadata_dir: Path, max_records: int = 100) -> None:
        self._file = metadata_dir / "automation_sessions.json"
        self._max_records = max(10, max_records)
        self._lock = threading.Lock()

    def load_all(self) -> list[AutomationSessionRecord]:
        if not self._file.exists():
            return []
        try:
            raw = json.loads(self._file.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            return [AutomationSessionRecord(**item) for item in raw if isinstance(item, dict)]
        except Exception:
            return []

    def append_progress(
        self,
        progress: ForgeWorkflowProgress,
        started_at: str,
        profile_id: str,
        rarity_id: str | None,
    ) -> AutomationSessionRecord:
        rec = AutomationSessionRecord(
            run_id=progress.run_id,
            started_at=started_at,
            ended_at=datetime.now().isoformat(timespec="seconds"),
            mode=progress.mode.value,
            profile_id=profile_id,
            rarity_id=rarity_id,
            final_state=progress.state.value,
            cycles_completed=progress.cycles_completed,
            equipments_found=progress.equipments_found,
            equipments_equipped=progress.equipments_equipped,
            equipments_sold=progress.equipments_sold,
            equipments_waiting=progress.equipments_waiting,
            elapsed_s=progress.elapsed_s,
            closure_reason=progress.reason,
        )
        with self._lock:
            if self._file.exists():
                try:
                    raw = json.loads(self._file.read_text(encoding="utf-8"))
                    if not isinstance(raw, list):
                        raise ValueError("Histórico inválido (não é lista JSON).")
                    records = [
                        AutomationSessionRecord(**item) for item in raw if isinstance(item, dict)
                    ]
                except Exception:
                    backup = self._file.with_name(
                        f"automation_sessions.corrupt.{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
                    )
                    shutil.copy2(self._file, backup)
                    records = []
            else:
                records = []
            records.insert(0, rec)
            records = records[: self._max_records]

            self._file.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps([asdict(r) for r in records], indent=2, ensure_ascii=False)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".sess_", suffix=".tmp", dir=str(self._file.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                os.replace(tmp_name, self._file)
            finally:
                tmp_p = Path(tmp_name)
                if tmp_p.exists():
                    tmp_p.unlink(missing_ok=True)
        return rec

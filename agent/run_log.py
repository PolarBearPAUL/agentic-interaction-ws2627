"""Log runs in JSONL format. Um die Aufrufe der Agenten zu protokollieren."""

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

class RunLog:
    def __init__(self, root: Path):
            self.run_id = uuid4().hex   # One ID per run, is in each line
            self.model = None           # will be set as soon as the config is loaded
            folder = root / "logs"
            folder.mkdir(exist_ok=True)  # Create a folder if it's missing.
            self.path = folder / f"{self.run_id}.jsonl"  # one separate file per run
            self.condition = None
            self.origin="requested" # "requested" (task from user) or "triggered" (--trigger)
            # origin is logged when the run starts, but can be changed later if the run is triggered by a signal
            


    def write(self, event, *, ok=True, tool=None, args=None, duration_ms=0):
        record = {
                "ts": datetime.now(timezone.utc).isoformat(),  # ISO 8601
                "run_id": self.run_id,
                "event": event,
                "tool": tool,
                "args": args,
                "ok": ok,
                "model": self.model,
                "duration_ms": duration_ms,
                "condition": self.condition,
                "origin": self.origin
            }
        with self.path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")
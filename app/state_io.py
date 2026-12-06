"""Atomic local writes with an optional, request-scoped durable cloud checkpoint."""
import contextvars
import json
from pathlib import Path

checkpoint = contextvars.ContextVar('pulse_checkpoint', default=None)


def write(path, value, exclusive=False):
    path = Path(path)
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode()
    sink = checkpoint.get()
    # Persist before exposing a successful claim or acknowledging an external write.
    if sink:
        sink(path, raw, exclusive)
    path.parent.mkdir(parents=True, exist_ok=True)
    if exclusive:
        try:
            with path.open('xb') as handle:
                handle.write(raw)
        except FileExistsError:
            raise ValueError('Allocation already claimed; do not replay writes') from None
    else:
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(raw)
        tmp.replace(path)

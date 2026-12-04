#!/usr/bin/env python3
"""Apply Armada's gamescope process settings without the hardware power daemon."""
import signal
import sys
from pathlib import Path
from threading import Event

sys.path.insert(0, "/usr/lib/armada")
import armada_perf

def main():
    if Path("/run/systemd/container").read_text().strip() != "droidspaces":
        raise RuntimeError("armada-container-perf requires a Droidspaces container")
    stop = Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    last_error = None
    warned_scheduler = None
    while not stop.is_set():
        try:
            values = armada_perf.effective_state(armada_perf.read_state())
            scheduler = values.get("scheduler")
            if scheduler in ("cosmos", "lavd") and scheduler != warned_scheduler:
                print(f"armada-container-perf: {scheduler} needs host sched_ext support; applying process settings only", flush=True)
                warned_scheduler = scheduler
            armada_perf.apply_gamescope(values)
            last_error = None
        except (OSError, ValueError, TypeError) as error:
            message = str(error)
            if message != last_error:
                print(f"armada-container-perf: {message}", file=sys.stderr, flush=True)
                last_error = message
        stop.wait(1)

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Print the last 5 backend rows as 6 lines (header + 5 rows).

Columns shown are the full backend columns: id, ts, serial, runtime, energy, battery.
"""

from eg4_inverter_api.backend.db import latest_samples


def main() -> None:
    rows = latest_samples(5)  # newest first
    cols = ["id", "ts", "serial", "runtime", "energy", "battery"]
    print(",".join(cols))
    for r in rows:
        # Ensure values contain no newlines to keep one line per row
        def norm(x):
            s = str(x if x is not None else "")
            return s.replace("\n", " ")

        values = [
            norm(r.get("id")),
            norm(r.get("ts")),
            norm(r.get("serial")),
            norm(r.get("runtime")),
            norm(r.get("energy")),
            norm(r.get("battery")),
        ]
        print(",".join(values))


if __name__ == "__main__":
    main()

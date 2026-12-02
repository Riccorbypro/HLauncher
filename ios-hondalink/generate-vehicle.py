# SPDX-License-Identifier: GPL-3.0-only
"""Select the probe's receive-only signals from the Pi's existing SDK definitions."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hlauncher.protocol.vehicle_signals import BY_ID, SESSION_PREFIX, UNITS, label, signal_subscriptions

ids = (152, 44, 40)
rows = signal_subscriptions(ids)
payload = bytearray((2, 0, 0, 10, 1, 1, 0, len(rows)))
for row in rows:
    payload.extend(row["message_id"].to_bytes(4, "big"))
    payload.extend((row["can_type"], row["length"]))
    payload.extend(bytes.fromhex(row["mask"]))

signals = []
for identifier in ids:
    info = BY_ID[identifier]
    sources = []
    for source in info["sources"]:
        assert not source["signed"] and source["length"] <= 8
        sources.append({
            "message": source["message_id"],
            "length": source["length"],
            "bits": source["bits"],
            "shift": source["trailing_offset"],
            "factor": source["factor"],
            "offset": source["offset"],
        })
    signals.append({"label": label(info), "unit": UNITS[identifier], "sources": sources})

print(json.dumps({"prefix": list(SESSION_PREFIX), "subscription": list(payload), "signals": signals}))

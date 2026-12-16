"""Exercise the built native messaging executable against the installed PLA."""
import json
from pathlib import Path
import struct
import subprocess
import sys

origin = "chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea/"
exe = Path(sys.argv[1]).resolve()
request = json.dumps({"protocol": 1, "op": "snapshot"}).encode()
result = subprocess.run([str(exe), origin], input=struct.pack("<I", len(request)) + request,
                        capture_output=True, timeout=20, check=True)
size, = struct.unpack("<I", result.stdout[:4])
assert len(result.stdout[4:]) == size
data = json.loads(result.stdout[4:])
assert data["protocol"] == 1 and data["state"] == "connected", data.get("state")
assert data["scope"] == "local_global"
assert data["activity_available"] and data["tasks_available"]
assert data["activities"], "No real activity records observed"
assert all(not (set(row) & {"arguments", "payload", "request", "result", "stdout", "stderr", "fingerprint"})
           for row in data["activities"] + data["tasks"])
print(json.dumps({"state": data["state"], "scope": data["scope"], "activities": len(data["activities"]),
                  "tasks": len(data["tasks"]), "counts": data["counts"],
                  "real_activity_outcomes": sorted({item["outcome"] for item in data["activities"]})},
                 ensure_ascii=False))

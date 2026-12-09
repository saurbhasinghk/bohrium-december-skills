"""Append-only event store with a SHA-256 hash chain (event sourcing core).

Every analysis fact enters the notebook as an immutable event.  Reports and
result.json are projections rebuilt from the event log, never hand-edited.
"""
import hashlib, json, os

def _canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)

def sha(obj):
    if isinstance(obj, (bytes, bytearray)):
        return hashlib.sha256(bytes(obj)).hexdigest()
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()

class EventStore:
    def __init__(self, path=None):
        self.path = path
        self.events = []
        self._prev = "GENESIS"
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            ev = json.loads(line)
                            self.events.append(ev)
                            self._prev = ev.get("hash", self._prev)
            except Exception:
                self.events = []; self._prev = "GENESIS"

    def append(self, etype, node, payload):
        ev = {"seq": len(self.events) + 1, "type": etype, "node": node,
              "payload": payload, "prev_hash": self._prev}
        ev["hash"] = sha({"seq": ev["seq"], "type": etype, "node": node,
                          "payload": payload, "prev_hash": self._prev})
        self._prev = ev["hash"]
        self.events.append(ev)
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(_canon(ev) + "\n")
        return ev

    def by_type(self, etype):
        return [e for e in self.events if e["type"] == etype]

    def verify_chain(self):
        prev = "GENESIS"
        for ev in self.events:
            if ev.get("prev_hash") != prev:
                return False, f"seq {ev.get('seq')}: prev_hash mismatch"
            expect = sha({"seq": ev["seq"], "type": ev["type"], "node": ev["node"],
                          "payload": ev["payload"], "prev_hash": prev})
            if expect != ev.get("hash"):
                return False, f"seq {ev.get('seq')}: hash mismatch"
            prev = ev["hash"]
        return True, f"chain ok, {len(self.events)} events, head={prev[:16]}"

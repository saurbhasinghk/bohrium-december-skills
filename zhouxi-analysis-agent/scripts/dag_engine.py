"""DAG plan execution with declared recovery branches.

A plan is a directed acyclic graph of analysis nodes.  Each node declares
dependencies, a completion criterion, a primary implementation and (where
meaningful) a recovery branch that runs automatically when the primary
fails or its preconditions are violated.  Every outcome — success,
recovery, or honest not_computable — is written to the event store, so a
failed step never silently disappears and never blocks unrelated branches.
"""
import traceback

class Node:
    def __init__(self, nid, title, depends_on, criterion, primary, recovery=None, recovery_when=""):
        self.id = nid; self.title = title; self.depends_on = list(depends_on)
        self.criterion = criterion; self.primary = primary
        self.recovery = recovery; self.recovery_when = recovery_when
        self.status = "pending"; self.detail = {}

class Dag:
    def __init__(self, store):
        self.nodes = {}; self.order = []; self.store = store

    def add(self, node):
        self.nodes[node.id] = node; return node

    def topo(self):
        seen, out, temp = set(), [], set()
        def visit(nid):
            if nid in seen: return
            if nid in temp: raise ValueError(f"DAG cycle at {nid}")
            temp.add(nid)
            for dep in self.nodes[nid].depends_on:
                if dep in self.nodes: visit(dep)
            temp.discard(nid); seen.add(nid); out.append(nid)
        for nid in self.nodes: visit(nid)
        self.order = out; return out

    def run(self, ctx):
        self.topo()
        self.store.append("plan_declared", "dag", {
            "nodes": [{"id": n.id, "title": n.title, "depends_on": n.depends_on,
                       "completion_criterion": n.criterion,
                       "has_recovery_branch": n.recovery is not None,
                       "recovery_when": n.recovery_when} for n in self.nodes.values()],
            "execution_order": self.order})
        for nid in self.order:
            node = self.nodes[nid]
            blocked = [d for d in node.depends_on
                       if self.nodes[d].status in ("failed",)]
            if blocked:
                node.status = "not_computable"
                node.detail = {"reason": f"upstream node(s) failed without recovery: {blocked}"}
                self.store.append("node_not_computable", nid, node.detail)
                continue
            self.store.append("node_started", nid, {"title": node.title})
            try:
                detail = node.primary(ctx) or {}
                node.status = detail.pop("_status", "passed")
                node.detail = detail
                self.store.append("node_completed", nid, {"status": node.status, **detail})
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                self.store.append("node_failed", nid, {"error": err,
                                  "traceback_tail": traceback.format_exc()[-600:]})
                if node.recovery is not None:
                    try:
                        detail = node.recovery(ctx, exc) or {}
                        # a recovery may itself conclude not_computable; honor it
                        node.status = detail.pop("_status", "recovered")
                        node.detail = {"recovered_from": err, **detail}
                        self.store.append("node_recovered", nid, node.detail)
                    except Exception as exc2:
                        node.status = "failed"
                        node.detail = {"error": err, "recovery_error": f"{type(exc2).__name__}: {exc2}"}
                        self.store.append("node_failed_final", nid, node.detail)
                else:
                    node.status = "failed"; node.detail = {"error": err}
        return self.summary()

    def summary(self):
        return {"execution_order": self.order,
                "nodes": {nid: {"title": n.title, "depends_on": n.depends_on,
                                "completion_criterion": n.criterion, "status": n.status,
                                "has_recovery_branch": n.recovery is not None,
                                "detail": n.detail} for nid, n in self.nodes.items()},
                "counts": {s: sum(1 for n in self.nodes.values() if n.status == s)
                           for s in ("passed", "recovered", "not_computable", "failed")}}

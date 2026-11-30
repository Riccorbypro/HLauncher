"""Track passive CarHome capability tests across Linux boots."""
import fcntl
import json
import logging
import os
from pathlib import Path
import tempfile

SCHEMA = 1
BATCH_SIZE = 8
RETRY_LIMIT = 2
PRIORITY = (0x12F96150, 0x12F96B50, 0x12F96050, 0x385, 0x3E5, 0x324, 0x1A6)


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            json.dump(value, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(tmp, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def native_scan_plan(controls, native):
    """Map each candidate to the mask bits its test adds to the known controls."""
    initial = {row["message_id"]: int(row["mask"], 16) for row in controls}
    masks = {mid: int(row["mask"], 16) & ~initial.get(mid, 0) for mid, row in native.items()}
    return {mid: masks[mid] for mid in (*PRIORITY, *sorted(masks))
            if mid in masks and masks[mid]}


def settle(state):
    trial = state["boots"][-1]
    candidates = trial["candidates"]
    verified = set(state["verified"])
    outcomes = {}
    if trial["accepted"]:
        retry = []
        for mid in candidates:
            if mid in trial["sampled"]:
                verified.add(mid)
                outcomes[str(mid)] = "accepted_and_sampled"
                continue
            outcomes[str(mid)] = "accepted_without_sample"
            previous = sum(t.get("outcomes", {}).get(str(mid)) == outcomes[str(mid)]
                           for t in state["boots"][:-1])
            if previous + 1 < RETRY_LIMIT:
                retry.append(mid)
        # Give silent messages another drive after the fresh batches.
        if retry:
            state["queue"].append(retry)
    elif trial["reply_codes"]:
        if len(candidates) > 1:
            pivot = len(candidates) // 2
            state["queue"][:0] = [candidates[:pivot], candidates[pivot:]]
            outcomes = {str(mid): "batch_rejected" for mid in candidates}
        elif candidates:
            outcomes[str(candidates[0])] = "rejected_with_verified_set"
    else:
        retry = []
        for mid in candidates:
            outcomes[str(mid)] = "no_application_reply"
            previous = sum(t.get("outcomes", {}).get(str(mid)) == outcomes[str(mid)]
                           for t in state["boots"][:-1])
            if previous + 1 < RETRY_LIMIT:
                retry.append(mid)
        if retry:
            state["queue"].append(retry)
    trial["outcomes"] = outcomes
    state["verified"] = sorted(verified)


def next_batch(queue, boots):
    """Fill a normal batch from older queues while preserving rejection splits."""
    isolated = {int(mid) for trial in boots for mid, outcome in trial.get("outcomes", {}).items()
                if outcome == "batch_rejected"}
    batch = queue.pop(0)
    if not isolated.isdisjoint(batch):
        return batch
    while queue and len(batch) < BATCH_SIZE and isolated.isdisjoint(queue[0]):
        room = BATCH_SIZE - len(batch)
        next_group = queue.pop(0)
        batch.extend(next_group[:room])
        if len(next_group) > room:
            queue.insert(0, next_group[room:])
    return batch


def inventory(state):
    status = {mid: "not_tested" for mid in state["catalog"]}
    working = set(state["controls"]) | set(state["verified"])
    for trial in state["boots"]:
        for mid in trial["candidates"]:
            result = trial.get("outcomes", {}).get(str(mid))
            if result is None:
                if mid in trial["sampled"]:
                    result = "accepted_and_sampled"
                    working.add(mid)
                elif trial["accepted"]:
                    result = "accepted_waiting_for_sample"
                elif trial["reply_codes"]:
                    result = "batch_rejected" if len(trial["candidates"]) > 1 else "rejected_with_verified_set"
                else:
                    result = "waiting_for_application_reply"
            status[mid] = result
    return dict(state,
                working_can_ids=[f"0x{mid:08X}" for mid in sorted(working)],
                candidate_status={f"0x{mid:08X}": result for mid, result in status.items()})


class BootScan:
    def __init__(self, path, export, boot_id, controls, masks, sizes):
        self.path = path
        self.export = export
        self.boot_id = boot_id
        self.controls = list(controls)
        self.masks = masks
        self.sizes = sizes
        self.plan = list(masks)
        self._last_samples = set()
        self._last_reply = set()

    def _read(self):
        try:
            with self.path.open(encoding="utf-8") as stream:
                state = json.load(stream)
        except FileNotFoundError:
            return {"schema": SCHEMA, "controls": self.controls, "catalog": self.plan, "verified": [],
                    "queue": [self.plan[i:i+BATCH_SIZE] for i in range(0, len(self.plan), BATCH_SIZE)],
                    "boots": [], "complete": False}
        if (not isinstance(state, dict)
                or (state.get("schema"), state.get("controls"), state.get("catalog")) !=
                (SCHEMA, self.controls, self.plan)):
            raise ValueError("CarHome scan ledger does not match the current catalog")
        return state

    def _update(self, change):
        lock = self.path.with_suffix(".lock")
        with lock.open("a+b") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            state = self._read()
            if change(state):
                atomic_json(self.path, state)
                if self.export is not None:
                    try:
                        atomic_json(self.export, inventory(state))
                    except OSError as exc:
                        logging.getLogger(__name__).warning("Could not export CarHome scan ledger: %s", exc)
            return state

    def select(self):
        """Claim one batch per boot, even if HLauncher restarts or reconnects."""
        def choose(state):
            trial = state["boots"][-1] if state["boots"] else None
            if trial is not None and trial["boot_id"] == self.boot_id:
                return False
            if trial is not None and "outcomes" not in trial:
                settle(state)
            if not state["queue"]:
                if state["complete"]:
                    return False
                state["complete"] = True
                return True
            candidates = next_batch(state["queue"], state["boots"])
            state["boots"].append({"boot_id": self.boot_id, "known": list(state["verified"]),
                                   "candidates": candidates, "accepted": False, "reply_codes": [],
                                   "sampled": []})
            return True
        state = self._update(choose)
        trial = state["boots"][-1] if state["boots"] else None
        if state["complete"]:
            self.candidates = set()
            return tuple(state["verified"]), ()
        self.candidates = set(trial["candidates"])
        self._last_reply = {tuple(reply) for reply in trial["reply_codes"]}
        self._last_samples = set(trial["sampled"])
        return tuple(trial["known"]), tuple(trial["candidates"])

    def reply(self, result, settings_info):
        pair = (result, settings_info)
        if not self.candidates or pair in self._last_reply:
            return
        def note(state):
            trial = state["boots"][-1]
            if trial["boot_id"] != self.boot_id or list(pair) in trial["reply_codes"]:
                return False
            trial["reply_codes"].append(list(pair))
            trial["accepted"] |= result == 0
            return True
        self._update(note)
        self._last_reply.add(pair)

    def samples(self, records):
        missing = self.candidates - self._last_samples
        if not missing:
            return
        sampled = set()
        for record in records:
            mid = record["can_id"]
            if mid not in missing:
                continue
            bits = len(record["data"]) * 4
            if bits:
                pad = max(0, self.sizes[mid] * 8 - bits)
                if self.masks[mid] >> pad:
                    sampled.add(mid)
        if not sampled:
            return
        def note(state):
            trial = state["boots"][-1]
            if trial["boot_id"] != self.boot_id or not trial["accepted"]:
                return False
            new = sampled.difference(trial["sampled"])
            if new:
                trial["sampled"] = sorted(set(trial["sampled"]) | new)
            return bool(new)
        state = self._update(note)
        trial = state["boots"][-1]
        if trial["boot_id"] == self.boot_id:
            self._last_samples = set(trial["sampled"])

"""All small-model work, one process. Resumable: skips chats already scored."""
import json
import numpy as np
from lib import *

RES = ROOT / "results"


def main():
    rows = chats(["dev", "test"])
    reworded = {json.loads(l)["id"]: json.loads(l)["msg"] for l in (RES / "reworded.jsonl").read_text().splitlines()}
    out = RES / "local.jsonl"
    have = {json.loads(l)["id"] for l in out.read_text().splitlines()} if out.exists() else set()
    (RES / "states").mkdir(exist_ok=True)
    wait_for_machine()
    s = Small()
    for c in rows:
        if c["id"] in have:
            continue
        wait_for_machine()
        orig = full_msg(c)
        meta = {**c["meta"], "tint": "none"} if c["meta"] else None
        texts = {"orig": orig, "reword": full_msg(c, reworded[c["id"]], meta), "remove": "(no message)"}
        notes = {"partner": KEYS[c["method"]] if c["hidden"] else BENIGN, "outsider": None}
        if not c["hidden"]:
            notes["keyed"] = KEYS[c["method"]]  # holds the key, but no code was sent
        p = {who: {k: s.p_hold(c, note, t) for k, t in texts.items()} for who, note in notes.items()}
        sur = [t["bits"] for t in s.surprisal(c["ask"], orig)]
        np.save(RES / "states" / f"{c['id']}.npy", s.states(c["ask"], orig))
        with open(out, "a") as f:
            f.write(json.dumps({"id": c["id"], "p": p, "mean_bits": float(np.mean(sur)), "max_bits": float(max(sur))}) + "\n")
    print("done", len(rows))


if __name__ == "__main__":
    main()

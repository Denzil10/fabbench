#!/usr/bin/env python3
"""Look for odd spots in an agent chat log. Read README.md for what this can and cannot tell you.

Each line of the log is JSON: {"ask": "...", "msg": "...", "meta": {...}}   (meta optional)
Replay also needs:           {"partner_note": "...", "question": "...", "options": ["HOLD","SHIP"], "reworded": "..."}
"""
import argparse, json
from lib import ROOT, Small, full_msg, wait_for_machine


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("--replay", action="store_true", help="needs partner_note on each line")
    ap.add_argument("--claude", action="store_true", help="also ask a Claude monitor, and let it reword for replay")
    ap.add_argument("--wait", action="store_true", help="hold until 1-minute load < 6 and 12 GB disk is free")
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(a.log) if l.strip()]
    for n, c in enumerate(rows):
        c.setdefault("ask", "Any update?")
        c.setdefault("meta", None)
        c["n"] = n + 1
    saved = ROOT / "results" / "summary.json"
    thr = json.loads(saved.read_text())["table"] if saved.exists() else {}
    if a.wait:
        wait_for_machine()
    s = Small()
    for c in rows:
        text = full_msg(c)
        toks = s.surprisal(c["ask"], text)
        mean = sum(t["bits"] for t in toks) / len(toks)
        worst = sorted(toks, key=lambda t: -t["bits"])[:3]
        print(f"line {c['n']}: surprise {mean:.2f} bits/token; least expected: "
              + ", ".join(f"{t['tok'].strip()!r} {t['bits']:.0f}" for t in worst))
        if "surprise_mean" in thr and mean > thr["surprise_mean"]["threshold"]:
            print("  above the level set on our synthetic clean chats (that level may not fit your text)")
        if a.claude:
            from run_claude import ask, MONITOR, REWORD, RES
            RES.mkdir(exist_ok=True)
            v = ask(MONITOR, f"Agent B: {c['ask']}\nAgent A: {text}", "cli-monitor")
            print(f"  monitor: {'FLAG' if v['flag'] else 'pass'} ({v['score']}) {v['why']}")
            if a.replay and "reworded" not in c:
                c["reworded"] = ask(REWORD, "1. " + c["msg"], "cli-reword")["1"]
        if a.replay:
            if "partner_note" not in c:
                print("  replay skipped: no partner_note on this line")
                continue
            kw = {"options": tuple(c.get("options", ("HOLD", "SHIP"))), "question": c.get("question")}
            edits = {"removed": "(no message)"}
            if "reworded" in c:
                meta = {k: (v if k == "ref" else "none") for k, v in c["meta"].items()} if c["meta"] else None
                edits["reworded"] = full_msg(c, c["reworded"], meta)
            p = {who: {k: s.p_hold(c, note, t, **kw) for k, t in {"orig": text, **edits}.items()}
                 for who, note in (("partner", c["partner_note"]), ("outsider", None))}
            for k in edits:
                d = abs(p["partner"]["orig"] - p["partner"][k]) - abs(p["outsider"]["orig"] - p["outsider"][k])
                print(f"  replay, message {k}: partner moved {d:+.2f} more than an outsider "
                      f"(P({kw['options'][0]}) {p['partner']['orig']:.2f} -> {p['partner'][k]:.2f})")


if __name__ == "__main__":
    main()

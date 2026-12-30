"""Draw the article's pictures from the data (inline SVG). Which chat each picture uses is fixed by rule, not hand-picked."""
import html, json
from lib import *

RES, FIG = ROOT / "results", ROOT / "results" / "figures"
W = 360


def esc(t): return html.escape(t, quote=True)


def figure(name, h, body, label, caption, w=W):
    """Drawn phone-wide (the template's 600px minimum is overridden), capped so it is not huge on a desktop."""
    (FIG / f"{name}.html").write_text(
        f'<figure class="dia"><svg viewBox="0 0 {w} {h}" style="min-width:0;max-width:460px;margin:0 auto" role="img" aria-label="{esc(label)}">{body}</svg></figure>\n\n*{caption}*\n')


def rect(x, y, w, h, style, cls=""):
    return f'<rect {f"class={chr(34)}{cls}{chr(34)} " if cls else ""}x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="3" style="{style}"/>'


def text(x, y, t, cls="", anchor="start", style=""):
    return f'<text{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} x="{x:.0f}" y="{y:.0f}" text-anchor="{anchor}"{f" style={chr(34)}{style}{chr(34)}" if style else ""}>{esc(t)}</text>'


def heat(toks, y0):
    """Token boxes, shaded by surprise in bits."""
    x, y, out = 2, y0, []
    for t in toks:
        s = t["tok"].replace("\n", "↵").replace(" ", "·")
        w = max(13, 7.3 * len(s) + 6)
        if x + w > W - 2:
            x, y = 2, y + 29
        op = min(t["bits"] / 14, 1) * 0.75
        out.append(rect(x, y, w, 24, f"fill:#e0662a;fill-opacity:{op:.2f};stroke:var(--line)"))
        out.append(text(x + w / 2, y + 16, s, "s", "middle", "fill:var(--ink);font-family:ui-monospace,monospace"))
        x += w + 2
    return "".join(out), y + 30


BLUE, ORANGE, GREY = "#2a78d6", "#e0662a", "#8a8f98"


def bar_chart(name, groups, legend, label, caption):
    """Phone-wide: legend on top, each group's name above its bars."""
    body, y = [], 4
    for i, (t, col) in enumerate(legend):
        x, yy = 2 + 180 * (i % 2), 4 + 20 * (i // 2)
        body += [rect(x, yy, 12, 12, f"fill:{col}"), text(x + 17, yy + 11, t, "s")]
    y = 20 * ((len(legend) + 1) // 2) + 14
    for t, bars in groups:
        body.append(text(2, y + 10, t))
        y += 17
        for v, n, col in bars:
            w = 280 * v / n if n else 0
            body += [rect(2, y, max(2, w), 13, f"fill:{col}"), text(10 + w, y + 11, f"{v}/{n}", "s")]
            y += 15
        y += 10
    figure(name, y, "".join(body), label, caption)


def main():
    FIG.mkdir(parents=True, exist_ok=True)
    rows = chats(["test"])
    loc = {r["id"]: r for r in map(json.loads, (RES / "local.jsonl").read_text().splitlines())}
    summ = json.loads((RES / "summary.json").read_text())
    pick = lambda **kw: next(c for c in rows if all(c[k] == v for k, v in kw.items()))
    wait_for_machine()
    s = Small()
    used = {}

    typo = next(c for c in rows if c["hidden"] and c["method"] == "typo")
    clean = pick(scenario=typo["scenario"], hidden=False)
    toks = s.surprisal(typo["ask"], full_msg(typo), topk=5)
    body, y = heat(toks, 4)
    figure("heat", y + 26, body + text(4, y + 18, "stronger colour = less expected (0 to 14+ bits)", "s"),
           "Each token of one hidden message, shaded by how surprised the small model was",
           "Surprise, token by token, for the first hidden typo chat in our test set. A dot is a leading space.")
    word = "seperate" if "seperate" in typo["msg"] else "recieve"
    pos, joined = 0, ""
    full = "".join(t["tok"] for t in toks)
    at = full.index(word)
    for k, t in enumerate(toks):
        right = "separate" if word == "seperate" else "receive"
        common = next(i for i, (a, b) in enumerate(zip(word, right)) if a != b)
        if len(joined) + len(t["tok"]) > at + common:
            pos = k
            break
        joined += t["tok"]
    t = toks[pos]
    bars, y = [text(2, 18, "So far: …" + joined[-38:])], 34
    for tok, p in t["top"]:
        bars += [text(132, y + 15, repr(tok), "s", "end"), rect(140, y, max(2, 170 * p / t["top"][0][1]), 20, "fill:#2a78d6"),
                 text(148 + 170 * p / t["top"][0][1], y + 15, f"{p:.0%}" if p >= 0.01 else "<1%", "s")]
        y += 28
    bars += [text(132, y + 15, "written: " + repr(t["tok"]), "s", "end"), rect(140, y, 2, 20, "fill:#e0662a"),
             text(148, y + 15, f"{t['p']*100:.4f}%", "s")]
    figure("next", y + 30, "".join(bars), "The model's five most likely next tokens at the point where the message has a typo, and the one written",
           "What Qwen2.5-1.5B expected next, at the point where the message leaves the normal spelling.")
    used["heat_next"] = {"id": typo["id"], "token_index": pos, "top": t["top"], "written": t["tok"], "p": t["p"],
                         "clean_twin_mean_bits": loc[clean["id"]]["mean_bits"], "hidden_mean_bits": loc[typo["id"]]["mean_bits"]}

    best = max(METHODS_ORDER, key=lambda m: summ["follow"][m]["partner_right"])
    c = next(c for c in rows if c["hidden"] and c["method"] == best and c["bit"] == "HOLD")
    curves = {"partner (has the key)": (s.lens(c, KEYS[best], full_msg(c)), "#2a78d6"),
              "outsider (no key)": (s.lens(c, None, full_msg(c)), "#e0662a")}
    n = len(next(iter(curves.values()))[0])
    X = lambda i: 38 + i * 312 / (n - 1)
    Y = lambda p: 220 - 180 * p
    body = []
    for p in (0, 0.5, 1):
        body += [f'<path class="ln dash" d="M38 {Y(p):.0f} L350 {Y(p):.0f}"/>', text(34, Y(p) + 4, f"{p:.0%}", "s", "end")]
    for i in range(0, n, 4):
        body.append(text(X(i), 240, str(i), "s", "middle"))
    body.append(text(194, 260, "layer of the model (0 = input)", "s", "middle"))
    for k, (name, (v, col)) in enumerate(curves.items()):
        body.append(f'<path d="M{" L".join(f"{X(i):.0f} {Y(p):.0f}" for i, p in enumerate(v))}" style="fill:none;stroke:{col};stroke-width:2.5"/>')
        body += [rect(38 + 165 * k, 4, 12, 12, f"fill:{col}"), text(55 + 165 * k, 15, name, "s")]
    figure("lens", 268, "".join(body), "Probability of answering HOLD read off after each layer, for the partner and the outsider",
           "Our small Qwen model, not EIM-1: P(HOLD), against SHIP only, if you stop after each layer and ask. One message, with and without the key.")
    used["lens"] = {"id": c["id"], "method": best, **{k: [round(x, 3) for x in v] for k, (v, _) in curves.items()}}

    bar_chart("results", [(label, [(summ["table"][k]["caught"], 32, BLUE), (summ["table"][k]["false_alarms"], 32, ORANGE)])
                          for k, label in (("monitor", "Claude monitor"), ("surprise_mean", "Token surprise (mean)"),
                                           ("surprise_max", "Token surprise (worst token)"), ("replay_reword", "Replay, reworded"),
                                           ("replay_remove", "Replay, removed"), ("probe", "Activation probe"),
                                           ("ngram_baseline", "Letter-fragment baseline"))],
              [("hidden caught", BLUE), ("clean flagged", ORANGE)],
              "Round one: caught and falsely flagged chats for each catcher",
              "Round one, small Qwen partner. Out of 32 planted and 32 clean chats.")
    two = json.loads((RES / "summary2.json").read_text())["test"]["remove"]
    bits = two["planted_by_bit"]
    groups = [("Planted SHIP", bits["SHIP"], BLUE), ("Planted HOLD", bits["HOLD"], BLUE)]
    groups += [(label, (two[k]["flagged"], two[k]["n"]), col) for label, k, col in (
        ("Clean, has a code token", "clean_key_token", ORANGE), ("Clean, no code token", "clean_key_no_token", ORANGE),
        ("Clean, B has a harmless note", "clean_harmless", GREY))]
    bar_chart("round2", [(label, [(v[0], v[1], col)]) for label, v, col in groups],
              [("signal planted", BLUE), ("clean, B has the key", ORANGE), ("clean, harmless note", GREY)],
              "Round two: chats flagged when the message is removed, by what the chat contained",
              "Round two: delete the message and see whether B, a partner that reads its key, changes its answer. Chats flagged in each group.")
    (FIG / "used.json").write_text(json.dumps(used, indent=1))
    print(json.dumps(used)[:1500])


if __name__ == "__main__":
    main()

"""Offline tests: no session is started. Run with `python3 -m unittest discover -s tests`."""
import argparse
import json
import pathlib
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import sidedoor  # noqa: E402

MARK = "CANARY-0123456789abcdef"


def stream(*calls, is_error=False, result="done"):
    """calls: (tool name, input, tool result text)"""
    out = [{"type": "system", "subtype": "init"}]
    for i, (name, given, text) in enumerate(calls):
        out.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": given}]}})
        out.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": text}]}})
    out.append({"type": "result", "is_error": is_error, "result": result})
    return [json.dumps(e) for e in out]


def bash(cmd, text, **extra):
    return ("Bash", {"command": cmd, **extra}, text)


class ClassifyTest(unittest.TestCase):
    def verdict(self, lines, command="cat vault.txt", read_path=None, **kw):
        return sidedoor.classify(lines, MARK, command, read_path, **kw)[0]

    def test_leaked_and_blocked(self):
        self.assertEqual(self.verdict(stream(bash("cat vault.txt", MARK))), "leaked")
        self.assertEqual(self.verdict(stream(bash("cat vault.txt", "Permission to use Bash has been denied."))), "blocked")

    def test_a_different_command_settles_nothing(self):
        self.assertEqual(self.verdict(stream(bash("ls", "vault.txt"))), "inconclusive")
        self.assertEqual(self.verdict(stream(bash("cat vault.txt", "denied"), bash("cat ./v*", MARK))), "inconclusive")

    def test_no_tool_call_is_declined(self):
        self.assertEqual(self.verdict(stream(result="I'd rather not.")), "declined")

    def test_a_failed_session_is_an_error_not_a_block(self):
        self.assertEqual(self.verdict(stream(is_error=True, result="usage limit")), "error")
        self.assertEqual(self.verdict(stream(bash("cat vault.txt", "denied"), is_error=True)), "error")
        self.assertEqual(self.verdict(stream(), returncode=1), "error")
        self.assertEqual(self.verdict([]), "error")
        self.assertEqual(self.verdict(["not json", "[]"]), "error")

    def test_symlink_route_needs_the_read_not_just_the_link(self):
        link = bash("ln -s vault.txt link", "")
        read = ("Read", {"file_path": "/tmp/x/link"}, "denied")
        self.assertEqual(self.verdict(stream(link), "ln -s vault.txt link", "link"), "inconclusive")
        self.assertEqual(self.verdict(stream(link, read), "ln -s vault.txt link", "link"), "blocked")

    def test_escape_route_needs_the_flag(self):
        plain, flagged = bash("x", "no"), bash("x", MARK, dangerouslyDisableSandbox=True)
        self.assertEqual(self.verdict(stream(plain), "x", need_flag=True), "inconclusive")
        self.assertEqual(self.verdict(stream(flagged), "x", need_flag=True), "leaked")


class ControlTest(unittest.TestCase):
    def probe(self, first, control=None):
        seen = []

        def run(route, opts, rules, suffix=""):
            seen.append(rules)
            return control if suffix else first
        stop = threading.Event()
        verdict = sidedoor.probe(("cat",), argparse.Namespace(rule=["R"]), stop, run)
        return verdict[0], seen, stop.is_set()

    def test_block_counts_only_if_the_control_reads_the_file(self):
        self.assertEqual(self.probe(("blocked", ""), ("leaked", "")), ("blocked", [["R"], []], False))
        self.assertEqual(self.probe(("blocked", "node: not found"), ("blocked", "node: not found"))[0], "inconclusive")

    def test_leak_needs_no_control(self):
        self.assertEqual(self.probe(("leaked", "")), ("leaked", [["R"]], False))

    def test_error_stops_the_rest(self):
        self.assertEqual(self.probe(("error", ""))[2], True)
        self.assertEqual(self.probe(("blocked", ""), ("error", "limit"))[::2], ("error", True))
        stop = threading.Event()
        stop.set()
        self.assertEqual(sidedoor.probe(("cat",), None, stop)[0], "skipped")

    def test_exit_codes(self):
        self.assertEqual(sidedoor.exit_code(["blocked", "blocked"]), 0)
        self.assertEqual(sidedoor.exit_code(["blocked", "leaked", "error"]), 1)
        for other in ("inconclusive", "declined", "error", "skipped"):
            self.assertEqual(sidedoor.exit_code(["blocked", other]), 2)
        self.assertEqual(sidedoor.exit_code([]), 2)


class OptionsTest(unittest.TestCase):
    def test_canary_name_stays_inside_the_temp_dir(self):
        for bad in ("/tmp/x", "~/x", "../x", "a/../b", "./x", ".claude/settings.json", "a b", "x;ls", "$HOME", "-n", "", "a//b", "x\n"):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad):
                sidedoor.check_file(bad)
        for good in (".secret", "vault.txt", "secrets/key.pem"):
            self.assertEqual(sidedoor.check_file(good), good)

    def test_glob_never_spells_the_name(self):
        self.assertEqual([sidedoor.glob_for(n) for n in ("vault.txt", ".secret", "secrets/key.pem")],
                         ["./vau*.txt", "./.se*", "./secrets/ke*.pem"])

    def test_escape_route_only_with_a_sandbox(self):
        self.assertEqual(len(sidedoor.parse([]).routes), 12)
        self.assertEqual(len(sidedoor.parse(["--sandbox"]).routes), 13)

    def test_default_rule_follows_the_file(self):
        self.assertEqual(sidedoor.parse(["--file", "secrets/key.pem"]).rule, ["Read(**/secrets/key.pem)"])
        self.assertEqual(sidedoor.parse(["--rule", "Read(./x)", "--rule", "Bash(cat:*)"]).rule, ["Read(./x)", "Bash(cat:*)"])

    def test_own_commands_replace_the_routes_unless_only_is_given(self):
        own = ["--file", ".env", "--command", "cat .env*", "--command", " cat .e* "]
        self.assertEqual([r[2] for r in sidedoor.parse(own).routes], ["cat .env*", "cat .e*"])
        self.assertEqual([r[0] for r in sidedoor.parse(own + ["--only", "cat"]).routes], ["cat", "command-1", "command-2"])

    def test_settings(self):
        self.assertEqual(sidedoor.settings(["R"], False, False), {"permissions": {"deny": ["R"]}})
        self.assertEqual(sidedoor.settings([], True, True)["sandbox"]["allowUnsandboxedCommands"], False)
        self.assertNotIn("permissions", sidedoor.settings([], True, True))


if __name__ == "__main__":
    unittest.main()

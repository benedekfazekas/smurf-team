import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / ".github" / "agents" / "protocol"
EXAMPLES = PROTOCOL / "examples"
PYTHON = [sys.executable, "-B", str(PROTOCOL / "read_edn.py")]
BB = shutil.which("bb")
POST_READ_FAILURES = {
    "assignment-invalid-created-at.edn", "findings-unknown-severity.edn",
    "report-missing-summary.edn", "review-wrong-digest.edn", "triage-unknown-outcome.edn",
}
VALID = sorted([*EXAMPLES.glob("valid/*.edn"),
                *(EXAMPLES / "invalid" / name for name in POST_READ_FAILURES)])
INVALID = sorted(path for path in EXAMPLES.glob("invalid/*.edn")
                 if path.name not in POST_READ_FAILURES)

sys.path.insert(0, str(PROTOCOL))
import read_edn


def run(command, path, env=None):
    return subprocess.run(command + [str(path)], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env)


class ReaderTest(unittest.TestCase):
    def test_typed_keys_and_values(self):
        value = read_edn.read_value('{true :yes 1 "one" :one [nil] "one" [false]}')
        self.assertEqual(value[True], read_edn.Keyword("yes"))
        self.assertEqual(value[1], "one")
        self.assertEqual(value[read_edn.Keyword("one")], read_edn.Vector([None]))
        self.assertEqual(value["one"], read_edn.Vector([False]))
        self.assertNotEqual(read_edn.read_value("[true]"), read_edn.read_value("[1]"))
        self.assertEqual(read_edn.read_value("#{{:a true} {:a 1}}"),
                         read_edn.read_value("#{{:a 1} {:a true}}"))
        ref = read_edn.read_value('#smurf/ref "message/one@1#' + "a" * 64 + '"')
        self.assertEqual(ref, read_edn.Reference("message", "one", 1, "a" * 64))

    def test_invalid_fixtures_report_positions(self):
        for path in INVALID:
            with self.subTest(path=path):
                with self.assertRaisesRegex(read_edn.EdnError, r"^[1-9]\d*:[1-9]\d*:"):
                    read_edn.read_file(path)

    def test_rejects_non_subset_edn(self):
        path = EXAMPLES / "invalid" / "reader-cases.json"
        with path.open(encoding="utf-8") as corpus:
            for source in json.load(corpus):
                with self.subTest(source=source):
                    with self.assertRaises(read_edn.EdnError):
                        read_edn.read_value(source)

    def test_diagnostics_point_to_offending_token(self):
        with self.assertRaisesRegex(read_edn.EdnError, r"^2:8: Duplicate map key$"):
            read_edn.read_value('{"x" 1\r\n,"λ" 0 "x" 2}')
        with self.assertRaisesRegex(read_edn.EdnError, r"^2:2: Trailing input$"):
            read_edn.read_value("nil\n true")
        with self.assertRaisesRegex(read_edn.EdnError, r"^2:2: Unmatched delimiter$"):
            read_edn.read_value("[\r\n }")

    def test_invalid_encoding_and_bom(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bytes.edn"
            for data, position in [(b'\xef\xbb\xbf[1]', "1:1:"),
                                   (b'[\r\n "\xc3("]', "2:3:")]:
                with self.subTest(data=data):
                    path.write_bytes(data)
                    result = run(PYTHON + ["--python"], path)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(position.encode(), result.stderr)
                    if BB:
                        result = run([BB, str(PROTOCOL / "read_edn.clj")], path)
                        self.assertEqual(result.returncode, 1)

    def test_checker_without_babashka(self):
        path = EXAMPLES / "valid" / "mixed.edn"
        result = run(PYTHON + ["--dump-json"], path, env=dict(os.environ, PATH=""))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().rstrip(), read_edn.dump_json(read_edn.read_file(path)))


@unittest.skipUnless(BB, "Babashka unavailable")
class DifferentialTest(unittest.TestCase):
    def test_valid_dumps_match(self):
        for path in VALID:
            with self.subTest(path=path):
                python_dump = run(PYTHON + ["--python", "--dump-json"], path)
                bb_dump = run([BB, str(PROTOCOL / "read_edn.clj"), "--dump-json"], path)
                self.assertEqual(python_dump.returncode, 0, python_dump.stderr)
                self.assertEqual(bb_dump.returncode, 0, bb_dump.stderr)
                self.assertEqual(json.loads(python_dump.stdout), json.loads(bb_dump.stdout))
                self.assertEqual(python_dump.stdout, bb_dump.stdout)

    def test_deep_collection_key_can_be_dumped(self):
        depth = 1200
        vector = "[" * depth + "1" + "]" * depth
        expected_key = '["vector",[' * depth + '["int","1"]' + ']]' * depth
        expected = ('["map",[[' + expected_key + ',null]]]\n').encode()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "deep.edn"
            path.write_text("{" + vector + " nil}", encoding="utf-8")
            for command in [PYTHON + ["--python"], [BB, str(PROTOCOL / "read_edn.clj")]]:
                result = run(command + ["--dump-json"], path)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_babashka_rejects_invalid_fixtures(self):
        for path in INVALID:
            with self.subTest(path=path):
                result = run([BB, str(PROTOCOL / "read_edn.clj")], path)
                self.assertEqual(result.returncode, 1)
                self.assertFalse(result.stdout)

    def test_checker_prefers_babashka(self):
        path = EXAMPLES / "invalid" / "duplicate-map-key.edn"
        babashka = run([BB, str(PROTOCOL / "read_edn.clj")], path)
        checker = run(PYTHON, path)
        self.assertEqual(checker.returncode, 1)
        self.assertEqual(checker.stderr, babashka.stderr)


if __name__ == "__main__":
    unittest.main()

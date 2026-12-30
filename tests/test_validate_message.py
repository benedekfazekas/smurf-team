import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PROTOCOL = Path(__file__).resolve().parents[1] / ".github" / "agents" / "protocol"
EXAMPLES = PROTOCOL / "examples"
CHECKER = [sys.executable, "-B", str(PROTOCOL / "validate_message.py")]
REPLY = '#smurf/ref "message/earlier@1#' + "a" * 64 + '"'
ARTIFACT = '#smurf/ref "artifact/source@2#' + "b" * 64 + '"'
BB = shutil.which("bb")


def message(kind, body, **envelope):
    fields = {
        "id": '"example"',
        "run": '"run-one"',
        "created-at": '"2024-02-29T23:59:59.999Z"',
        "type": ":" + kind,
        "from": '"author"',
        "to": '#{"recipient"}',
        "in-reply-to": "nil",
        "refs": "#{}",
        "body": body,
    }
    fields.update(envelope)
    return "{" + " ".join(f":{key} {value}" for key, value in fields.items() if value is not None) + "}"


def run(command, path, env=None):
    return subprocess.run(command + [str(path)], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env)


class MessageSchemaTest(unittest.TestCase):
    def check_file(self, path, expected_path=None, *, valid=False, reason=None):
        commands = [CHECKER + ["--python"]]
        if BB:
            commands.append([BB, "--classpath", str(PROTOCOL), str(PROTOCOL / "validate_message.clj")])
        diagnostics = []
        for command in commands:
            result = run(command, path)
            self.assertEqual(result.returncode, 0 if valid else 1, result.stderr)
            self.assertFalse(result.stdout)
            if valid:
                self.assertFalse(result.stderr)
            elif expected_path is not None:
                self.assertTrue(result.stderr.startswith(f"{path}:{expected_path}: ".encode()),
                                result.stderr)
                diagnostics.append(result.stderr)
            else:
                self.assertRegex(result.stderr, rb":[1-9][0-9]*:[1-9][0-9]*:")
            if reason:
                self.assertIn(reason.encode(), result.stderr)
        if len(diagnostics) == 2:
            self.assertEqual(*diagnostics)

    def check_sources(self, cases):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "message.edn"
            for source, expected_path, *reason in cases:
                with self.subTest(source=source):
                    path.write_text(source, encoding="utf-8")
                    self.check_file(path, expected_path, valid=expected_path is None,
                                    reason=reason[0] if reason else None)

    def test_examples(self):
        for file in ("assignment.edn", "report.edn", "review.edn", "findings.edn", "triage.edn"):
            with self.subTest(file=file):
                self.check_file(EXAMPLES / "valid" / file, valid=True)
        for file, location in [
            ("assignment-comment.edn", None),
            ("assignment-invalid-created-at.edn", "[:created-at]"),
            ("report-missing-summary.edn", "[:body :summary]"),
            ("findings-unknown-severity.edn", "[:body :findings 0 :severity]"),
            ("triage-unknown-outcome.edn", "[:body :decisions 0 :outcome]"),
        ]:
            with self.subTest(file=file):
                self.check_file(EXAMPLES / "invalid" / file, location)
        # A reference with a wrong digest is still well formed.
        self.check_file(EXAMPLES / "invalid" / "review-wrong-digest.edn", valid=True)

    def test_body_schemas(self):
        self.check_sources([
            (message("assignment", '{:summary "Build." :acceptance [:all]}'), "[:body :acceptance]"),
            (message("review-assignment", '{:summary "Review." :target "report"}'), "[:body :target]"),
            (message("rework", '{:summary "Fix." :items [{:finding "case" :summary "Lowercase it."}]}',
                     **{"in-reply-to": REPLY}), None),
            (message("rework", '{:summary "Fix." :items []}'), "[:body :items]"),
            (message("blocker", '{:summary "Source unavailable."}'), None),
            (message("blocker", '{:summary "Source unavailable." :evidence [:missing]}'), "[:body :evidence]"),
            (message("clarification", '{:kind :question :summary "Which file?"}'), None),
            (message("clarification", '{:kind :answer :summary "The first."}', **{"in-reply-to": REPLY}), None),
            (message("clarification", '{:kind :answer :summary "The first."}'), "[:in-reply-to]"),
            (message("plan-revision", '{:plan "build" :revision 1 :content "Plan." :supersedes nil}'), None),
            (message("plan-revision", '{:plan "build" :revision 2 :content ' + ARTIFACT
                     + ' :supersedes ' + REPLY + '}'), None),
            (message("plan-revision", '{:plan "build" :revision 2 :content "Plan." :supersedes nil}'),
             "[:body :supersedes]"),
            (message("plan-revision", '{:plan "build" :revision 1 :content "Plan." :supersedes ' + REPLY + '}'),
             "[:body :supersedes]"),
        ])

    def test_requirements_approval_and_pins(self):
        approval = '#smurf/ref "artifact/approval@1#' + "c" * 64 + '"'
        plan = '{:plan "build" :revision 1 :content "Plan." :supersedes nil'
        self.check_sources([
            (message("requirements-approval", f"{{:brief {ARTIFACT} :evidence {approval}}}"), None),
            (message("requirements-approval", f"{{:brief {ARTIFACT}}}"), "[:body :evidence]"),
            (message("requirements-approval", f"{{:brief {REPLY} :evidence {approval}}}"), "[:body :brief]"),
            (message("assignment", f'{{:summary "Plan." :requirements {REPLY}}}'), None),
            (message("assignment", f'{{:summary "Plan." :requirements {ARTIFACT}}}'), "[:body :requirements]"),
            (message("plan-revision", plan + f" :requirements {REPLY}}}"), None),
        ])

    def test_envelope_and_local_constraints(self):
        finding = '{:id "case" :severity :major :summary "Case." :evidence "Mismatch."}'
        self.check_sources([
            (REPLY, "[]"),
            (message("assignment", REPLY), "[:body]"),
            (message("assignment", '{:summary "Build."}', id=None), "[:id]"),
            (message("assignment", '{:summary "Build."}', id=":example"), "[:id]"),
            (message("assignment", '{:summary "Build."}', to="[]"), "[:to]"),
            (message("assignment", '{:summary "Build."}', to="#{}"), "[:to]"),
            (message("assignment", '{:summary "Build."}', extra="true"), "[:extra]"),
            (message("assignment", '{:summary "Build."}', **{"in-reply-to": ARTIFACT}), "[:in-reply-to]"),
            (message("assignment", '{:summary "Build."}', **{"created-at": '"0000-01-01T00:00:00.000Z"'}),
             "[:created-at]"),
            (message("other", '{}'), "[:type]", "Unknown message type"),
            (message("project/check-report", '{}'), "[:type]", "Unsupported extension message type"),
            (message("assignment", '{:summary "Build." :sections ["Output"]}'), "[:body :plan]"),
            (message("assignment", '{:summary "Build." :sections ["Output"] :plan ' + REPLY + '}'), None),
            (message("findings", '{:summary "Review." :verdict :changes-requested :findings ['
                     + finding + ' ' + finding + ']}', **{"in-reply-to": REPLY}), "[:body :findings 1 :id]"),
            (message("report", '{:summary "Done." :outcome :completed :artifacts #{}}'), "[:in-reply-to]"),
            (message("blocker", '{:summary "Blocked." :extra true}'), "[:body :extra]"),
        ])

    def test_nested_rule_shape_only(self):
        cases = [
            ('[:all [:check-passed "unit-tests"] [:all [:file-unchanged "src/a"] [:absent "old"]]]', None),
            ('[:all [:all [:check-passed :unit-tests]]]', "[:body :acceptance 1 1 1]"),
            ('[:all [:absent "src/../file"]]', "[:body :acceptance 1 1]"),
            ('[:file-unchanged "src/"]', "[:body :acceptance 1]"),
            ('[:absent "one" "two"]', "[:body :acceptance]"),
            ('[:all [:unknown "one"]]', "[:body :acceptance 1 0]"),
            ('#{"file"}', "[:body :acceptance]"),
        ]
        self.check_sources([
            (message("assignment", '{:summary "Build." :acceptance ' + rule + '}'), path)
            for rule, path in cases
        ])

    def test_entry_point_selects_backend_and_falls_back(self):
        example = EXAMPLES / "invalid" / "findings-unknown-severity.edn"
        fallback = run(CHECKER, example, env=dict(os.environ, PATH=""))
        forced = run(CHECKER + ["--python"], example)
        self.assertEqual(fallback.returncode, 1)
        self.assertEqual(fallback.stderr, forced.stderr)
        if BB:
            example = EXAMPLES / "invalid" / "duplicate-map-key.edn"
            result = run(CHECKER, example)
            babashka = run([BB, "--classpath", str(PROTOCOL), str(PROTOCOL / "validate_message.clj")], example)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, babashka.stderr)

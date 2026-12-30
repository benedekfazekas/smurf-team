from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_validate_message import PROTOCOL, message


HANDOFF = [sys.executable, "-B", str(PROTOCOL / "handoff.py")]


class HandoffTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.run_dir = Path(root.name) / "run-one"
        self.run_dir.mkdir()
        self.draft = self.run_dir / "draft"

    def command(self, action, *args, error=None, exit_code=1):
        result = subprocess.run(
            HANDOFF + [action, str(self.run_dir)] + [str(arg) for arg in args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(result.returncode, exit_code if error else 0, result.stderr)
        if error:
            self.assertIn(error, result.stderr)
            self.assertFalse(result.stdout)
        return result.stdout.strip()

    def seal(self, source, *args, error=None):
        self.draft.write_bytes(source.encode("utf-8") if isinstance(source, str) else source)
        return self.command("seal", self.draft, *args, error=error)

    def forward(self, ref, author, recipient, *args, **kwargs):
        return self.command("forward", ref, "--by", "brainy-smurf",
                            "--from", author, "--to", recipient, *args, **kwargs)

    def authored(self, object_id, author, recipient, kind, body, reply="nil", refs="#{}"):
        return message(kind, body, id=f'"{object_id}"', to=f'#{{"{recipient}"}}',
                       **{"from": f'"{author}"', "in-reply-to": reply, "refs": refs})

    def test_brainy_forwards_specialists_references_without_rewriting(self):
        prompt = self.seal(b"Update the greeting.\r\n", "--artifact", "request")
        self.seal(self.authored("route", "brainy-smurf", "architect-smurf", "assignment",
                                '{:summary "Plan and brief Handy."}', refs=f"#{{{prompt}}}"))
        assignment = self.seal(self.authored(
            "build", "architect-smurf", "handy-smurf", "assignment",
            '{:summary "Update the greeting and ask Grouchy to review it."}', refs=f"#{{{prompt}}}",
        ))
        self.assertEqual(self.forward(assignment, "architect-smurf", "handy-smurf"), assignment)
        self.command("verify", assignment, "--to", "handy-smurf", "--from", "architect-smurf")
        candidate = self.seal(b"Hello!\n", "--artifact", "candidate")
        report = self.seal(self.authored(
            "report", "handy-smurf", "architect-smurf", "report",
            '{:summary "Done." :outcome :completed :artifacts #{' + candidate + "}}",
            reply=assignment,
        ))
        review_body = '{:summary "Review the greeting." :target ' + candidate + "}"
        review_source = self.authored(
            "review", "handy-smurf", "grouchy-smurf", "review-assignment",
            review_body, reply=report,
        ) + "\r\n"
        review = self.seal(review_source)
        delivered = self.forward(review, "handy-smurf", "grouchy-smurf", "--reply-to", report)
        self.assertEqual(delivered, review)
        path = Path(self.command("verify", delivered, "--to", "grouchy-smurf", "--from",
                                 "handy-smurf", "--reply-to", report))
        self.assertEqual(path.read_bytes(), review_source.encode("utf-8"))
        findings = self.seal(self.authored(
            "findings", "grouchy-smurf", "architect-smurf", "findings",
            '{:summary "Looks good." :verdict :approved :findings []}', reply=review,
        ))
        messages_dir = self.run_dir / "messages"
        sealed = {path.name: path.read_bytes() for path in messages_dir.iterdir()}
        for ref, author, reply in ((report, "handy-smurf", assignment),
                                   (findings, "grouchy-smurf", review)):
            self.assertEqual(self.forward(ref, author, "architect-smurf", "--reply-to", reply),
                             ref)
        self.assertEqual({path.name: path.read_bytes() for path in messages_dir.iterdir()}, sealed)

        # A dependency of the assignment changes, not the findings or its direct reply link.
        (self.run_dir / "artifacts" / "request@1").write_bytes(b"Update the greeting.\n")
        self.forward(findings, "grouchy-smurf", "architect-smurf", error="digest mismatch")

    def test_forward_rejects_wrong_relay_author_address_and_reply(self):
        assignment = self.seal(self.authored(
            "build", "architect-smurf", "handy-smurf", "assignment", '{:summary "Build."}',
        ))
        self.command("forward", assignment, "--by", "grouchy-smurf",
                     "--from", "architect-smurf", "--to", "handy-smurf",
                     error="invalid choice", exit_code=2)
        self.forward(assignment, "brainy-smurf", "handy-smurf", error=":from")
        self.forward(assignment, "architect-smurf", "brainy-smurf", error=":to")
        self.forward(assignment, "architect-smurf", "handy-smurf", "--reply-to", assignment,
                     error=":in-reply-to")

    def test_requirements_intake_pins_brief_and_approval_evidence(self):
        def route(object_id, body):
            return self.authored(object_id, "brainy-smurf", "architect-smurf", "assignment", body)

        no_discovery = self.seal(route("clear", '{:summary "Plan from the request."}'))
        self.command("verify", no_discovery, "--to", "architect-smurf")
        self.seal(route("wrong-type", f'{{:summary "Plan." :requirements {no_discovery}}}'),
                  error=":requirements must reference a :requirements-approval")

        brief = self.seal(b"REQ-001: Show the greeting.\n", "--artifact", "brief")
        evidence = self.seal(f"Human: I approve {brief}.", "--artifact", "approval")
        approval = self.seal(self.authored(
            "approved", "brainy-smurf", "architect-smurf", "requirements-approval",
            f"{{:brief {brief} :evidence {evidence}}}",
        ))
        assignment = self.seal(route("plan", f'{{:summary "Plan." :requirements {approval}}}'))
        plan = self.seal(self.authored(
            "revision", "architect-smurf", "brainy-smurf", "plan-revision",
            f'{{:plan "build" :revision 1 :content "Plan." :supersedes nil :requirements {approval}}}',
            reply=assignment,
        ))
        self.command("verify", assignment, "--to", "architect-smurf", "--from", "brainy-smurf")
        self.command("verify", plan, "--to", "brainy-smurf", "--from", "architect-smurf")

        self.seal("Unapproved edits.", "--artifact", "brief", "--revision", "2")
        self.command("verify", plan, "--to", "brainy-smurf")
        evidence_path = self.run_dir / "artifacts" / "approval@1"
        evidence_bytes = evidence_path.read_bytes()
        evidence_path.unlink()
        self.command("verify", assignment, "--to", "architect-smurf", error="missing run object")
        evidence_path.write_bytes(evidence_bytes)
        (self.run_dir / "artifacts" / "brief@1").write_bytes(b"Changed after approval.")
        self.command("verify", plan, "--to", "brainy-smurf", error="digest mismatch")

    def test_architect_direct_delegation_checks_address_and_reply(self):
        assignment = self.seal(self.authored(
            "small-build", "architect-smurf", "handy-smurf", "assignment", '{:summary "Build."}',
        ))
        other = self.seal(self.authored(
            "other-build", "architect-smurf", "handy-smurf", "assignment", '{:summary "Other."}',
        ))
        report = self.seal(self.authored(
            "reply", "handy-smurf", "architect-smurf", "report",
            '{:summary "Done." :outcome :completed :artifacts #{}}', reply=assignment,
        ))
        self.command("verify", report, "--to", "architect-smurf", "--from", "handy-smurf",
                     "--reply-to", assignment)
        self.command("verify", report, "--to", "brainy-smurf", error=":to")
        self.command("verify", report, "--to", "architect-smurf", "--from", "grouchy-smurf",
                     error=":from")
        self.command("verify", report, "--to", "architect-smurf", "--reply-to", other,
                     error=":in-reply-to")

    def test_seal_rejects_overwrite_invalid_message_and_missing_source(self):
        original = message("assignment", '{:summary "Original."}')
        self.seal(original)
        self.seal(message("assignment", '{:summary "Replacement."}'), error="File exists")
        self.assertEqual((self.run_dir / "messages" / "example.edn").read_bytes(),
                         original.encode("utf-8"))
        self.seal(message("assignment", '{}', id='"invalid"'), error="Missing required key")
        self.seal(message("assignment", '{:summary "Other run."}', run='"other-run"'),
                  error=":run")
        missing = '#smurf/ref "artifact/source@2#' + "a" * 64 + '"'
        self.seal(message("assignment", '{:summary "Missing source."}', id='"missing"',
                          refs=f"#{{{missing}}}"), error="missing run object")
        self.assertEqual(list((self.run_dir / "messages").iterdir()),
                         [self.run_dir / "messages" / "example.edn"])

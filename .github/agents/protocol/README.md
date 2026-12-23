# Smurf Team message protocol v1

This protocol is opt-in for agent-orchestrated sessions, whether Brainy or a script
routes the messages. Human-orchestrated sessions are unchanged. The entire message
is EDN, including its body. The protocol defines handoffs, not a workflow engine.

## EDN subset

- Input is UTF-8 without a BOM and contains exactly one value. A message's value
  must be a map. Outside strings, space, tab, LF, CR and comma are separators.
  Brackets, braces, double quotes and separators delimit tokens. A token must
  match in full; for example, `1M` is not the integer `1` followed by another value.
- Integers have the spelling `0` or `-?[1-9][0-9]*` and fit in a signed 64-bit
  integer. No floats, exponent notation, leading zeros, leading plus or suffixes.
- Strings use double quotes and allow `\"`, `\\`, `\n`, `\r`, `\t`, `\b` and `\f`.
  Write other Unicode characters directly; no `\u` or octal escapes. Literal
  characters U+0000 through U+001F are not allowed in strings.
- Keywords start with `:` and have one or two slash-separated segments. Each
  segment matches `[a-z][a-z0-9-]*`. Keywords and strings are distinct.
- Vectors (`[...]`), maps (`{...}`), sets (`#{...}`), `true`, `false` and `nil`
  are allowed. A map contains key/value pairs. Duplicate map keys and set
  members are invalid. Equality is type-sensitive and structural: vectors
  compare in order, sets and maps without order, strings by decoded code
  points without normalization, and references by kind, ID, revision and hash.
- The only tag is `#smurf/ref`, followed by at least one separator and a string
  as specified below. Tags are data, not executable forms. All other tags and
  reader forms are invalid, including `#_`, comments (`;`), symbols, lists,
  character literals and metadata. No trailing second value.

## Envelope and references

All nine keys are required, and no other envelope keys are allowed.

| Key | Value |
|---|---|
| `:id` | Message ID, unique within its run |
| `:run` | Run ID |
| `:created-at` | UTC creation timestamp as an EDN string |
| `:type` | Core or registered extension message type |
| `:from` | Author ID |
| `:to` | Nonempty set of recipient IDs |
| `:in-reply-to` | Exact `message` reference to the handoff being answered, or `nil` for a new handoff |
| `:refs` | Set of additional exact source and evidence references; may be empty |
| `:body` | Authored map conforming to the schema for `:type` |

`:created-at` uses the fixed RFC 3339 format `YYYY-MM-DDTHH:MM:SS.sssZ`,
for example `"2026-01-01T12:00:00.000Z"`. Require ASCII digits, a valid
Gregorian date and time, a year from `0001` through `9999`, and exactly
three fractional digits. Only uppercase `T` and `Z` are accepted; numeric
offsets and leap seconds are not supported. The message writer sets the
timestamp from its runtime clock when it first writes the immutable message.
Relays preserve it; delivery timestamps are transport metadata. Creation
time is for diagnostics, not causality or workflow ordering.

IDs are strings matching `[a-z][a-z0-9-]*`. IDs for findings are stable within
a run and are reused when discussing the same finding across review rounds;
a question or decision can be cited by its containing message and, for a
triage decision, the finding ID.

A reference has the form `#smurf/ref "kind/id@revision#sha256"`. The kind is
exactly `message` or `artifact` and is required. The revision is a positive
integer in the format above, and the digest is exactly 64 lowercase hex
digits. It names immutable bytes in the current run. Message and artifact
IDs are in separate namespaces: both may use the same ID. Message references
use the target message's `:id` and revision `1`, including references to
`:plan-revision` messages. Artifact references may use other revisions.

Resolve by run, kind, ID and revision, with no fallback to the other kind.
Then check the SHA-256 digest of the target's raw bytes, including any final
newline, never a parsed or reformatted value. This checks byte integrity,
not authorship. The resolver's storage layout is not part of the wire format.

Preserve the original human prompt as an exact source artifact; record later
clarifications separately. Include small authored content inline and pin
larger sources by reference. `:in-reply-to`, `:refs`, and typed references in
the body collectively identify the message's dependencies. A relay forwards
the authored file unchanged. It can forward separately authored evidence or
add transport metadata outside that file, but cannot rewrite its recipients,
source list, or instructions. Supporting evidence alone cannot change scope.
Recipients check the sources and proceed without an acknowledgement step
unless blocked. A missing source, invalid reference, or unresolved conflict
blocks the affected handoff.

## Core message bodies

All listed fields are required unless marked optional. Unlisted keys are
invalid in core bodies and nested records. Prose fields are strings. A
vector named in the table may be empty unless marked nonempty.

| `:type` | Body |
|---|---|
| `:assignment` | `:summary`; optional `:acceptance` (rule), `:plan` (`message` reference to the approved `:plan-revision`), and `:sections` (nonempty vector of exact section names, only with `:plan`). |
| `:report` | `:summary`, `:outcome` (`:completed`, `:partial`, or `:blocked`), `:artifacts` (set of `artifact` references to outputs). |
| `:review-assignment` | `:summary`, `:target` (exact reference to what is reviewed, either kind); optional `:acceptance` (rule), `:plan` and `:sections` as in `:assignment`. |
| `:findings` | `:summary`, `:verdict` (`:approved`, `:changes-requested`, or `:inconclusive`), `:findings` (vector of finding records, defined below); optional `:limitations` (vector of strings). |
| `:triage` | `:summary`, `:decisions` (vector of `{:finding id :outcome outcome :rationale string}` where the outcome is `:accept`, `:reject`, or `:escalate`). |
| `:rework` | Same fields as `:assignment`, plus `:items` (nonempty vector of `{:finding id :summary string}` with the action to take). |
| `:blocker` | `:summary`; optional `:evidence` (string). Use prose to identify an unavailable reference rather than declaring it a dependency. |
| `:clarification` | `:kind` (`:question` or `:answer`), `:summary` (the question or answer verbatim); an answer replies to the exact question. |
| `:plan-revision` | `:plan` (stable logical plan ID), `:revision` (positive integer, starting at `1`), `:content` (plan text or an `artifact` reference), `:supersedes` (`nil` for revision `1`, otherwise a `message` reference to the previous revision of the same plan). |

A finding record requires `:id`, `:severity` (`:blocker`, `:major`, `:minor`,
or `:nit`), `:summary`, and `:evidence`. It may include `:suggested-fix`
(string). A suggested fix is advice for triage, not a rework assignment.

Reports reply to the assignment or rework they answer; findings reply to their
review assignment; triage replies to the relevant findings; rework based on
triage replies to that triage. A review assignment can start a standalone
review or refer to the report it is reviewing. IDs must not repeat within
`:findings`, `:decisions`, or `:items`. A triage decision must name a finding
in the replied-to message. Rework based on triage carries decided actions,
not the raw findings. Cross-message checks are distinct from body shape
validation.

A `:plan-revision` records lineage, not approval. Merely sending a successor
does not authorize it or change what existing assignments pin. Approval
authority and transition rules belong to the workflow policy, not the EDN
reader or message schemas.

## Acceptance rules

Rules are data, not code. For example:

```edn
[:all [:check-passed "unit-tests"]
      [:file-unchanged "README.md"]
      [:absent "legacy-greeting.txt"]]
```

These are the v1 forms:

| Form | Passes when |
|---|---|
| `[:all rule ...]` | Every child passes. At least one child is required. Any failure makes the result fail; otherwise, any blocked child makes it blocked. |
| `[:check-passed "check-id"]` | A completed result for that check passed on the candidate snapshot for this handoff. A completed failing result fails the rule. |
| `[:file-unchanged "path"]` | The path identifies a regular file in both the baseline and the candidate, and their raw contents match. A known missing or non-regular file in either snapshot, or differing contents, fails the rule. |
| `[:absent "path"]` | Evidence confirms the path is absent from the candidate snapshot. A known entry of any kind at the path fails the rule. |

Check IDs use the ID syntax above. Paths are nonempty repository-relative
strings using `/`, with no empty, `.` or `..` segments, backslashes, or NULs.
Path rules inspect snapshot entries, not the live filesystem or symlink
targets. The workflow supplies evaluation inputs: the candidate reference,
the baseline reference when required, and evidence bound to those exact
snapshots. Do not infer their roles from an unordered `:refs` set. A rule
consumes evidence; it does not run commands. Missing, stale, inconclusive,
or conflicting evidence blocks the predicate; omission from a partial file
list is not proof of absence. An unknown operator, wrong arity, or wrong
operand type is an invalid rule, not an unevaluated pass. A mechanical
result is not a semantic review.

## Workflow extensions

Core schemas do not prescribe a run's start, end, roles, review cadence, or
required gates. Workflows compose these handoffs and can add types by
registering namespaced keywords (for example `:project-v1/check-report`) with
their payload schemas. A checker without the extension schema can still read
the EDN and envelope, but must report the body as unsupported, not valid.
Incompatible extension schema revisions use a new keyword. Registration and
workflow selection are outside this wire format.

A workflow may stop after a report and mechanical checks, or continue through
review, triage and rework. Who runs checks, who approves a plan, and which
gates apply are policy. A structurally valid stream by itself does not prove
workflow completion. The fixtures below show one review workflow, not a
mandatory sequence.

## Examples

[`examples/valid/`](examples/valid/) contains one complete review loop:
assignment, report, review assignment, findings, and triage. Message IDs
resolve to the EDN files named by those IDs. `artifact/request` resolves to
`request.txt`, and `artifact/report` resolves to `candidate.txt`. The review
replies to `message/report` (`report.edn`) but targets `artifact/report`, so
the same ID resolves to two distinct objects. All fixture objects are
revision `1`. For this example the candidate is a complete one-file snapshot:
its bytes are the contents of `greeting.txt`, and it has no other entries.
The absence rule passes, but the reviewer finds a semantic defect in the
greeting. A simpler workflow could stop after the report and mechanical
checks; the wire format does not require the remaining messages.

[`examples/invalid/`](examples/invalid/) contains independent replacements for
the indicated valid message, not a second run. Validate each at the listed
layer using the valid directory as the source of dependencies:

| Fixture | Rejection |
|---|---|
| `assignment-comment.edn` | Reader: forbidden comment |
| `assignment-invalid-created-at.edn` | Envelope schema: timestamp is not a valid Gregorian date |
| `report-missing-summary.edn` | Body schema: missing required `:summary` |
| `review-wrong-digest.edn` | Reference resolution: candidate hash does not match |
| `findings-duplicate-member.edn` | Reader: duplicate set member |
| `findings-unknown-severity.edn` | Body schema: unsupported finding severity |
| `triage-unknown-outcome.edn` | Body schema: unsupported decision outcome |

The strict reader and schema checker are separate work. The spec and fixtures
do not enable the protocol in installed agents.

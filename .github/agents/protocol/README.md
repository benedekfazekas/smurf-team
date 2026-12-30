# Smurf Team message protocol v1

The entire message is EDN, including its body. The protocol defines handoffs,
not a workflow engine.

## Managed runs

- **Brainy-led:** use EDN for every agent-to-agent handoff. Only Brainy
  dispatches or forwards between agents. Specialists seal their own messages
  for the intended recipients and return the references to Brainy, even when
  Brainy is not in `:to`. Returning a reference to Brainy is not delivery to
  its recipient.
- **Human-led chat with delegation:** when the human asks one agent to prompt
  another, that delegation starts a managed run. Its replies and follow-ups
  stay in the same run. Human chat and requests made directly to an agent stay
  in prose. Delegation does not start the full Brainy workflow. The
  standalone coordinator dispatches its own briefs and receives replies
  addressed to it; it does not forward messages between other agents.

The coordinating agent creates `files/smurf-runs/<run-id>/` in the parent
Copilot session directory and passes its absolute path. Use a fresh run ID
for each new run; `:run` must equal the directory name. Do not guess the path
from the child's session. If the path is unknown or inaccessible, stop the
handoff. Deleting the parent session removes these local records.

Use the project's `.github/agents/protocol/handoff.py` with Python 3.6+:

```text
python3 -B .github/agents/protocol/handoff.py seal RUN FILE --artifact ID [--revision N]
python3 -B .github/agents/protocol/handoff.py seal RUN FILE
python3 -B .github/agents/protocol/handoff.py verify RUN 'REF' --to AGENT [--from AUTHOR] [--reply-to 'REQUEST_REF']
python3 -B .github/agents/protocol/handoff.py forward RUN 'REF' --by brainy-smurf --to AGENT --from AUTHOR [--reply-to 'REQUEST_REF']
```

`RUN` is the run directory and `FILE` is the source file to seal. Copy the
original human request verbatim into a source artifact and link clarifications
separately. A digest pins what was saved; it does not prove the text was copied
accurately. `seal` copies exact bytes without overwriting existing objects and
prints the full `#smurf/ref "..."`. Messages go to `messages/<id>.edn`; artifacts
go to `artifacts/<id>@<revision>`, with revision 1 by default. Write drafts
outside those two object directories; never edit a sealed object. IDs are
unique within their kind in the run, apart from distinct artifact revisions.

Before dispatching an authored brief, verify it for its intended recipient.
Use the exact registered display name (e.g. `Handy Smurf`) for `task.agent_type`, but use
the protocol ID (e.g. `handy-smurf`) for handoff authors, recipients, and verification.
Omit `task.model` unless the human explicitly requests a model for that dispatch.
To forward a specialist's message, Brainy runs `forward` with its actual
recipient and expected author. This performs the same verification and
returns the original reference, not a new message or file. Never add Brainy
to `:to`, change `:from`, reseal, or create a wrapper just to route a message.
The tool prompt contains the project root, absolute run path, complete message
reference(s) with digest, and any round number as transport metadata. Tell
the recipient to verify before acting and return sealed references. Do not
repeat the brief in the tool prompt. The recipient verifies again, reads the
verified file and its sources, and seals their own output. Return its
reference (one per line if there are several), not a copy of the message.
When collecting replies, check their author and use `--reply-to` where a
specific reply link is expected. Brainy can use `verify` with the intended
recipient to inspect a reply for coordination without waking that recipient.
An invalid or inaccessible handoff blocks the affected work; report the
diagnostic and ask its author to correct it. Do not fall back to a prose brief.

Architect owns substantive scope and seals outgoing assignments for their
final recipients during the turn that decides the work. Brainy can author
routing-only requests for new Architect work with no existing handoff, not
wrap or rewrite specialist messages. Grouchy's findings go straight to
Architect through Brainy: plan findings or outstanding code findings prompt
triage; code approval prompts the final gate. Findings never go to Handy.

In Brainy-led runs, if Architect's implementation or rework brief calls for
a review, Handy seals both the report to Architect and a separate
`:review-assignment` to Grouchy. The review assignment replies to the report,
pins the exact candidate as `:target`, and preserves Architect's review scope
and any plan, sections, and acceptance criteria. Brainy runs the usual checks
before relaying the request unchanged. An implementation report does not
require a separate Architect turn before review; forward it when Architect
needs it for a decision or bundle it with the findings for the Architect
turn they trigger. Handy does not add a review when none was requested.

`verify` and `forward` reuse the Python reader and schema validator and check
dependencies in the run by kind, ID, revision and digest. Neither command
dispatches agents, evaluates acceptance rules, or authenticates identities.
`forward --by` checks the declared relay role, not the caller's identity;
the Brainy-only dispatch rule is enforced by agent instructions.

### Optional requirements discovery

The human talks directly with Dreamy before planning, outside the managed run.
If discovery is unnecessary, route the original request as usual. If discovery
was used, do not start planning until the human explicitly approves an exact
brief revision. A draft, an unresolved approval blocker, or silence is not
approval. The human can bring the approved text back from Dreamy's conversation;
Dreamy does not need to create or deliver a managed message.

Brainy keeps the original request and later clarifications as separate sources.
Seal the exact approved brief as an artifact and seal verbatim evidence that
ties the human's approval to that revision (for example, the brief reference
shown to the human and their explicit confirmation). If earlier approval
cannot be tied to the imported text, ask the human to confirm the sealed
revision. Record the two artifact references in a `:requirements-approval`
addressed to Architect. This is an intake record, not a rewrite or an approval
by Brainy. Pin it as `:requirements` on the planning `:assignment`, with the
original request in `:refs`. Architect verifies the assignment and sources,
and pins the same `:requirements` reference on the resulting `:plan-revision`.

If requirements conflict with the original request or cannot be met, stop the
affected planning and ask the human through Brainy. Changed brief content
requires explicit approval and a new sealed approval record; existing
assignments and plans remain pinned to their old sources. Handoff verification
checks the reference kind, message type, and exact bytes of dependencies. It
does not establish who gave approval or whether the evidence authorizes the
brief; the workflow checks that before planning.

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
| `:assignment` | `:summary`; optional `:acceptance` (rule), `:plan` (`message` reference to the approved `:plan-revision`), `:sections` (nonempty vector of exact section names, only with `:plan`), and `:requirements` (`message` reference to `:requirements-approval`, for planning). |
| `:report` | `:summary`, `:outcome` (`:completed`, `:partial`, or `:blocked`), `:artifacts` (set of `artifact` references to outputs). |
| `:review-assignment` | `:summary`, `:target` (exact reference to what is reviewed, either kind); optional `:acceptance` (rule), `:plan` and `:sections` as in `:assignment`. |
| `:findings` | `:summary`, `:verdict` (`:approved`, `:changes-requested`, or `:inconclusive`), `:findings` (vector of finding records, defined below); optional `:limitations` (vector of strings). |
| `:triage` | `:summary`, `:decisions` (vector of `{:finding id :outcome outcome :rationale string}` where the outcome is `:accept`, `:reject`, or `:escalate`). |
| `:rework` | Same fields as `:assignment`, plus `:items` (nonempty vector of `{:finding id :summary string}` with the action to take). |
| `:blocker` | `:summary`; optional `:evidence` (string). Use prose to identify an unavailable reference rather than declaring it a dependency. |
| `:clarification` | `:kind` (`:question` or `:answer`), `:summary` (the question or answer verbatim); an answer replies to the exact question. |
| `:requirements-approval` | `:brief` and `:evidence` (`artifact` references to the exact approved brief and human approval evidence, respectively). |
| `:plan-revision` | `:plan` (stable logical plan ID), `:revision` (positive integer, starting at `1`), `:content` (plan text or an `artifact` reference), `:supersedes` (`nil` for revision `1`, otherwise a `message` reference to the previous revision of the same plan); optional `:requirements` (`message` reference to `:requirements-approval`). |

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

The same directory contains two standalone EDN reader cases, `mixed.edn` and
`reordered.edn`. Neither is a protocol message.

[`examples/invalid/`](examples/invalid/) contains invalid EDN reader cases and
independent replacements for valid messages, not a second run. Use the valid
directory as the source of message dependencies. Each case fails at the
listed layer:

| Fixture | Rejection |
|---|---|
| `assignment-comment.edn` | Reader: forbidden comment |
| `assignment-invalid-created-at.edn` | Envelope schema: timestamp is not a valid Gregorian date |
| `report-missing-summary.edn` | Body schema: missing required `:summary` |
| `review-wrong-digest.edn` | Reference resolution: candidate hash does not match |
| `findings-duplicate-member.edn` | Reader: duplicate set member |
| `findings-unknown-severity.edn` | Body schema: unsupported finding severity |
| `triage-unknown-outcome.edn` | Body schema: unsupported decision outcome |
| `discard.edn`, `list.edn`, `symbol.edn`, `suffix.edn` | Reader: forbidden EDN forms |
| `duplicate-map-key.edn` | Reader: structurally equal map keys |
| `escape.edn` | Reader: forbidden Unicode escape |
| `overflow.edn` | Reader: integer outside signed 64-bit range |
| `tag.edn`, `tag-no-separator.edn` | Reader: unknown tag or missing separator |
| `trailing.edn`, `unbalanced.edn` | Reader: trailing value or unmatched delimiter |

Both reader unit suites also use
[`reader-cases.json`](examples/invalid/reader-cases.json), a list of invalid
EDN input strings.

## Reader checker

Run `python3 .github/agents/protocol/read_edn.py FILE` to check the EDN subset.
The checker uses `bb` if it is on `PATH`, otherwise it uses the standard-library
Python 3.6+ reader. Pass `--python` to force the Python backend. Both are silent
on success and exit nonzero with a diagnostic on failure. They read one EDN
value; they do not check the message envelope or body schema or resolve
references.

Pass `--dump-json` for deterministic, typed JSON. Strings, booleans and `nil`
become JSON strings, booleans and `null`. Other values become tagged arrays:
`["int","42"]`, `["keyword","ns/name"]`, `["ref",kind,id,revision,digest]`,
`["vector",items]`, `["set",items]`, or `["map",entries]`. Integers and
reference revisions use decimal strings to preserve 64-bit precision.
Map entries are key/value pairs. Sets and map keys sort by their compact JSON
text in UTF-16 code-unit order.

Run `python3 -B -m unittest discover -s tests -v` from the repository root
to check the corpus and compare JSON dumps when Babashka is available.
Run the Babashka unit suite with
`bb --classpath .github/agents/protocol tests/read_edn_test.clj`.

## Message validator

Run `python3 -B .github/agents/protocol/validate_message.py FILE` to check a
single message against the v1 envelope and core body schemas. It uses
Babashka when available, otherwise standard-library Python 3.6+. Pass
`--python` to force Python. Exit `0` is silent; exit `1` reports the first
error on stderr. Reader failures have a line and column. Schema failures have
an EDN path, for example `[:body :findings 2 :severity]`, with zero-based
vector indices. For an invalid member of an unordered set, the path names the
set itself. An unregistered namespaced type is reported as unsupported.

[`message_schemas.edn`](message_schemas.edn) is the source for both validators.
It uses a small Malli-style dialect: bare keywords name primitive checks;
vectors describe closed maps, enums, typed collections, alternatives,
nullable values, and tagged references with an optional kind. A map entry is
`[key schema]` or `[key schema :optional]`; a bare keyword in the map's entry
list expands a shared field group. Collections can specify `:min`, and
vectors of records can specify `:distinct-by`. `:checks` applies additional
schemas within the same message: `[source expected target then else?]` checks
the target against `then` if the source equals `expected` (or exists for
`:present`), or against `else` if supplied. `:rules` declares the positional
operands or repeated child type for each rule operator.

The validator does not resolve references, verify digests, evaluate
acceptance rules, enforce approvals, or check relationships to other messages.
For example, `review-wrong-digest.edn` passes schema validation but would fail
reference resolution. The Python test suite runs valid and invalid examples
for every core type against both backends when Babashka is available.

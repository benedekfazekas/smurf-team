# Install Smurf Team

Adds the five Smurf custom agents and their session model defaults extension to an existing GitHub repository.

## Prerequisites

- Python 3.6+
- A GitHub repository (local clone with `.git` present)
- GitHub Copilot with agent support (Copilot Pro or Enterprise)
- For model defaults: `copilot` on `PATH` and Copilot CLI with ACP and project extensions
  (API version used here: CLI 1.0.129)

## Install

Run from your **repo root**.

### Option 1 — Download, inspect, run (recommended)

```bash
curl -fsSL https://raw.githubusercontent.com/benedekfazekas/smurf-team/main/install.py -o install.py
less install.py          # under 200 lines, no eval, writes only under .github/
python3 install.py
rm install.py
```

To overwrite files that already exist:

```bash
python3 install.py --force
```

### Option 2 — Clone and copy (zero trust in a script)

Fully equivalent to Option 1; `cp` overwrites instead of `--force`:

```bash
rm -rf /tmp/smurf-team
git clone --depth 1 https://github.com/benedekfazekas/smurf-team.git /tmp/smurf-team
mkdir -p .github
cp -r /tmp/smurf-team/.github/agents /tmp/smurf-team/.github/extensions /tmp/smurf-team/.github/instructions .github/
```

### Option 3 — Branch testing

When working on changes to the installer or agent files, test against your branch before merging to `main`:

```bash
BRANCH=your-branch-name

curl -fsSL https://raw.githubusercontent.com/benedekfazekas/smurf-team/$BRANCH/install.py -o install.py
SMURF_BRANCH=$BRANCH python3 install.py --force
rm install.py
```

`SMURF_BRANCH` tells the installer to fetch all agent files from that branch instead of `main`.
Without it, the installer always pulls from `main` regardless of where `install.py` itself came from.

### Security

The installer transfers files only over verified TLS and aborts if verification fails — it will
never proceed with an unverified connection. The files it writes are AI agent instructions for a
Copilot agent with shell access; treat them with the same scrutiny you would apply to any
third-party dependency. The model defaults extension runs local JavaScript when enabled.

## What gets installed

```
.github/agents/
  papa-smurf.agent.md          ← onboarding agent (run once after install)
  brainy-smurf.agent.md        ← orchestrator (routes everything)
  dreamy-smurf.agent.md        ← optional requirements discovery before planning
  architect-smurf.agent.md     ← architect (plans + gates)
  handy-smurf.agent.md         ← developer (implements)
  grouchy-smurf.agent.md       ← reviewer (tester + technical writer)
  README.md                    ← team playbook
  session_cost.py              ← token/cost reporting tool
  protocol/read_edn.py          ← EDN checker (uses Babashka if available, otherwise Python)
  protocol/read_edn.clj         ← optional Babashka reader backend
.github/extensions/
  smurf-models/                 ← session-only Smurf model defaults from ACP
.github/skills/
  summarize-session/SKILL.md    ← current-session summary and optional log append
.github/instructions/
  caveman.instructions.md      ← terse output mode (optional, harmless)
```

Nothing in your codebase is modified. All files land under `.github/`.

## After install

**Run Papa Smurf** to auto-generate `AGENTS.md` for your project:

```bash
copilot --agent papa-smurf
```

When the session opens, say **`La la la!`** — Papa Smurf starts onboarding immediately.

For Smurf model defaults, start Copilot with extensions enabled (e.g.
`copilot --experimental --agent brainy-smurf`), trust the project, and approve the `smurf-models`
extension. `--agent` leaves the startup model alone; switching to a Smurf with `/agent` applies
its recommended session model. `--experimental` saves that CLI preference. Without the extension,
Copilot chooses all models as usual. On upgrade, use `--force` to replace old agent files that still
pin models.

## Usage

```bash
copilot --agent papa-smurf       # run once after install — generates AGENTS.md
copilot --agent brainy-smurf     # full orchestrated workflow
copilot --agent dreamy-smurf     # explore requirements directly before planning
copilot --agent architect-smurf  # design question or diagnosis only
copilot --agent handy-smurf      # small, well-scoped implementation
copilot --agent grouchy-smurf    # one-off review
```

If discovery is needed, talk to Dreamy directly, approve an exact brief revision,
then bring it to Brainy for planning. For a clear request, start with Brainy.
Dreamy's session default is the newest Versatile Claude Sonnet model at most
Medium when one is available. Startup `--agent` still leaves the foreground model to Copilot.

Inside an existing Copilot session:

```
/agent brainy-smurf
```

See `.github/agents/README.md` for the full team playbook, flow diagram, and cost-reporting instructions.

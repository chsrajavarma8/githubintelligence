# GitHub Intelligence

A local-first platform that monitors your GitHub account, analyses every repository with Gemini, and tells you what to fix next. Your data stays on your machine, in SQLite. Nothing is hosted and there is no telemetry. It runs on Windows and Linux.

[![CI](https://github.com/chsrajavarma8/githubintelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/chsrajavarma8/githubintelligence/actions/workflows/ci.yml) ![Version](https://img.shields.io/badge/version-1.0.1-6F5849) ![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux-A78B71) ![License](https://img.shields.io/badge/license-MIT-E5BF89)

**Full guide:** open [`docs/index.html`](docs/index.html), which covers every feature, the install steps for Windows and Linux, and troubleshooting.

## Install with one command

**Windows 10/11.** Paste into PowerShell (not as administrator):

```powershell
irm https://raw.githubusercontent.com/chsrajavarma8/githubintelligence/main/install.ps1 | iex
```

**Linux** (Ubuntu/Debian, Fedora/RHEL, Arch, openSUSE). Paste into a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/chsrajavarma8/githubintelligence/main/install.sh | bash
```

The installer does the following:
1. Installs whatever is missing: Git, Python 3.11+, Node.js 22+, and on Linux libnotify. Windows uses winget. Linux uses your package manager, and if your Node.js is missing or too old, it downloads Node.js into the app folder.
2. Downloads the app to `%USERPROFILE%\GitHubIntelligence` (Windows) or `~/github-intelligence` (Linux).
3. Installs the dependencies, builds the interface, and adds a Start-menu or app-menu entry. Linux also gets a `github-intelligence` command.
4. Starts the app and opens **http://127.0.0.1:8765**.

Run the same command again to **update**. Your data and settings are kept. Options: `GHI_DIR` sets the install folder, `GHI_NO_START=1` skips starting the app, and on Linux `GHI_SERVICE=1` runs it as a systemd user service.

**No keys are included.** On first start, open **Settings** and paste your own GitHub token and Gemini API key ([get a free key](https://aistudio.google.com/apikey)). They are stored in Windows Credential Manager or the Linux keyring. If Linux has no keyring, they go in an owner-only file. They are never stored in the database or the repository.

### Manual install

```bash
git clone https://github.com/chsrajavarma8/githubintelligence.git
cd githubintelligence
./start.sh            # Linux
.\start.ps1           # Windows (or double-click start.bat)
```

For development with hot reload, run `./dev.sh` or `.\dev.ps1` and open http://127.0.0.1:5173. To run the tests: `cd backend && python -m pip install -r requirements-dev.txt && python -m pytest`.

### Uninstall

Delete the install folder and the shortcut. On Linux, also remove `~/.local/bin/github-intelligence` and `~/.local/share/applications/github-intelligence.desktop`, and if you enabled the service, run `systemctl --user disable --now github-intelligence`. To remove the stored credentials first, use **Settings → Remove**.

### GitHub token
* **Classic:** scopes `repo`, `read:user`, `read:org`. Add `security_events` to import code scanning alerts.
* **Fine-grained (least privilege):** read access to *Metadata, Contents, Issues, Pull requests, Actions, Dependabot alerts, Code scanning alerts, Secret scanning alerts*. Add *Issues: write* only if you enable automatic issue creation. Any permission you leave out only switches off that feature.

## What it does

| Area | Highlights |
|---|---|
| **Home** | Account statistics, contribution heatmap (daily/weekly/monthly/yearly, streaks), languages, repository lists, overall health with 10 category scores and trend, AI insights with locally computed attention counts |
| **Projects** | All accessible repositories (public, private, forks, archived) with search, filters and sorting. Each repository page has a two-paragraph description, understanding, architecture, findings, quality/security/performance, docs and testing checklist, dependencies (OSV vulnerabilities, outdated, deprecated, unused, conflicts), production readiness, a short- and long-term roadmap, market value analysis, and history |
| **Issues** | Issues from every repository with filters. Per-issue AI analysis (root cause, solution, relevant files, missing info), repository triage that finds duplicates and similar issues, and a history of AI-created issues |
| **Pull Requests** | Open, draft, approved, changes requested, review pending, conflicts, merged and closed. Reviews, conversations, resolved and pending threads, unanswered comments, and an AI review. Read-only |
| **Findings** | GitHub's own Dependabot, code scanning and secret scanning alerts are merged in, marked *GitHub alert*. An executive summary for each repository: purpose, technologies, condition, health, major problems and opportunities. Findings are grouped into Security, Code quality, Architecture, Performance, Dependencies, Documentation, Testing, Configuration, Production readiness and Maintainability. Each expands to show the explanation, impact, evidence, solution, priority and issue status, with a **Create GitHub issue** button. Totals appear at the end |
| **CI / Actions** | Workflow runs from every repository: success rate, average duration, workflows failing now and flaky workflows (failed then passed on the same commit). **Why did it fail?** has Gemini explain a failed run from its job log, with secrets redacted: the failing step, the root cause and the fix steps. A notification is raised when the default branch fails |
| **Cleanup** | Branches merged but never deleted, stale branches (branches with open PRs are never suggested), inactive repositories, public repositories without a licence, repositories without a description and empty repositories, with copyable delete commands. Read-only |
| **Export & fixes** | Export any repository report as Markdown or as a printable page to save as PDF. **Suggest fix** on a finding produces a unified diff to apply with `git apply`; it is never committed |
| **Commands** | A built-in, offline Git and GitHub knowledge base with 204 commands in 13 categories. Each command shows its meaning, description, when to use it, an example, its level, danger warnings and related commands, with favorites and recently viewed. Also includes a 10-step "Learn the Git workflow" guide and the account assistant (natural-language queries over your synced data; no shell execution) |
| **Notifications** | Desktop pop-ups (Windows toast, Linux notify-send) for chosen priorities. Critical/high problems, CI failures, GitHub security alerts, issues created, issue-creation failures, resolved findings, health changes and completed analyses, plus new issues and PR activity. Each shows the repository, finding, severity, time and issue URL. Clicking one opens that finding, PR or analysis. Severity thresholds are set in Settings |
| **Settings** | GitHub and Gemini credentials, model selection, monitoring frequency, automatic analysis, issue automation, notification rules, excluded repositories and files, sensitive-file protection, local data and an activity log of every automated action |

### Design

The interface uses only four colours: `#6F5849` espresso, `#A78B71` taupe, `#E5BF89` sand and `#F6EBCE` cream, as tints and shades. All text is set in Times New Roman. Navigation is a sidebar. On desktop it collapses to an icon rail (the button at its foot, or Ctrl+B). On phones it becomes a slide-in drawer. A slim top bar holds search (press `/`), sync, notifications and the profile menu. Every dropdown is a custom, keyboard-accessible list, and scrollbars are thin lines with no arrows. Light, dark and system themes are available from the profile menu. Severity is shown by weight, icon and label, not by red or green. Animations are short and respect `prefers-reduced-motion`.

## How analysis works

```
collect tree + facts ─► read files (sensitive files never read, size/budget limits)
  ─► local secret scan + redaction ─► dependency analysis (OSV, npm, PyPI)
  ─► static findings (deterministic, verified)
  ─► Gemini pass 1: understanding + architecture
  ─► Gemini pass 2: chunked code review ─► evidence verification
  ─► scoring ─► Gemini pass 3: synthesis, readiness, roadmap ─► optional market analysis
  ─► findings diff (new/resolved), history, notifications, optional automatic issues
```

* **Accuracy:** each AI finding must quote evidence from the file. The quote is searched for in the actual file: findings that cite files that don't exist are dropped, and findings whose quote isn't found are marked *Unverified* with confidence capped at 60%. Documentation, testing, dependency, maintenance and activity scores are computed deterministically. Gemini judges only code quality, architecture and performance.
* **Incremental:** unchanged commits are skipped. On new commits, only changed files are re-reviewed through GitHub's compare API, and findings in untouched files carry over.
* **Honest status:** if any AI step fails, the analysis is marked *Partial* and names the failed step. A failed run is shown as failed.
* **Market analysis** is labelled as an AI estimate everywhere. Competitors are tagged "well-known" or "unverified", and the prompt forbids statistics, revenue and valuations.

## Failed analyses are flagged, not hidden

When you analyse several repositories and one fails, that repository is **flagged** and the run moves on to the next one. A failure can be an unreadable repository, a rejected token, a network error or a Gemini error. If Gemini cannot be used at all (no key, AI turned off, budget used up), the remaining repositories are flagged with that same reason instead of being tried one by one.

Each flagged card and repository page explains what happened, gives numbered steps to fix it and a copyable code example (for instance, a `curl` call that tests your token), and links to the right page. Use **Re-analyse flagged** on Projects once it is fixed. API errors anywhere in the app use the same explanations instead of a bare status code.

## Raising issues for earlier findings

On a repository's **Findings** tab, press **Select findings** to pick open findings that have no GitHub issue yet. Shortcuts select all eligible findings, Critical and High only, or verified only. **Create N issues** files up to 50 per run as a background job. Each finding gets the same checks as a single issue: re-verification against the latest commit and duplicate detection. Unverified findings are only included after you confirm.

## Automatic issue creation (on for Critical and High)

By default, each analysis files **verified Critical and High findings in repositories you own**, up to 5 per run. Medium findings stay recommendations unless you opt in; Low findings stay recommendations. You can change or turn this off in **Settings → AI automation**. An issue is only created when all of these hold:
* the finding's severity is enabled, it has verified evidence, its confidence is at least the threshold (85% by default) and its category is enabled;
* it is re-checked against the repository's latest commit, so the file still exists and, for AI findings, the quoted code is still there;
* the repository is writable, not archived, has issues enabled, and (by default) is owned by you;
* no duplicate exists. It checks local history, a hidden fingerprint marker searched on GitHub, and title similarity against open and recently closed issues;
* the run's cap hasn't been reached.

Issues get an `ai-audit` label, a `priority: …` label and an `area: …` label. The body covers the summary, technical explanation, file, evidence, impact, solution, severity and detection date. When an existing issue matches, it is linked to the finding instead of being re-created. Failures are shown on the finding, in notifications and in the issue history, with a retry. You can create an issue manually from any finding. Unverified findings ask for confirmation first. Every attempt is written to the activity log.

## Privacy & security

* The API binds to `127.0.0.1`. Host and Origin checks block DNS-rebinding and cross-site requests from other web pages.
* Credentials come from env or the OS keyring and are masked in the UI. Log output is scrubbed of known credentials and secret patterns.
* **What Gemini receives:** with AI enabled, Google's Gemini API receives the selected file contents (README, manifests, CI config, and source within the context budget), plus issue and PR text when you analyse those. Secrets are redacted to `[REDACTED_SECRET]` first. Sensitive files (`.env*`, keys, certificates, credential files, plus your own patterns) are never read, and sensitive-file diffs are withheld from PR analysis. In **Settings → Privacy** you can switch off AI entirely, stop sending source code, exclude private repositories, or disable dependency lookups.
* **Prompt injection:** all repository, issue and PR text is wrapped in delimiters it cannot forge, and the system instruction tells Gemini to treat it as data. Responses must validate against strict schemas.
* **Excluded files:** in **Settings → Privacy** you can add paths or globs, such as `vendor/` or `*.min.js`, that are never read or sent. The page also lists the built-in protected patterns and exactly what is transmitted.
* The Gemini key is used only by the backend. The browser never receives it, and the API returns only masked values.
* Nothing is ever merged, closed, pushed, or upgraded. The only GitHub writes are creating issues and labels. Every automated action, credential change and data clear is recorded in **Settings → Data & activity log**.

## Before you publish this project

Your credentials live in the OS credential store (Windows Credential Manager, or the Linux Secret Service), in the owner-only file `backend/data/.credentials.json`, or in `backend/.env`. All of these are git-ignored. `backend/.env.example` holds only empty placeholders. The `.gitignore` also covers `.env.local`, `.env.production`, local databases (`backend/data/`, `*.db`), logs, keys, token caches, reports and editor settings.

Run the secret scanner before every publish:

```
backend\.venv\Scripts\python.exe scripts\scan_secrets.py
```

It checks the working tree, the `frontend/dist` build output, logs and, in a git repository, every commit on every branch. It looks for:
* secret patterns, and variables named like tokens or keys that have a value;
* your **actual** configured GitHub token and Gemini key, compared by hash;
* names of your **private repositories** and your account email, taken from the local database;
* files that must never be published.

It prints file and line only, never a value. To block such commits automatically:

```
git config core.hooksPath .githooks
```

The pre-commit hook runs `scan_secrets.py --staged`. The app never pushes, publishes or creates releases of this project.

## Webhooks (optional)

Set `GITHUB_WEBHOOK_SECRET` and point a repository webhook at `/api/webhooks/github`. This only helps if GitHub can reach your machine, for example through a tunnel. Signatures are verified with HMAC-SHA256. Without webhooks, scheduled polling keeps data fresh.

## Layout

```
backend/app
  main.py                 FastAPI app, local-only middleware, error mapping, serves frontend/dist
  config.py, db.py        settings from env, SQLite schema + helpers
  security.py             keyring credentials, secret detection/redaction, sensitive-file rules, fencing
  services/               audit, github_client, gemini, sync, scheduler, jobs, issue_manager,
                          intelligence (issues/PRs/insights), commands, notifications, stats, settings_store,
                          ci (Actions), security_alerts, fixes (patches), reports (export), cleanup, desktop
  analysis/               collector, dependencies, prompts, schemas, analyzer
  routers/                system, dashboard, repos, activity, tools
backend/tests             security, unit and end-to-end pipeline tests (fake GitHub + fake Gemini)
frontend/src              React + TypeScript + Tailwind; pages/, components/, lib/ (lib/gitCommands.ts = offline command base)
scripts/scan_secrets.py   pre-publish secret and privacy scanner;  .githooks/pre-commit runs it on staged files
install.ps1, install.sh   one-command installers for Windows and Linux; start.* and dev.* launch the app
docs/index.html           the complete user guide (also served by GitHub Pages)
```

## Contributing, security and licence

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md). Released under the [MIT licence](LICENSE).

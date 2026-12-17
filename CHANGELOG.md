# Changelog

## v1.0.1 (2026-12-17)

### Added
- **CI / Actions page.** Workflow runs from every monitored repository with success rates, average duration, workflows failing now and flaky workflows (the same commit both failed and passed). **Why did it fail?** asks Gemini to explain a failed run from the job list and the end of the failed job's log, with secrets redacted. A notification is raised when a run fails on a default branch.
- **GitHub security alerts in Findings.** Dependabot, code scanning and secret scanning alerts are imported as findings marked *GitHub alert*. They follow GitHub's alert state, an analysis never resolves them, and secret values are never stored.
- **Desktop notifications.** Windows toast notifications and Linux `notify-send`, for notifications at or above a chosen priority, with a **Send test** button in Settings.
- **Export a report.** A repository's scores, executive summary, findings, readiness, roadmap and health history as Markdown, or as a printable page you can save as PDF.
- **Suggest fix.** For a finding tied to a file, Gemini proposes the smallest change. The app applies it to the real file and shows a unified diff to copy or download as a `.patch` for `git apply`. Nothing is committed or pushed.
- **Cleanup page.** Branches that were merged but never deleted, stale branches, inactive repositories, public repositories without a licence, repositories without a description and empty repositories, with copyable delete commands.
- **One-command installers** for Windows (`install.ps1`) and Linux (`install.sh`), with `start.sh` and `dev.sh` for Linux. Running the installer again updates an existing install.
- Linux credential fallback: without a keyring service (servers, WSL), credentials are kept in `backend/data/.credentials.json` with owner-only permissions.
- `/api/version` endpoint; continuous integration on Ubuntu and Windows.

### Changed
- Each page loads as its own chunk, so the first load is smaller and the build-size warning is gone.
- `start.ps1` opens the browser once the server answers and rebuilds the interface when its source changed.
- Dependencies updated: google-genai 3.11, uvicorn 0.58, lucide-react 1.94, react-router-dom 7.18.8. The minimum versions are Python 3.11 and Node.js 22.12.

## v1.0.0

First release: account dashboard, repository analysis with Gemini, findings with verified evidence, automatic GitHub issues, issues and pull request intelligence, notifications, the offline Git command reference and the pre-publish secret scanner.

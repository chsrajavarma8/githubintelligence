# Security policy

## Reporting a vulnerability

Please report security problems privately via **GitHub → Security → Report a vulnerability** on this repository, not in a public issue. Include the steps to reproduce and the version (`/api/version`). You will get an answer within 7 days.

## How the app protects you

- It runs only on your machine and listens on `127.0.0.1`. Host and Origin checks block DNS rebinding and requests from other websites.
- Your GitHub token and Gemini key are stored in the operating-system credential store: Windows Credential Manager, or the Linux Secret Service/KWallet. Without a keyring service they go in an owner-only file, `backend/data/.credentials.json`. They can also come from `backend/.env`. They are never stored in the database, sent to the browser or written to logs.
- Secrets in code are redacted before anything is sent to Gemini, and sensitive files (`.env*`, keys, certificates) are never read.
- The only things it changes on GitHub are issues and labels it creates. It never merges, closes, pushes or deletes anything.
- Run `python scripts/scan_secrets.py` before publishing a fork. Enable the pre-commit hook with `git config core.hooksPath .githooks`.

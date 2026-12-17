# Contributing

Contributions are welcome: bug reports, fixes, new analyses and documentation.

## Set up

```bash
git clone https://github.com/chsrajavarma8/githubintelligence.git
cd githubintelligence
git config core.hooksPath .githooks        # blocks commits that contain secrets
```

- **Windows:** `.\dev.ps1`. **Linux:** `./dev.sh`. The backend runs on :8765 and the hot-reloading interface on http://127.0.0.1:5173.
- Requirements: Python 3.11+ and Node.js 22.12+.

## Before you open a pull request

```bash
cd backend && python -m pip install -r requirements-dev.txt && python -m pytest -q
cd ../frontend && npm run typecheck && npm run build
python ../scripts/scan_secrets.py
```

- Add a test for new backend behaviour. The tests use a fake GitHub and a fake Gemini, and never need real credentials.
- Never commit `backend/.env`, `backend/data/` or any token. The pre-commit hook and CI both check for them.
- Keep the app read-only toward GitHub, except for creating issues and labels.
- Follow the design rules in the README: four colours, Times New Roman, and severity shown by weight, icon and label, never by colour alone.

"""Turns raw error messages into actionable explanations: what happened, why, how to fix it, with an example.

Used by API error responses and stored analysis failures so the UI can show the full picture instead of a bare
status code. Messages are scrubbed of secrets before they reach this module."""
from __future__ import annotations

import re
from typing import Any

GEMINI_KEY_URL = "https://aistudio.google.com/apikey"
GEMINI_STATUS_URL = "https://aistudio.google.com/status"
GITHUB_TOKEN_URL = "https://github.com/settings/tokens"
GITHUB_STATUS_URL = "https://www.githubstatus.com"

# (pattern, code, title, explanation, steps, example, link label, link url, retryable)
_RULES: list[tuple[str, str, str, str, list[str], str, str | None, str | None, bool]] = [
    (r"gemini api key is not configured|GEMINI_API_KEY",
     "gemini_not_configured", "Gemini API key is missing",
     "AI analysis needs a Gemini API key. None was found in the OS credential store or the environment.",
     ["Create a key in Google AI Studio.", "Open Settings → Gemini & model and paste it, then press Save.",
      "Or put it in backend/.env (git-ignored) and restart the app.", "Press “Re-analyse flagged” on Projects."],
     "# backend/.env  (never commit this file)\nGEMINI_API_KEY=your-key-here",
     "Get a Gemini API key", GEMINI_KEY_URL, False),
    (r"gemini rejected the api key|API_KEY_INVALID|api key not valid|permission_denied|\b(401|403)\b.*gemini|gemini.*\b(401|403)\b",
     "gemini_key_rejected", "Gemini rejected the API key",
     "The key was sent but Google refused it: it may be mistyped, deleted, restricted to other APIs or IP "
     "addresses, or belong to a project without the Generative Language API.",
     ["Open Google AI Studio and check that the key still exists.", "Create a new key if needed.",
      "Paste it in Settings → Gemini & model and press “Test connection”.", "Re-analyse the flagged repositories."],
     "curl -s \"https://generativelanguage.googleapis.com/v1beta/models?key=$GEMINI_API_KEY\" | head\n"
     "# A JSON list of models means the key works; an error object explains why it does not.",
     "Manage Gemini API keys", GEMINI_KEY_URL, False),
    (r"model '.*' was not found|model.*not found|\b404\b.*model",
     "gemini_model_missing", "The selected Gemini model is not available",
     "Google retired or renamed the model, or it is not available to your key.",
     ["Open Settings → Gemini & model.", "Pick another model from the list and Save.", "Re-analyse the flagged repositories."],
     "# Settings → Gemini & model → Model\ngemini-flash-latest", "Gemini model list", GEMINI_STATUS_URL, False),
    (r"token budget reached",
     "gemini_budget", "Your monthly Gemini token budget is used up",
     "The app stopped calling Gemini because the budget you set in Settings was reached.",
     ["Raise or clear the monthly budget in Settings → Gemini & model.", "Or wait for next month.",
      "Re-analyse the flagged repositories."], "# Settings → Gemini & model → Monthly token budget\n0  (no limit)",
     None, None, False),
    (r"resource_exhausted|quota|\b429\b.*gemini|gemini error 429|rate limit.*gemini",
     "gemini_rate_limited", "Gemini rate limit or quota reached",
     "Google limits requests per minute and per day, especially on the free tier.",
     ["Wait a few minutes, then press “Re-analyse flagged”.", "Analyse fewer repositories at once.",
      "Check your quota and billing in Google AI Studio."], "", "Check Gemini usage", GEMINI_KEY_URL, True),
    (r"ai analysis is disabled",
     "ai_disabled", "AI analysis is turned off",
     "You switched off AI in the privacy settings, so analyses that need Gemini cannot run.",
     ["Open Settings → Privacy & files.", "Turn “Use AI analysis” back on if you want Gemini analysis."], "",
     None, None, False),
    (r"github token is not configured",
     "github_not_configured", "GitHub token is missing",
     "The app needs a GitHub personal access token to read your repositories.",
     ["Create a token on GitHub (classic: scopes repo, read:user, read:org).",
      "Open Settings → GitHub, paste it and Save.", "Press “Sync now”, then re-analyse."],
     "# backend/.env  (never commit this file)\nGITHUB_TOKEN=your-token-here",
     "Create a GitHub token", GITHUB_TOKEN_URL, False),
    (r"github api 401|bad credentials|github: bad credentials",
     "github_unauthorized", "GitHub rejected the token",
     "The token is wrong, expired or was revoked.",
     ["Create a new token on GitHub.", "Replace it in Settings → GitHub.", "Re-analyse the flagged repositories."],
     "curl -s -H \"Authorization: Bearer $GITHUB_TOKEN\" https://api.github.com/user\n"
     "# Your profile JSON means the token works; \"Bad credentials\" means it does not.",
     "Manage GitHub tokens", GITHUB_TOKEN_URL, False),
    (r"rate limit|github api 403.*limit|secondary rate",
     "github_rate_limited", "GitHub rate limit reached",
     "GitHub allows 5,000 requests per hour per token; large or many repositories can use that up.",
     ["Wait until the limit resets (shown in Settings → GitHub).", "Then press “Re-analyse flagged”."], "",
     "GitHub status", GITHUB_STATUS_URL, True),
    (r"github api 404|not found",
     "github_not_found", "Repository not found or not accessible",
     "The repository was deleted, renamed, made private, or your token cannot see it.",
     ["Press “Sync now” to refresh the repository list.",
      "If it is private, give the token access (classic: repo scope; fine-grained: add the repository)."], "",
     "Manage GitHub tokens", GITHUB_TOKEN_URL, False),
    (r"github api 409|git repository is empty|empty repository",
     "repo_empty", "The repository is empty",
     "There are no commits on the default branch, so there is nothing to analyse.",
     ["Push at least one commit, then re-analyse."], "git add . && git commit -m \"Initial commit\" && git push -u origin main",
     None, None, False),
    (r"github api 5\d\d|bad gateway|service unavailable",
     "github_unavailable", "GitHub is having problems",
     "GitHub's API returned a server error. This is usually temporary.",
     ["Check GitHub's status page.", "Try again in a few minutes with “Re-analyse flagged”."], "",
     "GitHub status", GITHUB_STATUS_URL, True),
    (r"connecterror|connection (refused|reset|error)|name or service not known|getaddrinfo|nodename nor servname|"
     r"network is unreachable|ssl|certificate|proxy",
     "network", "Could not reach the API",
     "The request never got a response: the computer may be offline, a firewall, VPN or proxy blocks it, or DNS failed.",
     ["Check your internet connection.", "If you use a proxy, set HTTPS_PROXY before starting the app.",
      "Then press “Re-analyse flagged”."],
     "curl -I https://api.github.com\ncurl -I https://generativelanguage.googleapis.com\n"
     "# Both should answer with an HTTP status line.", None, None, True),
    (r"timed out|timeout|readtimeout",
     "timeout", "The API took too long to answer",
     "GitHub or Gemini did not respond in time. Large repositories or a slow connection make this more likely.",
     ["Try again with “Re-analyse flagged”.", "If it keeps happening, lower the file budget in Settings → Monitoring."],
     "", None, None, True),
    (r"interrupted by restart",
     "interrupted", "The analysis was interrupted",
     "The app was closed or restarted while this repository was being analysed.",
     ["Press “Re-analyse flagged” to run it again."], "", None, None, True),
    (r"invalid json|validation error|schema",
     "ai_bad_output", "Gemini returned an answer that could not be used",
     "The AI response did not match the required structure, so it was rejected instead of being trusted.",
     ["Re-analyse: a second attempt usually succeeds.", "If it repeats, choose another model in Settings → Gemini & model."],
     "", None, None, True),
]


def explain(message: str | None, code: str | None = None) -> dict[str, Any]:
    """Return {code, title, message, explanation, steps, example, link, retryable} for an error message."""
    msg = (message or "").strip() or "Unknown error"
    for pattern, rcode, title, explanation, steps, example, link_label, link_url, retry in _RULES:
        if (code and code == rcode) or re.search(pattern, msg, re.I):
            return {"code": rcode, "title": title, "message": msg, "explanation": explanation, "steps": steps,
                    "example": example or None, "link": {"label": link_label, "url": link_url} if link_url else None,
                    "retryable": retry}
    return {"code": code or "unexpected", "title": "Something went wrong", "message": msg,
            "explanation": "The app hit an error it did not expect. The message above is the exact error.",
            "steps": ["Try again.", "If it repeats, check the terminal running the app for the full log line "
                      "(secrets are removed from logs).", "Re-analyse flagged repositories once fixed."],
            "example": None, "link": None, "retryable": True}

# SmartChef

Local Django learning project for selecting products, generating a recipe through OpenRouter, saving it in SQLite, and following a validated recipe step by step.

## AI configuration

Copy `.env.example` to `.env`, add an OpenRouter key, and keep the model set to `openrouter/free` for the free router. Never commit `.env`.

## Branches

- `main` — verified SmartChef baseline.
- `feature/cooking-mode` — structured JSON recipe and cooking-mode work.

## T1–T8 checks (actual result)

- T1 — passed: a structured session recipe opens cooking mode, is saved, and opens again from the saved list.
- T2 — passed: empty, malformed, oversized, duplicate-key, or extra-key JSON is rejected before saving.
- T3 — passed: old text recipes and old session drafts stay readable, with no invented checked steps.
- T4–T5 — passed by browser logic: back never increments completion; each step is counted once, and the last confirmation ends the flow.
- T6 — passed: the exit link keeps the unsaved draft, saving uses the existing draft, and restart clears only browser progress.
- T7 — passed: Kazakh/Russian templates include the mobile viewport, controls use a 44px minimum, and `json_script` escapes recipe data.
- T8 — passed: catalog filtering/saving remains present; `.env`, SQLite, virtual environments, logs, uploads, and media are ignored by Git.

Verification: `python manage.py check`, `python manage.py test recipes`, and `python manage.py makemigrations --check --dry-run`.

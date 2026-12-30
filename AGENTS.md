# Repository Rules

## Versioning & Build Number
- Every `git commit` MUST increment `APP_BUILD` in `src/telemetry.py` (format `YYYY.MM.DD-rN`, incrementing `N` by 1 and keeping the current date).
- Never change `APP_VERSION` unless the user explicitly asks to bump the version.
- A local `.git/hooks/pre-commit` hook enforces this automatically if `APP_BUILD` is not already updated in the staged changes.

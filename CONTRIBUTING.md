# Contributing

Use English for code, documentation and interface labels. Keep examples synthetic,
integrations opt-in, browser demo actions simulated and remote controls explicit.
Do not bundle vendor app artwork or ChatGPT pet exports.

```sh
uv sync --group dev
uv run python tools/check.py
npm ci
npm test
```

These checks select `tests/fixtures/config.toml`, use temporary databases and mock
external commands. Never point tests at your live settings. Add focused regression
tests for changed behavior and build firmware when modifying native display code.
For hardware exports, preserve mesh geometry and update `hardware/manifest.json`.

Before proposing a change, run `python tools/privacy_audit.py` and a secret scanner
such as Gitleaks. Include no live screenshots, session transcripts or network
addresses. Explain the behavior changed and how you validated it in the pull request.

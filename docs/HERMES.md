# Hermes integration contract

The adapter ships as source so installations can adjust it to their backend.
It is experimental and not an official Hermes, Nous Research, OpenAI or Herdr SDK.

The companion runs `tools/hermes_probe.py` on the configured Linux SSH host using
the configured backend directory and venv Python. SSH aliases are validated and
backend paths are shell-quoted. Standard error is discarded; credentials are not
returned in snapshots. Every poll uses a bounded SSH subprocess.

The backend must provide:

- `app.config.get_settings()` with `session_secret`, `session_max_age`, `hermes_url`,
  `profile_key(profile)` and the profile/session paths used by `session_rows`.
- `app.auth.SessionSigner` and `COOKIE_NAME`, for authentication inside the remote
  process. The existing backend secret is never copied to the Mac.
- Web `/api/cron` listing/actions and the core profile `/v1/runs` resources expected
  by the helper. Review the exact request paths in `tools/hermes_probe.py`.
- Session SQLite and turn-lease metadata. Ownership checks verify PID namespace,
  process start time and a live process rather than treating recent messages as work.

No backend installation, migration or agent deployment is automated. Test the
adapter against a development backend first. If the contract does not match, leave
`hermes.enabled=false` and adapt the helper with fixture-based tests.

The board observes verified states; unknown API activity stays unknown. Token
usage is session-scoped where the backend only supplies session totals. It is not
a live token stream. A polling adapter has latency and disconnects are explicit.

The Mac's Hermes desktop open request does not guarantee selection of an exact
remote session. If native launch fails, the configured web URL is requested.
Container and Hermes controls must be reviewed and confirmed again if stale.

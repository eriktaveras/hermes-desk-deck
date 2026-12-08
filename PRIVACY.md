# Privacy and data boundaries

The companion listens on **127.0.0.1:8790**. It has no analytics or cloud upload.
All integrations are disabled until explicitly enabled in `config.local.toml`.
A missing file leaves the service offline. Browser demo data is synthetic and its
controls simulate actions; it never obtains session data from the real service.

Opt-in integrations may process:

| Integration | Read/displayed metadata | Actions |
| --- | --- | --- |
| Hermes | Session titles, state, profile, usage, verified turn ownership, existing scheduled jobs | Explicitly open desktop client; reviewed/single-use job and run controls |
| Local activity | Local Codex session titles, project paths, lifecycle/tool labels and usage | Explicit Codex thread-open request |
| Herdr | Terminal/session titles, agent state, machine and working directory | Explicit focus/open requests |
| Homelab | Host metrics, container names/status/images/ports and discovered service domains | Explicit URL/SSH open; reviewed start/restart by immutable container ID |
| Shortcuts | Installed shortcut names | Reviewed, explicitly confirmed execution; output is discarded |
| USB | Paired device identity, display state, selected page | Sends only page-relevant metadata and explicit controls |

The local activity observer reads lifecycle metadata from local files, including
session records that may contain conversation text. It does not retain or display
prompts, replies, reasoning bodies or shell command arguments. This integration is
an experimental adapter to app internals, rather than a ChatGPT cloud activity API.

Runtime SQLite stores settings, activity timestamps, alerts and action results on
the local machine. Device captures and logs are written under `runtime/`. These may
contain personal information **after you configure your integrations**. They are
ignored by Git. Stop the companion before deleting its runtime directory to reset
history/settings. Treat screenshots of your live configuration as private.

The Hermes helper executes over your existing SSH configuration. Authentication
material stays on the remote host; the helper uses the existing backend's local
settings to authenticate requests in memory. No private keys, cookies, model API
keys, session secrets or raw conversation messages belong in this repository.
Use SSH key authentication; do not place passwords or tokens in configuration URLs.

State is marked stale when observations expire. Lack of events is never treated as
proof that a turn completed or needs approval. Controls require fresh, exact targets.

The public enclosure deliberately retains the author's engraved name and public
credit. Its 3MF has connection metadata and local source paths removed. Included
screenshots were generated from synthetic demo data in an isolated browser.

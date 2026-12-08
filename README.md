# Hermes Desk Deck

A local desktop control panel for AI agents, apps and a small homelab, built for
the **[Elecrow CrowPanel Advance 7-inch V1.5 / ESP32-S3](https://www.elecrow.com/display/esp-hmi-display/esp32-hmi-display-advance-series.html?idd=5)**. Created by **Erik Taveras**.

English interface · 800 × 480 native LVGL firmware · macOS companion · USB transport

![Browser demo overview with synthetic data](docs/screenshots/overview.png)

## What it does

- **Hermes first:** observes remote sessions, verified active turns, existing scheduled
  jobs and usage metadata through a compatible Hermes backend. Supports reviewed
  run/cron controls with expiring, single-use confirmations.
- **Agent activity:** optional local Codex lifecycle observation and Herdr integration,
  with independent freshness checks, grouped alerts and session details.
- **Desktop controls:** app/folder shortcuts, workspace recipes and reviewed macOS
  Shortcuts. Real commands only run after the corresponding integration is enabled.
- **Homelab:** up to three Linux hosts over SSH, CPU/RAM/disk metrics, container
  status, discovered service links and reviewed start/restart controls.
- **Physical deck:** touch navigation, compact layout, idle/sleep behavior, an original
  animated companion orb, display diagnostics and USB screen capture.
- **Printable enclosure:** engraved bezel, rear tray, desktop stand, fit coupons and
  a slicer project. Download the [STLs and 3MF](hardware/README.md).

This is an experimental community edition. Integrations are **off by default**.
No account credentials, private host addresses, conversations, firmware backups or
personal ChatGPT avatar exports are included. The author's name on the enclosure
and public attribution are intentionally retained.

## Try it without hardware

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/eriktaveras/hermes-desk-deck.git
cd hermes-desk-deck
uv sync
uv run python server.py
```

Open **http://127.0.0.1:8790/?mode=demo**. Demo uses fictional agents and simulated
controls; it does not run commands or connect to agent sources. The live view
starts offline until you configure integrations. Choose another local port with
`DESK_DECK_PORT=8791 uv run python server.py`.

The browser provides configuration, a touch-oriented preview, agent views and
alerts. **It is not a pixel-for-pixel simulator of the native firmware.** Hermes
jobs, detailed Homelab controls and the animated standby companion are native
board features; the browser preview currently has a smaller feature set.

## Configure your integrations

```sh
cp config.example.toml config.local.toml
```

Edit the local file, enable only what you need, then restart the companion.
It is ignored by Git. Do not edit the synthetic test fixture for your actual hosts.

| Section | Requirements |
| --- | --- |
| `hermes` | Linux SSH alias, absolute backend path, backend venv Python, compatible Hermes web/core APIs |
| `homelab` | Up to three SSH aliases; Python 3 on Linux; Docker CLI if container features are desired |
| `local_activity` | Local Codex lifecycle/session metadata under `~/.codex`; opt-in experimental adapter |
| `herdr` | Separately installed Herdr plus `hc` and `herdr-app` on PATH |
| `desktop` | macOS with desired applications installed; allows explicit open requests |
| `shortcuts` | macOS Shortcuts CLI and any required OS permissions |
| `device` | Compatible board and its exact MAC address; enables USB only after pairing |

Hermes is an **adapter to a specific backend shape**, not a universal Hermes plugin.
The remote helper expects `app.config.get_settings`, `app.auth.SessionSigner`, the
backend's local profile/session layout, web cron endpoints, core `/v1/runs` endpoints
and a turn-lease API. Check [the integration contract](docs/HERMES.md) before enabling
it on a different installation. It does not launch a model on the ESP32.

Hermes URLs must work from the remote host; the web URL is also used as a Mac
browser fallback. Use an SSH tunnel or another address reachable from both sides.
Keep authentication in the remote backend and your SSH agent/configuration.

App bundle targets are in `DEFAULT_FAVORITES` in `server.py`; extra apps and workspace
recipes are in `launchpad.py`. The UI can rename and reorder the fixed 12 favorites.
Installing missing apps, arbitrary shell macros and dynamic integration management
are not implemented in this first community release.

## Build and connect the panel

Supported target: **CrowPanel Advance 7 V1.5, ESP32-S3, 16 MB flash, octal PSRAM,
800 × 480 RGB display** ([get the board from Elecrow](https://www.elecrow.com/display/esp-hmi-display/esp32-hmi-display-advance-series.html?idd=5)). Other CrowPanel revisions and ESP32 display boards need
pin/timing changes in `firmware/main/board.c`. Firmware currently uses the original
180° mounting orientation and calibrated physical pixel proportions.

Install **ESP-IDF 5.5.1**, activate its environment, then:

```sh
idf.py -C firmware set-target esp32s3
idf.py -C firmware build
```

A clean build was verified with ESP-IDF 5.5.1 and LVGL 9.1.0. Generated fonts are
checked in; no proprietary app-icon assets or font generation step is required.
The native code uses double buffering and sends page-relevant USB payloads.

Before replacing firmware, **back up your own board**. With the companion stopped
and only one matching WCH board connected, the optional direct-USB tool is:

```sh
uv sync --group hardware
uv run --group hardware python tools/device_flash.py identify
# Substitute the MAC printed by identify, then keep backups private:
uv run --group hardware python tools/device_flash.py backup --mac YOUR_DEVICE_MAC
uv run --group hardware python tools/device_flash.py flash --mac YOUR_DEVICE_MAC
```

`flash` requires the verified full-device backup. `update` writes only the app after
checking the partition layout. `restore` restores the matching original backup.
The tool never erases all flash by default. These direct-USB operations require
exclusive device access; Linux may need a libusb/udev permission rule. No USB or
flash operations are run by the test suite. The public firmware build has not been
flashed onto the author's working board as part of publishing this repository.

Set `[device].enabled=true` and `[device].mac` to your board's MAC in the local
configuration. Start `uv run python server.py` again. The USB handshake rejects
an unpaired board. The initial direct-USB transport targets WCH VID/PID `1a86:7522`;
other USB bridges need an adapter.

## Screenshots

These captures show the **browser preview**, using only synthetic sample data.
They are not photographs or captures of a live configured panel.

| Agent view | Grouped alerts |
| --- | --- |
| ![Synthetic agent activity](docs/screenshots/agents.png) | ![Synthetic alerts](docs/screenshots/alerts.png) |

![Browser shortcut settings](docs/screenshots/settings.png)

Regenerate them in an isolated Chromium instance:

```sh
npm ci
npx playwright install chromium
npm run screenshots
```

## Development and checks

```sh
uv sync --group dev
uv run python tools/check.py
npm ci
npm test
python tools/privacy_audit.py
```

`tools/check.py` selects synthetic configuration, mocks remote/app commands, runs
Python regression tests and compiles/runs the small C presentation tests. A separate
check verifies that default background startup never polls private sources, executes
a command or opens USB. GitHub Actions also builds the firmware.

Source layout: `server.py` companion/API; `hermes_bridge.py` and `tools/hermes_probe.py`
remote Hermes adapter; `homelab.py` host/container controls; `launchpad.py` app recipes;
`local_activity.py`/`agent_monitor.py` optional local lifecycle metadata;
`usb_bridge.py` USB protocol; `firmware/` native LVGL UI; `hardware/` printable parts.

See [PRIVACY.md](PRIVACY.md), [SECURITY.md](SECURITY.md),
[CONTRIBUTING.md](CONTRIBUTING.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
Original code and enclosure exports: [MIT](LICENSE). Font assets retain their
respective licenses. Product names remain the property of their respective owners.

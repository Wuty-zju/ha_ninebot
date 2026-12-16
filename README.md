<div align="center">

# Ninebot for Home Assistant

**Vehicle telemetry, a private ride archive and an optional Home Assistant tool collection.**

English · [简体中文](README_zh.md)

<!-- ha-marketplace:exclude-start -->
[![Release](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2FWuty-zju%2Fha_ninebot%2Freleases%2Flatest&query=%24.tag_name&label=release&color=0ea5e9)](https://github.com/Wuty-zju/ha_ninebot/releases/latest) [![Checks](https://github.com/Wuty-zju/ha_ninebot/actions/workflows/checks.yaml/badge.svg?branch=main)](https://github.com/Wuty-zju/ha_ninebot/actions/workflows/checks.yaml) [![Stars](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2FWuty-zju%2Fha_ninebot&query=%24.stargazers_count&label=Stars&color=f5b301)](https://github.com/Wuty-zju/ha_ninebot/stargazers) [![Downloads](https://img.shields.io/github/downloads/Wuty-zju/ha_ninebot/ninebot.zip?label=Downloads&displayAssetName=false&color=22c55e)](https://github.com/Wuty-zju/ha_ninebot/releases)
<!-- ha-marketplace:exclude-end -->

[Install](#installation) · [Ride history](#ride-history-and-track-synchronization) · [Assistant](#ninebot-assistant) · [Guides](docs/README.md)

</div>

Each Ninebot account has its own vehicles, permissions and local ride archive. Live readings follow the vehicle’s reports. You can browse saved rides locally.

| Choose a release | What you can do |
|---|---|
| [Stable](https://github.com/Wuty-zju/ha_ninebot/releases/latest) · Everyday use | Compare vehicles on [one map](docs/history.md#choose-the-right-view), automate ride receipts and check daily or weekly household totals. |
| [Preview 2.3.13](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.13) · Early access | Keep your vehicles connected with [automatic session renewal](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/guide.md#session-renewal) and retain [ride calendar IDs](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/history.md#retained-calendar) after adding an account again. Ask [why a reading stopped yesterday](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/assistant.md#data-diagnosis), review [one charge](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/guide.md#charge-session) or [open rides offline](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/history.md#portable-rides). [Changes by version](docs/roadmap.md) |

## What you can do

| Where to start | What you get |
|---|---|
| **Device overview** | Battery charge, range, temperature, location and confirmed lock state, according to what the vehicle reports. Use the same entities in dashboards and automations. |
| **Ride history** | Daily and monthly statistics, an optional ride calendar and a local archive that can outlive the cloud’s detailed track. |
| **History map** | Compare up to five saved rides across vehicles and dates. Switch to **Recorded time** to see the positions Home Assistant observed for those vehicles. |
| **Home automations** | Keep a [ride and charging log](docs/guide.md#ride-activity-log), make a [ride yearbook](docs/history.md#ride-yearbook), or read [last month’s charging cost](docs/guide.md#home-charging-cost) from a dedicated plug. |
| **Assistant** · opt-in | Ask about a vehicle’s last reading, a saved ride or the user guide. Choose two to five vehicles for [combined energy and distance](docs/guide.md#household-ride-totals). Each vehicle has its own permission. |

<a id="installation-and-account"></a>
<a id="upgrade-and-development"></a>

## Installation

### Requirements

Home Assistant **2026.1.0 or newer**, a supported 64-bit runtime, and an account with vehicles visible in the Ninebot app. Authentication and live data require internet access. Saved rides can be read locally. The optional native Assistant tools require **HA 2026.11 or newer** and a tool-capable host. [Platform and account requirements](docs/guide.md#requirements)

Service-region and platform coverage are listed in the user guide.

<!-- ha-marketplace:exclude-start -->
<a id="marketplace--home-assistant-202611"></a>

### Marketplace · Home Assistant 2026.11 and newer

[![Open Ninebot in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Wuty-zju&repository=ha_ninebot&category=integration)

In **Settings → Marketplace → ⋮ → Add from link**, connect GitHub if prompted and enter `Wuty-zju/ha_ninebot` as an **Integration**. Install the stable version and open Ninebot's account setup. [Marketplace installation guide](docs/guide.md#install-through-marketplace--ha-202611)

<a id="hacs--recommended"></a>
<a id="hacs"></a>

### HACS on older Home Assistant versions

1. Open **HACS → ⋮ → Custom repositories** and add `https://github.com/Wuty-zju/ha_ninebot` as an **Integration**.
2. Open **Ninebot**, download the stable release and restart when prompted.
3. Open **Settings → Devices & services → Add integration → Ninebot**.

[![Open HACS repository](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Wuty-zju&repository=ha_ninebot&category=integration)
[![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ninebot)

### Manual installation

Download `ninebot.zip` from [the latest stable release](https://github.com/Wuty-zju/ha_ninebot/releases/latest). Extract it into `<config>/custom_components/ninebot/` with `manifest.json` directly in that directory. Restart Home Assistant and add Ninebot from **Devices & services**. The release includes `SHA256SUMS`.

**Trying a preview?** Back up Home Assistant first. If your installer does not list the version you want, use `ninebot.zip` from that release and follow the manual steps above. Keep existing accounts in place. After restarting, check the installed version and open a saved ride.

<!-- ha-marketplace:exclude-end -->

### Upgrading from 2.2

Back up Home Assistant and update the existing account in place. Open a saved ride afterward. If your Assist or MCP client selected **Ninebot tasks**, select **Ninebot** and start a new session. [2.2 → 2.3 upgrade checklist](docs/migration.md#upgrade-from-22-to-23)

### Upgrading from 1.x

The 2.0 refactor introduced a new account model and moved some functions to native Lock entities. Back up Home Assistant and check existing automations against the migration guide. [Migration and rollback](docs/migration.md)

## Add your accounts

Sign in under **Settings → Devices & services → Add integration → Ninebot**. A new account uses **Balanced** polling, shows location and enables controls for eligible vehicles verified at sign-in. In **Configure**, you can turn off location or controls independently and choose which vehicles may receive commands.

**Build a route library.** In **Configure**, turn on **Automatically sync trip details**, then **Automatically scan trip history**. Both start off. From HA 2026.11, the second option appears after you enable the first. The ride calendar and Assistant have separate switches. Battery ratings can stay blank. [Defaults and options](docs/guide.md#options)

<a id="your-ride-history-on-a-map"></a>

<a id="history-events-and-controls"></a>
<a id="history-is-acquired-once-then-reused-locally"></a>
<a id="history-progress-and-local-rate-limiting"></a>
<a id="how-synchronization-progresses"></a>
<a id="live-state-and-history-have-separate-lifecycles"></a>
<a id="recent-ride-follow-up"></a>
<a id="reusing-verified-history-months"></a>
<a id="what-is-saved"></a>

## Ride history and track synchronization

The device page shows today, yesterday, this month and the latest ride. Open the trip card for the current route, distance, duration and energy. Select the date to pick another ride or overlay up to five with **Compare rides**. At an overlap, select by vehicle and departure time. Open **⋯** for the comparison.

| On the ride map | How to read it |
|---|---|
| Saved route | The cursor follows the archive’s sample order. Whole-ride distance, duration and energy stay in view. |
| Recorded time | Move the clock through HA Recorder observations. Each vehicle shows its actual observation time. Gaps remove its marker until another position is available. |
| Current ride and selection | Compare the active ride with the selection of up to five in total. Average speed uses total distance divided by summed ride time. Energy use per kilometre uses total Wh divided by total km. Missing inputs show how many rides contribute. |
| One ride in focus | Keep the current ride to clear the others while preserving its playback position. An endpoint-only record shows the two known positions. |

The library reads the account archive. The same data is available to automations through `ninebot.get_recorded_trips` and `ninebot.get_trip_detail`. [Set up the map and read coverage](docs/history.md)

<a id="optional-assistant--21-preview"></a>

## Ninebot Assistant

Select the data a vehicle may share, then enable **Ninebot** in your Assist host or Home Assistant MCP Server. An external client can use `/api/mcp/ninebot`. For an automation, `ninebot.ask` takes a vehicle and an existing `ai_task` entity. Your host chooses the model.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/assistant-en-dark.svg">
  <img src="docs/assets/architecture/assistant-en.svg" alt="Assist, MCP and AI Task reach the same user and vehicle permission checks; measurements and cited public help take separate paths." width="960">
</picture>

| Question or request | Evidence or decision |
|---|---|
| “How many rides did I take yesterday?” | The selected vehicle’s business date, count, coverage and observation time. Two vehicles with the same name can be distinguished by their HA device reference. |
| “Why is that count missing?” | The check reads the requested metric. A verified closed period takes one local read. An unresolved value can use cited help and, when allowed for this vehicle, sync health. |
| “Save the missing details for these dates.” | The host may preview local gaps or file a bounded application. The requester reviews the range and request budget in Home Assistant before the scheduler starts. |

Precise routes stay in the map and archive. Review the selected scalar values, dates and labels before exposing them to an external model. [Set up Assistant and its permissions](docs/assistant.md)

<details>
<summary>Follow a local read and a reviewed sync request</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/assistant-tasks-en-dark.svg">
  <img src="docs/assets/architecture/assistant-tasks-en.svg" alt="Read a statistic from its archive or submit a bounded task for human review and verified synchronization." width="960">
</picture>

</details>

<a id="controls-confirm-state-through-fresh-observations"></a>

## How it works

Each account has a coordinator for current observations and a scheduler for historical acquisition. Entities share the most recent successful reading in their group. Browsing an archived ride or moving the replay cursor uses local data.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/overview-en-dark.svg">
  <img src="docs/assets/architecture/overview-en.svg" alt="Shared vehicle reads feed Home Assistant entities; the history scheduler commits verified pages and details to a local archive." width="960">
</picture>

On **Balanced**, parked status and battery target 60 seconds. During charging those targets become 15 and 30 seconds, and with active accessory power they become 10 and 30 seconds. Control readback has its own short observation window. [Polling profiles](docs/guide.md#update-speed) · [Architecture](docs/architecture.md)

<a id="privacy-and-data-meaning"></a>
<a id="privacy-and-limitations"></a>

## Your local ride database

SQLite stores each account’s rides, month membership, source evidence and best available track. A verified page and its checkpoint commit together. When a scan resumes it reuses that work. A later server response containing only endpoints can update scalar information while the fuller saved route remains available.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/archive-en-dark.svg">
  <img src="docs/assets/architecture/archive-en.svg" alt="An account retains its SQLite archive across reconfiguration and can migrate selected vehicles through a verified export and import." width="960">
</picture>

The default storage allowance is **100 MiB per account**. Background acquisition shares **60 logical requests per account per hour** by default. Removing an account retains its archive by default. Export one or more vehicles for transfer, or reconnect the same account to resume from its saved records. Keep exports and HA backups private if they include locations. [Backup and restore](docs/guide.md#export-and-import-history-databases) · [Storage contracts](docs/architecture.md#storage-and-integrity)

<a id="choose-what-runs"></a>
<a id="current-data-and-options"></a>
<a id="current-month-source-checks"></a>
<a id="missing-local-detail-originals"></a>
<a id="next-steps"></a>
<a id="support-and-contribute"></a>
<a id="use-the-recorded-information"></a>
<a id="what-changed-in-22"></a>
<a id="whats-new-in-20"></a>

## Documentation and contribution

| Reader | Start here |
|---|---|
| Installing or upgrading | [Everyday guide](docs/guide.md) · [Migration and entity identity](docs/migration.md) |
| Building a dashboard or automation | [Ride history and maps](docs/history.md) · [Assistant reference](docs/assistant.md) |
| Developing or reviewing | [Code and test map](docs/development.md) · [Architecture](docs/architecture.md) · [Contributor workflow](CONTRIBUTING.md) · [Agent handbook](AGENTS.md) |
| Following the project | [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md) · [All documentation](docs/README.md) |

**Downloads** counts downloads of the published `ninebot.zip` assets, including updates and repeat downloads. [How the count is calculated](docs/development.md#package-download-audit)

## License and acknowledgements

Independently maintained under the MIT license. Ninebot and Segway names and imagery belong to their owners. [License](LICENSE) · [Acknowledgements](NOTICE) · [Security reports](SECURITY.md)

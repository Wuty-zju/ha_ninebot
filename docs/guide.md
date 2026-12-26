# Installation and everyday use

[简体中文](guide_zh.md) · [Documentation](README.md) · [History and maps](history.md)

This branch covers the **2.5 preview**. For the current stable release, use the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/guide.md).

## Requirements

| Before installing | Check |
|---|---|
| Home Assistant | **2026.1.0 or newer** on a compatible 64-bit host/container. Use Marketplace on HA 2026.11+ or HACS on earlier supported versions. |
| Vehicle and account | Verify the vehicle appears in the official Ninebot App and you can sign in with a password. |
| Network | The HA host needs internet access to Ninebot's cloud. The verified service is for the mainland China App. |
| Release | Install the [latest stable package](https://github.com/Wuty-zju/ha_ninebot/releases/latest). The [change history](../CHANGELOG.md) lists the features in each version. |

Before updating an existing installation, back up HA configuration and private storage. [Upgrade checklist](migration.md#before-upgrading)

### Update speed

Choose **Very fast**, **Faster**, **Balanced** (default), **Slower** or **Very slow** in Options. The values below are target intervals in seconds; vehicles adjust independently. Status contains SOC, range, locks, charging, ACC and location. Battery contains BMS data. Travel reads the current month summary/list.

| Profile | Parked status / battery / travel | Charging status / battery | ACC active status / battery / travel |
|---|---|---|---|
| Very fast | 15 / 30 / 300 | 5 / 10 | 2 / 10 / 30 |
| Faster | 30 / 30 / 600 | 10 / 15 | 5 / 15 / 60 |
| Balanced | 60 / 60 / 600 | 15 / 30 | 10 / 30 / 120 |
| Slower | 120 / 180 / 1200 | 30 / 60 | 30 / 60 / 300 |
| Very slow | 300 / 600 / 1800 | 60 / 120 | 60 / 180 / 600 |

Vehicle profiles refresh hourly. Higher speed increases cloud requests, subject to shared admission, queueing and server backoff. Status and battery are separate requests; querying SOC or location uses the shared status response. Changing only update speed keeps the session, local archive and entity identities in place. Feature, privacy and authentication changes retain their reload behavior.

## Install through Marketplace — HA 2026.11+

1. As an administrator, in **Settings → Marketplace**, open **⋮ → Add from link** and connect GitHub when prompted.
2. Enter `Wuty-zju/ha_ninebot` and choose **Integration**.
3. Open **Ninebot**, install the stable release and follow the account setup prompt. If HA has already loaded Ninebot, follow the restart reminder in **Repairs**.

[Home Assistant Marketplace instructions](https://www.home-assistant.io/integrations/marketplace/) · [Default catalog request](https://github.com/hacs/default/pull/6217)

## Install with HACS

1. In **HACS → ⋮ → Custom repositories**, add `https://github.com/Wuty-zju/ha_ninebot` as an **Integration**. If HACS applies a country filter, select China or **All**.
2. Open **Ninebot**, download the stable release and follow the restart prompt.
3. Open **Settings → Devices & services → Add integration → Ninebot**.

An update to HA 2026.11 transfers installed projects, custom repositories and update entities to Marketplace. [HACS migration](https://www.home-assistant.io/integrations/marketplace/#coming-from-hacs)

## Install manually

Download [`ninebot.zip` from the latest stable release](https://github.com/Wuty-zju/ha_ninebot/releases/latest/download/ninebot.zip). Extract it so the manifest is at `<config>/custom_components/ninebot/manifest.json`. Restart Home Assistant and add Ninebot from **Devices & services**. The ZIP includes the dashboard assets and translations. [Release notes and checksum](https://github.com/Wuty-zju/ha_ninebot/releases/latest)

## Update an installed integration

1. Back up HA. Choose the intended release in **Settings → Updates**, in HACS, or from GitHub for a manual install. Enable pre-releases only if you want to install a preview.
2. For a manual update, replace the Ninebot integration folder with the complete package. Follow the HA restart prompt.
3. Confirm the running version and vehicle on **Devices & services → Ninebot**. Reload dashboard clients after updating the bundled card. Continue using the existing account entry and archive.

[Upgrade and rollback](migration.md) · [Marketplace updates](https://www.home-assistant.io/integrations/marketplace/#keeping-installations-up-to-date)

## Add accounts and vehicles

Use the account and password from the official App. The setup form currently offers password sign-in. Newer HA versions open account options after verification. Older supported versions include feature selection in the same wizard. The password is used during authentication. Protect the resulting local sessions and any HA backups that contain them.

Each entry represents **one account** and owns a separate archive. Add another Ninebot entry for a second account. A physical vehicle shared between accounts can appear as a separate device under each account. Confirm the account when choosing devices for [history](history.md#add-the-history-map), [controls](#controls-and-confirmation) and [Assistant](assistant.md#enable-it).

The entry title uses the reported `username：account` when available and preserves any title you have set. Use **Reconfigure** to update that account. [Login troubleshooting](#login-fails-before-the-account-is-added)

### Session renewal

Open **Settings → Devices & services → Ninebot → Configure** on the account. Each **Automatic session renewal** option shows how early to renew. The hint below the selector shows the interval for the saved setting, using a 30-day session as an example. All vehicles on the account share one renewal. Vehicle update speed stays the same.

| Setting | Start checking for renewal | Example for a 30-day session |
|---|---|---|
| Faster | 10 days before expiry | Around day 20 |
| Default | 8 days before expiry | Around day 22 |
| Slower | 7 days and 1 minute before expiry | Just before day 23 |

The first normal request in the window triggers renewal. The actual expiry comes from the service. Shorter sessions can have a shorter lead time. Existing accounts use **Default** until you choose another setting.

Under the selector, check the current expiry, the next renewal window and the time and result of the last automatic and manual attempts. Times use the Home Assistant time zone. Reopen the form for a fresh snapshot. A dash means no observation is available. The integration starts tracking attempts with 2.3.16.

**The window opened but no renewal appears.** Check for the next regular account request. If the service declines an early renewal, Ninebot can defer another automatic attempt while the current session remains safe to use. Changing profiles preserves that delay for the current session. If HA requests reauthentication, sign in to the same account.

To check what changed, open the account menu and select **Download diagnostics**. In `session_renewal`, compare `previous_expires_at` and `renewed_expires_at` under `automatic` or `manual`. Times in the file use UTC. A failed attempt keeps the last successful time in `last_success_at`. For example, if a manual refresh succeeds after an automatic failure, the automatic record still shows the failure. The two records survive a restart and are cleared when you remove the account.

To refresh now, select **Renew credentials once after saving** near the bottom of the form, just above the diagnostics option. Finish any remaining steps and save. Check Home Assistant notifications for the result. The box clears on the next visit. A recent successful renewal covers requests made within a minute. Saving again cannot bypass a retry delay or rate limit.

Opening settings or downloading diagnostics reads local data only. Reusing a recent success or waiting for a retry leaves both records unchanged.

If Home Assistant asks you to sign in again, open **Settings → Devices & services → Ninebot → Reauthenticate** on the existing account and use the same account as before. Keep the entry to preserve your device settings and local history.

## Entities and data

Available fields depend on the vehicle model, permissions and cloud reports. Standard entities are enabled and visible when their feature is active. Additional diagnostic entities follow their display option; events and calendars have separate switches. Existing user-disabled or hidden choices are retained.

| Group | Available information | Meaning and limits |
|---|---|---|
| Vehicle | Main battery SOC, precise/estimated/AI range, charging, power, ACC, battery presence, service status | Three range fields stay separate; AI range is diagnostic. ACC on does not prove movement. |
| Battery | Voltage, temperature, cycles/support, charging power, health score, pack identity/count/type, Find My support | Main battery SOC describes the propulsion battery. Health score is not SOH; 0 can mean not supported. |
| Communication | Emergency communication battery SOC | A separate percentage sensor; it does not replace the vehicle's main battery indicator. |
| Location and image | Device location tracker, vehicle image | Two valid fresh coordinates are required; no unverified coordinate conversion. The image is diagnostic. |
| Rides | Today/yesterday/month totals, last-ride metrics, monthly list coverage | Completeness is checked per metric. Missing evidence is not silently converted to zero. |
| History | Sync state, month-scan progress, saved-detail progress, last successful sync | These are different scopes; 100% saved discovered details does not prove full cloud history. |
| Controls | Vehicle/seat locks and retained remote buttons | Enabled controls, an allowlist and authorization required; see below. |
| Native HA | Ride calendar, vehicle/trip events, query Actions, statistics import | Historical lists and tracks are not expanded into hundreds of entities. |

Durations retain native seconds and suggest **hours with four decimals** through HA's native conversion. Distance/range and Wh/km suggest one decimal; energy and maximum speed suggest integers. Presentation rounding does not round archived source facts. HA user overrides take precedence. Rated battery V/Ah produce a specification in kWh, not measured capacity or health.

Cycle counts display not supported only when the cycle-support flag explicitly says so; unknown support stays unknown. Missing odometer is not reported, without invented distance. English and Simplified Chinese are the primary documentation languages; shipped entity/settings labels cover additional locales with English fallback for some longer text.

Daily statistics can repair a capped current-month ride index even with historical detail synchronization off. Only enabled daily consumers request this list-only repair: at most one page per 60-second repair opportunity, sharing the hourly history budget and pause/backoff. At month rollover it may also repair the adjacent month. Saved complete indexes are reused; this does not fetch details or tracks or enable full-history scanning.

## Dashboard organization

| Purpose | HA view | Data source |
|---|---|---|
| Find a vehicle now | A Map card with its device tracker | Latest allowed vehicle coordinates |
| Compare saved rides | Ninebot ride history card with one or more device IDs | Private archive, route selection and sample replay |
| Follow longer trends | Statistics graph or calendar | Imported daily/monthly aggregates or dated trips |

Turn on **Show vehicle location** for maps. The archive card can target a device directly while its calendar is disabled. [Card setup](history.md#add-the-history-map)

Create a **Sections** dashboard view and group entities by purpose. Numeric entities retain their sensor type and statistics. On HA 2026.11+, **Automatic section → Device / Entities** can generate a section for a vehicle or a selected set of entities; earlier versions can use manual sections and native cards.

| Section | Suggested content | Native presentation |
|---|---|---|
| Vehicle now | Main SOC, range, charging, vehicle/seat locks | Tile / Entities; open more-info when needed. |
| Month / Today / Yesterday / Last Ride | Distance, count, duration, energy, average consumption and recent speeds | One Entities card or subsection per period; retain units and history. |
| Local history | Ride calendar and imported day/month statistics | Calendar / Statistics graph; query full lists and tracks on demand. |
| Location | Current device location | Map; recorded position history follows Recorder retention. |

Copy IDs from your own entity picker. HA computes display names from registry context. These are synthetic placeholder IDs; existing entities do not need renaming:

```yaml
type: sections
sections:
  - type: grid
    cards:
      - type: heading
        heading: Vehicle
      - type: tile
        entity: sensor.my_vehicle_battery
  - type: grid
    cards:
      - type: entities
        title: Today
        entities:
          - sensor.my_vehicle_today_mileage
          - sensor.my_vehicle_today_ride_count
          - sensor.my_vehicle_today_duration
```

HA manages the standard regions on a device page. Dashboard sections provide independent grouping while preserving unique IDs, Recorder history and event semantics. The native Map does not read arbitrary archived polylines directly; see the [local history guide](history.md) for historical queries and the bundled replay card. These cards use existing states and local history without extra vehicle queries.

## Options

Open **Settings → Devices & services → Ninebot → Configure**.

| Option | Default / range | Effect |
|---|---|---|
| Update speed | Balanced; five profiles | Per-vehicle/group targets adapt to charging and ACC. Polling-only changes reuse the runtime. |
| Show vehicle location | On | Allows location display/track responses; preserves an existing explicit off choice. It does not add a separate high-precision cloud request. |
| Vehicle events (Beta) | On | Trip reports/completion and concrete vehicle transitions; turning off preserves entity identity and re-enabling establishes a silent baseline. |
| Ride calendar (Beta) | Off for new accounts | Browse saved rides by date. Turning it off preserves rides and tracker settings. [Adding an account again](history.md#retained-calendar) |
| Automatically sync trip details (Beta) | Off for new accounts; existing choices retained | Stores private historical details/tracks and enables budgeted acquisition. Review location/backup implications. |
| Automatically scan trip history (Beta) | Off for new accounts; existing choices retained | Starts/resumes first discovery and later incremental work when preservation is enabled. |
| History storage limit (Beta) | 100 MiB/account; 32–2048 MiB | Quota exhaustion pauses writes and retains readable records; lowering the limit does not delete history. |
| History request budget (Beta) | 60/account/hour; 0–120 | Shared logical month/detail calls; not a request for upstream permission. Transport retries are outside this counter. Enter 0 to remove the hourly quota (not recommended); serialization and upstream backoff remain active. |
| Controls + allowed vehicles | On for vehicles verified at sign-in for a new account | The first settings on the page: adjust controls and the account vehicle selection in the native multi-select dropdown. Existing choices are preserved; vehicles added later are not silently allowed. Disabling controls retains the selection. History synchronization permissions are separate. |
| Keep local history database (Beta) | On | Retain account history on removal and reconnect it on same-account sign-in. |
| Nominal battery parameters | Off | Voltage and capacity start empty, can be filled independently or cleared, and produce rated energy only when both are present. A failed save keeps the edit pending and reports a storage Repair; save again after resolving it. Retired low-confidence SOC estimators remain removed. |
| Configure Ninebot Assistant (per-vehicle setup in 2.2.9+) | Off, no vehicle access | Enable Assistant for the account, then choose allowed reads and history task access for each vehicle. [Setup and privacy](assistant.md) |
| [Automatic session renewal](#session-renewal) | Default, 8 days early for a normal session | The first regular request in the window renews the account for all its vehicles. |
| Renew credentials once after saving | Unchecked | Applies to this save only. See the HA notification and renewal history. |
| Show diagnostic entities | Off | Bounded parsed current information for investigation; no extra polling or public raw-data dump. |

On HA 2026.11+, allowed vehicles appear when controls are enabled; automatic history scan, capacity and request-budget fields appear when automatic detail synchronization is enabled. Hidden settings retain their previously saved values. Earlier HA versions show the same fields directly. Archive management and retention remain available independently.

With the default policy, charging targets status/battery at 15/30 seconds; ACC activity targets status/battery/travel at 10/30/120 seconds. New charge transitions, external unlocks and stops open finite observation windows. ACC indicates activity; power alone does not prove movement.

After activity stops, up to six current-month summary checks help settle recent trips. They reuse in-flight reads and never download old trip details. Existing lock confirmation and follow-up stay independent; a control command is never automatically repeated.

Periodic reads use local admission budgets: one per second per account with a burst of three, and two per second across accounts with a burst of six. Requests are fairly deferred under pressure. These are local scheduling protections; bootstrap, explicit queries, controls and the separately budgeted history worker retain their own bounded paths. Upstream retry instructions take precedence. Diagnostics distinguish target intervals, observed intervals, queue delays and deferral reasons.

Requests are demand-aware, account-budgeted and shared when identical reads are in flight. Status, battery and travel have separate freshness and failure/backoff state. Unload/reload cancels work; a cache read does not become a new measurement.

## Controls and confirmation

Vehicle **unlock** requests remote start; **lock** requests remote stop. The vehicle/cloud decides its motion/P requirements. HA does not disable remote stop by guessing whether the vehicle is moving. Seat unlock releases the latch so the cover can be opened by hand; seat locking is manual only. The retained buttons use the same executor as the Lock entities.

Each explicit request sends one command, never an automatic replay. Up to sixteen fresh status reads over fifteen seconds check the target and publish a confirmed transition immediately; a bounded follow-up at 10/20/25 seconds can observe automatic relocking. The whole follow-up ends within 30 seconds or earlier on errors/unload/new commands. Confirmation uses fresh cloud observations; pending/unconfirmed/failed results are kept distinct. A new command can replace the previous confirmation observer; only command transmission is serialized.

If a seat-unlock command is accepted but no unlock is observed, the message is “Unlock command sent. Check the seat compartment.”

After a verified seat unlock, its Lock display remains unlocked for at least five seconds while status queries continue. The `Reported latch state` attribute and vehicle state events retain the actual reported state throughout this display window. After five seconds, the Lock follows the latest valid latch reading. A separate status observation runs about once per second for fifteen seconds, then at 20/30/45/59.9 seconds, ending within sixty seconds. Missed read slots are skipped rather than sent in a burst.

The reported latch can reset while the compartment lid remains open. Existing data does not provide an independently verified lid-open/closed field, so the integration does not infer lid position or create a lid-state entity. The five-second display window does not prove the lid is open. New commands, unloading, authentication loss, rate limits and read errors stop the follow-up.

History sync and pause appear in device diagnostics. Sync also resumes a paused task; icons and the synchronization-state attribute distinguish running, paused and budget-wait states. History status, last successful sync and parsed raw views appear only with diagnostic entities enabled; the calendar has its own switch. Diagnostic classification does not exclude Recorder; configure Recorder filters if needed.

<a id="charge-alert"></a>

## Charge alerts

Choose a target and an action, such as a Companion notification. Select the main battery level and charging sensor from the same vehicle. A rise from below the target to the target or higher starts the alert. Home Assistant checks the charging state and reads the battery level again before running your action. [Import the charging blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.32%2Fblueprints%2Fautomation%2Fninebot%2Fcharge_target.yaml)

For a notification, use `Current charge: {{ current_pct | round(1) }}%` in its message. When charge crosses the target, the automation allows up to 30 seconds for the charging sensor to turn on and checks the battery level again. One observed charging session sends one alert. A confirmed 30 seconds off arms the next session. Startup or a return from an unknown battery level waits for a new crossing. The automation uses local entity updates.

<a id="charge-ready"></a>

### Get a notification when the vehicle has enough charge for the round trip

From 2.5.5, go to **Settings → Automations & scenes**, create an automation and add the Ninebot **Charge and range targets reached** trigger. Pick the vehicle, set the full distance, reserve and main battery target, then choose an action such as a phone notification. The example requires a 24 km round trip, 8 km in reserve and at least 80% charge. Either reading can reach its target first.

For YAML, replace `YOUR_VEHICLE_DEVICE_ID` with the vehicle's Home Assistant device ID.

```yaml
triggers:
  - trigger: ninebot.charge_ready
    options:
      device_id: YOUR_VEHICLE_DEVICE_ID
      distance_km: 24
      reserve_km: 8
      target_percent: 80
actions:
  - action: persistent_notification.create
    data:
      title: Charge and range targets reached
      message: >-
        Battery {{ trigger.battery_soc_percent }}%, reported range {{ trigger.precise_range_km }} km.
        Margin after the trip and reserve is {{ trigger.margin_km | round(1) }} km.
```

Home Assistant subscribes to the vehicle's shared status updates. While charging, it must first see a shortfall, then see both targets met on one fresh update. In the example, 32 km and 80% qualify. It fires once per observed session and resets on a confirmed stop. Starting, reloading or reconnecting above the targets sends no catch-up alert. Use the [departure check](#departure-plan) to check now.

The action can also read `trigger.received_at` (receipt time), `trigger.device_id` and all three targets. Reported range is an estimate and varies with riding conditions.

### Charging receipts

Turn on vehicle events in the account options to receive a receipt when Home Assistant observes a complete charging session. Import the blueprint, select the **Vehicle state event** for your vehicle, then choose your notification action. Automations can also listen for `ninebot_charge_receipt` and filter on the event entity ID. [Import the charging receipt blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.51%2Fblueprints%2Fautomation%2Fninebot%2Fcharge_receipt.yaml)

For example, two charging transitions observed 48 minutes apart, from 42% to 80%, produce a 48-minute receipt with a change of +38 percentage points. Use `receipt.observed_duration_s`, `receipt.start_percent`, `receipt.end_percent` and `receipt.change_percentage_points` in your notification template. A missing level leaves the change empty. Connecting or unplugging can precede the next poll. Following a restart, ownership change or interrupted status stream, receipts resume with the next fully observed session.

<a id="charge-progress"></a>

### How long has this charge been running?

Enable vehicle events before plugging in. Open **Developer tools → Actions → Ninebot → Get charging session report**, choose a vehicle and turn on **Show current charging progress**. Leave the meter, dedicated plug and end time fields unset.

```yaml
action: ninebot.get_charge_report
data:
  device_id: YOUR_VEHICLE_DEVICE_ID
  current: true
response_variable: charge
```

If Home Assistant observes charging start at 40% and receives a 58% reading 35 minutes later, `session.observed_duration_s` is 2100 and `session.change_percentage_points` is 18. The clock stops at `received_at` until a new status arrives. A missing SOC leaves the change unknown. Zero is a valid reading.

| `status` | What you can use |
|---|---|
| `charging` | Observed start and duration, plus the change when both readings exist. |
| `start_unobserved` | Charging is active. Home Assistant joined mid-charge, lost continuity or had no event observer. Use the current level if available. |
| `not_charging` / `not_reported` | The charging flag is off or missing, respectively. |
| `unavailable` | No valid recent status. Wait for the next successful update. |

Only `charging` has a `session`. Users with restricted access need the battery level, charging sensor and vehicle event. The report reads local observations without polling or requesting plug history. For measured energy, turn off the current-progress option after charging stops.

<a id="charge-session"></a>

### How much electricity did one charge use?

Enable vehicle events for the account. After Home Assistant observes charging start and stop, run **Ninebot → Get charging session report** (`ninebot.get_charge_report`) in **Developer tools → Actions**. Choose the vehicle. For a wall reading, select a cumulative energy **sensor** in Wh or kWh and confirm the plug served only this vehicle. Leave the switch off for a shared plug, even if both vehicles belong to you.

The report separates the main battery level (SOC) from electricity drawn at the wall. For example, a change from 20% to 23% in 90 seconds is **+3 percentage points**. If the plug recorded 200 Wh five seconds after the start and 242 Wh five seconds before the end, the measured result is **0.042 kWh over 80 seconds**. The two five-second margins remain outside the measurement. Neither charging losses nor battery capacity can be derived from these two figures alone.

| What happened | What the report shows |
|---|---|
| Charging stopped and restarted | Each fully observed pair has its own receipt. A new start clears the previous pair from the Action. A restart, reload, lost ownership or a break in status observations discards an unfinished pair. `no_complete_session` means there is no matching receipt in memory. |
| A battery level is missing | The missing level and change stay empty. Duration and verified plug usage are independent. |
| No plug, shared plug or unknown load | Vehicle observations only. The Action skips the meter query. |
| Missing, unavailable or sparse readings | No kWh total. Check Recorder history for the plug. Two valid readings with the same cumulative value can confirm zero. |
| The meter fell, reset or changed units | No subtraction across the break. A later increase cannot repair the gap. The [monthly dashboard](#home-charging-comparison) uses a separate hourly series. |

`session` contains the receipt fields above. `outlet` includes `status` and `kwh`. A measured interval also reports its source unit, reading count, first and last timestamps, offsets and longest gap. Automations can pass the receipt’s `ended_at` including its time zone to match that session. The Action reads the latest completed pair since setup. It does not start a cloud refresh.

**Add a card** · [Import the template blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.11%2Fblueprints%2Ftemplate%2Fninebot%2Fcharge_session.yaml). Add the following item to your `template:` list. Use the imported file path and replace both entity IDs. Choose the **vehicle state event** and a cumulative energy meter. Set `dedicated` to `true` only for an exclusive plug.

```yaml
template:
  - use_blueprint:
      path: Wuty-zju/charge_session.yaml
      input:
        vehicle_event: event.my_bike_vehicle_event
        meter_entity_id: sensor.garage_plug_energy
        dedicated: false
    name: Ninebot last charging session
    unique_id: ninebot_last_charging_session
```

Reload template entities. Paste the [native Markdown card](../examples/home-charging/session.yaml) into a manual dashboard card. It updates on the next complete `ninebot_charge_receipt` and shows the date of the last report, including during a later charge. For another vehicle, use a distinct name and unique ID, then update the sensor ID in the card. Grant access to the resulting sensor only to people allowed to see both data sources.

<details>
<summary>How the plug interval is checked</summary>

Recorder must contain at least two actual updates inside the observed session, in time order. Each edge must be within two minutes or one quarter of the duration, whichever is shorter. Gaps over five minutes, invalid readings and sessions longer than 24 hours suppress the energy value. Use a `total` or `total_increasing` energy sensor with one consistent unit. The Action never fills gaps with a previous state or a power estimate. A late Recorder update can be checked by running the Action again before the next charge.

</details>

<a id="ride-activity-log"></a>

### Keep a ride and charging log in Activity

Enable **Vehicle events** in the Ninebot account options, then import the automation blueprint and choose one vehicle and a message language. After you enable the automation, **Activity** shows a receipt for each new confirmed ride and each charging session observed from start to finish. Use **Sources → Add target** to select the vehicle or its ride and vehicle-state event entities. [Import the ride and charging log](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.85%2Fblueprints%2Fautomation%2Fninebot%2Fride_activity_log.yaml) · [Home Assistant Activity](https://www.home-assistant.io/integrations/logbook/#custom-entries)

Each receipt shows the available measurements, including any measured zero. Activity dates it when Home Assistant adds it and applies the configured Recorder retention period. Open the Ninebot archive for ride times or corrected details.

### Battery check before departure

Choose a vehicle, a departure time, weekdays and a main battery target. The blueprint runs your chosen action when the latest reading is below the target. At 60% with a target of 80%, the shortfall is 20 percentage points. Set a Companion notification as the action to receive a reminder. [Import the departure check](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.64%2Fblueprints%2Fautomation%2Fninebot%2Fdeparture_charge.yaml)

To check on your way out, add a **Tag** under **Additional triggers** and choose the NFC tag by the door. Scanning it with the Companion app runs the same check on your selected weekdays. Leave the extra triggers empty for a schedule-only reminder. [Set up a Home Assistant tag](https://www.home-assistant.io/integrations/tag/)

Automations can also call `ninebot.check_charge_target` with a vehicle device ID and `target_percent`. It reads the existing status in Home Assistant. The response distinguishes a missed target, a reached target, missing main battery data and an unavailable reading. `received_at` is when Home Assistant received the status. A missed or expired reading leaves the reminder silent.

<a id="trip-range-check"></a>

### Compare a route with the reported range

Before a 24 km journey, you might want 8 km of range left at the end. In **Developer tools → Actions**, select **Ninebot: Check trip range**, choose the vehicle and enter those distances. With a fresh precise range of 40 km, the result is `within_reported_range` and `margin_km: 8`. A negative margin returns `exceeds_reported_range`. The comparison uses the vehicle’s latest precise range and receipt time. Riding conditions can change the actual range.

```yaml
action: ninebot.check_trip_range
data:
  device_id: YOUR_NINEBOT_DEVICE_ID
  distance_km: 24
  reserve_km: 8
response_variable: trip_range
```

Use `state` before displaying a margin. A missing precise reading (`not_reported`), an expired status (`stale`) or an unavailable vehicle reading (`unavailable`) leaves the margin empty. Home Assistant reads its local status once. The caller needs read access to the vehicle’s precise range sensor.

<a id="compare-trip-range"></a>

### Which vehicle has the range for this trip?

Starting in 2.5.0, select **Ninebot → Compare vehicle ranges** in **Developer tools → Actions**. Choose two to five vehicles. Enter the **whole distance**, including the return leg if needed, and how many kilometres you want left on arrival. The comparison reuses each vehicle’s last successful status. It makes no cloud requests and needs no location access.

```yaml
action: ninebot.compare_trip_range
data:
  device_id: [FIRST_DEVICE_ID, SECOND_DEVICE_ID]
  distance_km: 24
  reserve_km: 8
response_variable: comparison
```

| Reported precise range | Margin after 24 km and 8 km in reserve | Result |
|---|---|---|
| 32 km | 0 km | Meets the requested reserve exactly |
| 28 km | −4 km | Falls short by 4 km |
| Stale or missing | Unknown | Check the last observation or wait for an update |

`vehicles` preserves the selected order. Each row includes the HA device ID, `received_at`, `state`, `precise_range_km` and `margin_km`. The integration uses only the precise estimate. A failed status read, an expired reading or a missing estimate leaves both distances empty. The caller needs access to the precise range sensor on **every** selected vehicle.

The [departure automation blueprint](../blueprints/automation/ninebot/trip_range.yaml) lets you choose a trigger and an action for each outcome. For example, check at 07:30 or when you scan a tag. Use `comparison.any_within_range` in your own script with the same three outcomes.

| Value | Meaning |
|---|---|
| `true` | At least one reading covers the distance and reserve. `within_count` counts the matches. |
| `false` | All vehicles have a current reading and every one falls short. |
| `null` | No match is confirmed and some readings are missing. `known_count` counts usable readings. |

The readings can be from different times. Check the age of each estimate and allow for riding conditions.

<a id="departure-plan"></a>

### Require both range and battery level

From 2.5.3, add `target_percent` to either `ninebot.check_trip_range` or `ninebot.compare_trip_range`. Each vehicle uses the precise range and main battery level from one status update. Both sensors must be readable. Omit the field to keep the range-only check and its permissions.

```yaml
action: ninebot.compare_trip_range
data:
  device_id: [FIRST_DEVICE_ID, SECOND_DEVICE_ID]
  distance_km: 24
  reserve_km: 8
  target_percent: 80
response_variable: comparison
```

| Precise range | Main battery | `meets_plan` | Reason |
|---|---|---|---|
| 32 km | 79% | `false` | One percentage point below the target |
| 31.9 km | 90% | `false` | 0.1 km short |
| 32 km | 80% | `true` | Both thresholds met |
| 32 km | Missing | `null` | Waiting for a valid battery level |

With only the first two vehicles selected, `any_within_range` is true and `any_meets_plan` is false. Check `any_meets_plan` for a combined decision. It stays unknown when no match is confirmed and at least one vehicle remains undecided. `matching_count` counts confirmed matches. Each row includes `battery_soc_percent` and the shortfall in percentage points, `remaining_to_target_pp`. A known failure on either measurement rules that vehicle out.

In the [automation blueprint](../blueprints/automation/ninebot/trip_range.yaml), set **Minimum main battery level** to 1–100%. Set it to 0 for the original range-only behavior. A match describes the last reported values. Check the vehicle and riding conditions before leaving.

<a id="calendar-departure"></a>

### Check before a calendar event

[Import the departure blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.5.6%2Fblueprints%2Fautomation%2Fninebot%2Ftrip_range.yaml) from v2.5.6. Home Assistant stores a separate copy of imported blueprints. Re-import yours to get single-vehicle checks, optional conditions and queued runs. Review the automations that use it before replacing a local copy.

1. Select **one to five vehicles** and enter the trip distance and reserve. Set a minimum charge if needed. One device calls `ninebot.check_trip_range`. Two to five call `ninebot.compare_trip_range`. Both read cached status.
2. Under **When to check**, select the start of an event on your personal calendar. Set the offset to **30 minutes before**. A ride at 00:20 runs the check at 23:50 the previous day. Use a planning calendar here. The Ninebot calendar contains rides you already took.
3. For a shared calendar, add a **Template** under **Additional conditions**. With a calendar trigger, `{{ not trigger.calendar_event.all_day and trigger.calendar_event.summary == 'Ride' }}` selects timed events titled *Ride*. Leave conditions empty for an unfiltered trigger.
4. Choose what happens when a vehicle qualifies, every vehicle falls short, or a decision needs another reading. For example, send a notification with `{{ ready_device_ids | count }} ready · {{ unknown_device_ids | count }} awaiting data`.

The lists hold device IDs in selection order, so two vehicles can share a name. A match still runs the first action if another vehicle lacks a reading. `readings` contains one row per vehicle. `comparison` holds the original action response. Times, event descriptions and locations stay out of the Ninebot action.

[Home Assistant checks calendars periodically](https://www.home-assistant.io/integrations/calendar/). Schedule a test well before the alert time. Simultaneous runs queue in order. A cancellation after HA schedules the alert may still produce a reminder.

<a id="charging-history"></a>

### View a charge at home

In **History**, select the vehicle’s charging state, main battery level and reported charging power. Set the date and zoom into one session. The graphs share a time window so you can see when the battery reading rose and when the power reading changed. To keep that view, add a **History graph** card and select the same entities. [Home Assistant History](https://www.home-assistant.io/integrations/history/) · [History graph card](https://www.home-assistant.io/dashboards/history-graph/)

If the charger has a dedicated energy-monitoring plug, add its cumulative kWh reading. For example, a rise from 1.84 to 2.12 kWh means the socket supplied 0.28 kWh between those two observations. Check for meter resets and other loads before attributing that difference to a charge. A monthly Utility Meter can track the socket from its first full billing period. The vehicle’s ride energy in Wh measures a separate part of the journey. [Utility Meter](https://www.home-assistant.io/integrations/utility_meter/)

<a id="home-charging-cost"></a>

### Last month’s charging cost

Select the cumulative Wh or kWh sensor of the plug dedicated to your charger. If the plug also has a cumulative monetary sensor, select it and enter the currency used throughout the month. It can record time-of-use rates and credits. With a single tariff you can leave the cost sensor empty and enter the price per kWh. Import the blueprint, save the script and run it as a Home Assistant administrator. The reporting month follows your Home Assistant time zone. [Import the charging cost blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Fscript%2Fninebot%2Fhome_charging_estimate.yaml) · [Recorder statistics](https://www.home-assistant.io/actions/recorder.get_statistics/)

| Cost source | Example for 0.28 kWh at the socket | Result |
|---|---|---|
| Recorded cost for this plug | A charge of 0.10 CNY and a credit of 0.06 CNY | `recorded_charging_cost` = 0.04 CNY |
| Fixed price for the month | 0.28 kWh × 0.62 CNY/kWh | `estimated_energy_cost` = 0.1736 CNY |

Recorder needs an opening reading and an unbroken sequence of hourly totals. Energy and cost have separate coverage. A gap in the cost history leaves that amount unknown and preserves any complete energy reading. The recorded amount can be zero or negative. A plug that reconnects after midnight may report some use in the next month. A month boundary between Recorder’s hourly buckets returns `unavailable_hour_alignment`.

To receive a monthly receipt, run your saved script after the first hour of the new month. Under **Action when the report is ready**, choose a phone notification and use this message. The plug reports electricity drawn from the wall. The vehicle records ride energy separately in Wh.

```jinja
{% if report.status == 'recorded' %}
  Recorded charging cost · {{ report.recorded_charging_cost | round(2) }} {{ report.currency }}
{% elif report.status == 'estimate' %}
  {{ report.recorded_wall_energy_kwh }} kWh · {{ report.estimated_energy_cost | round(2) }} {{ report.currency }}
{% else %}
  Charging cost unavailable ({{ report.status }}).
{% endif %}
```

<a id="home-charging-comparison"></a>

### Last month’s rides and home charging

A native Markdown card puts the selected vehicles’ ride energy (Wh) beside the plug’s measured electricity (kWh). Both cover the previous Shanghai calendar month. When only some vehicles have energy data, the card labels their subtotal. The two sources measure energy at different points. Measuring charging losses would also require the energy delivered to the batteries.

1. Import or re-import the **home charging** script blueprint. Create a script from it, select the vehicles and the plug’s cumulative energy sensor, then save the script. Choose **Only the selected vehicles** if those chargers had exclusive use of the plug that month. Two vehicles taking turns on one plug share one reading. You can leave the tariff fields empty. [Import the script blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Fscript%2Fninebot%2Fhome_charging_estimate.yaml)
2. Import the **household charging month** template blueprint. Add the following to `configuration.yaml`, appending to the existing `template:` list when present. Substitute your saved script’s entity ID and the blueprint path shown in HA. Reload template entities under **Developer tools → YAML**, or restart HA when first enabling the Template integration. [Import the sensor blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Ftemplate%2Fninebot%2Fhome_charging_month.yaml) · [HA template blueprints](https://www.home-assistant.io/integrations/template/#using-blueprints)

```yaml
template:
  - use_blueprint:
      path: Wuty-zju/home_charging_month.yaml
      input:
        report_script: script.family_charging
    name: Ninebot home charging month
    unique_id: ninebot_home_charging_month
```

3. On a dashboard, choose **Edit → Add card → Manual** and paste the card YAML. Replace the sensor ID if you renamed it. The report refreshes at startup, on template reload, at Shanghai month rollover and daily at 01:15 HA local time. Opening the card reads the saved report. Grant dashboard viewers access to the entity if they should see these household totals. [Copy the native card](../examples/home-charging/dashboard.yaml)

| Observation | What appears on the card |
|---|---|
| One day is missing hourly totals | The affected dates and number of fully recorded days. A 29/30 month has no whole-month plug figure. The ride total stays visible. |
| Other devices used this plug, or its use is uncertain | **Whole plug**. The reading includes all loads and is never divided between vehicles. |
| The meter reading dropped or reset | A continuous Recorder sum can still measure the month. A decrease in that sum or a missing opening reading withholds the plug total. After a meter replacement, verify the statistic’s identity and continuity. |

Coverage counts days with 24 numeric Recorder hours. An unchanged reading can represent an idle plug or a device that stopped reporting. Check its availability history to distinguish them. [Recorder statistics](https://www.home-assistant.io/actions/recorder.get_statistics/)

<a id="monthly-distance-goal"></a>

## Check a monthly distance goal

Set a kilometre goal for one vehicle. The script compares it with the latest monthly distance in the local archive and returns the kilometres remaining at the time of that reading. Choose this or last month in Shanghai time. An old reading retains its date, and a closed month with no later observation is marked as awaiting confirmation. [Import the monthly distance goal blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.75%2Fblueprints%2Fscript%2Fninebot%2Fmonthly_distance_goal.yaml)

You can run the saved script from an automation or from **Perform action** in iOS Shortcuts. To display the current month on a dashboard, add a native Gauge card, choose the vehicle’s **Current month distance** sensor in kilometres and set the gauge maximum to your goal. [Gauge card](https://www.home-assistant.io/dashboards/gauge/) · [Companion Shortcuts](https://companion.home-assistant.io/docs/integrations/siri-shortcuts/#perform-action)

<a id="household-ride-totals"></a>

## Add up a household’s rides

In **Developer tools → Actions**, choose **Ninebot: Household ride totals**. Select one to five vehicles and a day, week or closed calendar month. The default is last Monday through Sunday in Shanghai. The action reads each selected vehicle’s local archive once. Vehicles may belong to different Ninebot accounts you can access.

```yaml
action: ninebot.get_household_statistics
data:
  device_id:
    - <first HA vehicle device ID>
    - <second HA vehicle device ID>
  period: last_month
response_variable: riding
```

Use `riding.totals` in a notification or shortcut. If one vehicle lacks energy data, its distance can still contribute to the total distance. Total energy then stays unknown, and `known_vehicles.energy_wh` shows how many vehicles have energy readings across the full period. Each vehicle row includes its last observed time and the number of dates with each measurement. Average energy divides the total Wh by the distance of the same rides. Two vehicles with 200 Wh over 10 km and 100 Wh over 2 km give **25 Wh/km**. The dashboard mileage chart can assign distance to a different date for a ride crossing midnight.

<a id="household-calendar-month"></a>

### Compare a closed calendar month

Use `last_month` or a completed month such as `2026-11`. Assist can answer “How far did these two vehicles ride last month, how much energy did they use, and what was the average Wh/km?” Enable **Summary statistics** for each vehicle and identify both when asking. Each request checks access again before returning the report.

The action compares two local sources for each metric. One holds the reported monthly totals observed after the month closed. The other groups saved rides by their end date in Shanghai, including overnight rides from the previous month. The source covering more complete vehicle-months supplies the household figure. A tie favors the archived month report. Each vehicle’s `measurements_by_basis` preserves both readings, and `known_days` counts dates covered by the end-date records.

For an incomplete group, `known_subtotals` gives the contribution from vehicles with a full reading on the selected basis. `energy_intensity_coverage` gives the matched Wh, km and vehicle count for the weighted rate. When ride-day coverage is partial, it also gives the matched vehicle-days. A verified zero Wh counts as zero. A zero distance leaves the rate unavailable. The report reads the archive without starting a sync.

## Run an action after arriving in a zone

To turn on the entryway light when your Ninebot arrives home, enable the vehicle's location display and select its **location tracker**, the **Home** zone and the light action. You can choose any Home Assistant zone and set the required stay. The default is 30 seconds. You can also choose your own Companion notification. [Import the zone arrival blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.64%2Fblueprints%2Fautomation%2Fninebot%2Fzone_arrival.yaml)

Home Assistant starts timing when the tracker enters the zone from a known outside position updated within the previous five minutes. Leaving the zone or losing the location cancels the wait. After a restart or a return from an unavailable location, the automation waits for a new observed crossing. The check uses existing tracker updates locally in Home Assistant.

## Troubleshooting

| Symptom | Check first |
|---|---|
| Integration missing after download | Confirm the directory/domain, restart as prompted, and use a release compatible with your host architecture. |
| First upgrade stays at initializing | Legacy archives are validated and consolidated before setup completes. Several databases can take a few minutes. Check the latest log time and allow the migration to finish. Repeated failures require the traceback and diagnostics. |
| Authentication fails | Check the official App/account region; use reauth. Do not publish credentials or token files. |
| Check the vehicle type | Open the device's **Diagnostics → Vehicle type**. The name is localized for electric bicycles and electric motorcycles. The `business_line` attribute shows the reported value. |
| Rated-parameter form rejects a vehicle | Close and reopen the form after the updated integration is actually loaded. Choose a currently discovered vehicle. |
| Today/yesterday values unknown | Setup and midnight schedule a prompt refresh; incomplete lists or missing metrics still need evidence. Same-period verified values survive short outages. See [coverage and statistics](history.md#coverage-and-statistics). |
| Ride/vehicle event unknown | Events wait for a new/revised trip report, stable completion or known status transition after their baseline. History imports and reconnection do not replay events. See [event semantics](history.md#ride-summaries-and-vehicle-events). |
| History waiting for request budget | Inspect `next_request_at`, `retry_at`, `sync_phase`, pause/auth/capacity state; do not repeatedly request a full scan. |
| Calendar shows “No current trip” / off | This is a historical calendar with no active event. Browse saved dates in HA Calendar; only the account option disables the feature. |
| Custom element not found | Register the [bundled module resource](history.md#add-the-history-map), then reload the browser. |
| Track missing or a single point | Check saved-detail state, coordinate option/permissions and cloud track quality. Old simplified data cannot recreate a lost trail. |
| Storage Repair | Preserve the files and read [verification and recovery](history.md#verification-and-recovery). Do not delete the database/registry to silence it. |
| “Custom integration has not been tested by Home Assistant” | Standard third-party loader notice; it is not suppressed. |

### Login fails before the account is added

Version 2.0.1 added the per-attempt `Account setup failed` record and `support` identifier described below. Version 2.0.0 does not include these fields.

Enable logging for this integration in **Developer tools → Actions**:

```yaml
action: logger.set_level
data:
  custom_components.ninebot: debug
```

Submit the sign-in form once, note the time and form error, then download the **Home Assistant Core** log from Settings → System → Logs. Look for `Account setup failed` and its `support` identifier. The entry reports the observed local stage, error kind and proxy response status. A proxy status does not identify a cloud region or an internal authentication stage. `loopback_auth` with `loopback_auth_probe` identifies a local service handshake failure; `vehicles` identifies vehicle discovery. Expected handshake responses (401 without authorization and 404 for the authorized probe) are silent. On Home Assistant 2026.11+, the integration’s live log view is also useful when reproducing a failure. Restore the previous log level afterward, usually `warning`.

For an existing account, use the integration menu's **Enable debug logging**, reproduce the problem, then disable it and download the log. Download **Diagnostics** separately. **Show diagnostic entities** exposes the parsed current-data view and progress entities; DEBUG logging uses the integration menu. A failed or unloaded account can still export basic version/platform diagnostics.

When reporting sign-in failures, include the support identifier, form error, software versions, your App's account/service region if known, and whether you entered a phone number, email or username. Omit the actual account, password, tokens and vehicle/location data. Keep history exports private. Enabling logging sends no authentication request.

### Missing data and controls

Compare the same account, vehicle and business month in the App and HA. A working SOC or voltage reading establishes that those values were received; history and controls use separate requests and permissions.

| Display | Meaning and next check |
|---|---|
| Zero trips with 100% list/detail progress | Progress describes its known denominator. A confirmed empty list can be complete without containing a trip. Inspect the reported/returned counts, discovery state and scanned range. |
| Average energy unknown with zero distance | No distance-based average can be calculated. Zero total energy and an unknown average are distinct. |
| Last trip or trip event unknown | No usable recent record, or no new event after the startup baseline. Event entities do not replay all saved trips. |
| BMS value “Not supported” | This metric has no supported upstream value under the reviewed mapping. It does not establish a faulty battery; compare the same App field before reporting it. |
| Remaining charge time unknown while not charging | The endpoint may omit a charging estimate outside charging. Check its field availability and charging state. |
| Controls ready / command accepted | Ready is local eligibility; accepted is a command receipt. Only a later fresh observation confirms the requested state. |

For an existing account, enable native debug logging, note the exact time, operation and full message, then download Diagnostics and disable/download the log. Data collection alone does not require a vehicle control. If an entity is unavailable before an action reaches the integration, HA may reject it without a control record.

From 2.1.23, diagnostics include up to 32 vehicles and the current/previous cached month per vehicle, with counts, list field state and independently identified sources. History progress includes its known counts and cached scan range. Missing cache is marked unobserved; downloading diagnostics does not refresh the cloud or scan the database. Truncation is reported explicitly.

`groups.status/battery/travel.failure_context` retains the current safe query failure, distinguishing request, normalization and archive stages. Successful recovery clears it. `control_policy` explains current local gates; `control_results` retains the latest attempt for each action. Native DEBUG lines named `Control result` contain a short `support` identifier, acceptance/rejection, readback and confirmation. A rejected attempt was not sent; an uncertain invocation must not be treated as a safe automatic retry. Download diagnostics promptly because these observations are kept in memory and reset on reload.

From 2.1.25, `confirmation_deadline_reached` identifies the end of the local 15-second confirmation window. Completed reads retain their result and any actual transport error; expiration alone does not establish a connection failure. If no read completed, confirmation remains unknown. A proxy `502 / upstream_error` belongs to the command response and is recorded separately; it does not disclose the cloud's business rejection reason.

From 2.1.26, support records also retain a bounded numeric `upstream_code` when the backend provides it, plus recognized `backend_error` categories such as response decryption. These observations do not automatically identify an authentication or permission problem. Error text is omitted. Vehicle diagnostics include `control_routing` after an explicit command: the native cache's business line, observation time and selected transport, without identity values. Verified motor controls use the native path described in the [architecture](architecture.md#protocol-adapter), with the same enablement, single-attempt policy and confirmation window.

Vehicle discovery supplies the **Vehicle business line** attribute on the **Parsed information** diagnostic entity. Enable **Show diagnostic entities** to view it from the device page. The diagnostic download includes each vehicle's `business_line` and account-level counts for present vehicles. `unobserved`, `ambiguous` and `unsupported` distinguish missing, conflicting and unrecognized classifications. Reading either view uses the existing discovery cache.

If the month endpoint reports zero trips with a null list, increasing the detail budget cannot discover IDs absent from that response. Provide the date of an App-visible trip in the same month, omitting location. For a failed control, identify whether the App's corresponding operation uses nearby Bluetooth or remote connectivity; successful Bluetooth control does not establish cloud-control support. Reinstalling or deleting the archive is unnecessary for collecting these observations.

Include both software versions, model family, account-owner/shared status, the affected period and the specific missing field or failed action. Share only reviewed diagnostics or small relevant log excerpts; omit raw responses, account/vehicle identities, coordinates and history exports. The **Show diagnostic entities** option does not enable these logs.

## Privacy, backup and removal

Location display defaults on, and detail preservation can retain precise tracks. The archive and HA backups are private location records even if an individual response omits coordinates. Automation traces may retain requested Action responses. Diagnostics export reviewed schema/status metadata, not credentials, identities or GPS trails; review any file before sharing.

On compatible HA frontends, basemap requests follow the HA Map Tiles service. Protect backups and local session directories from other users and privileged processes. [Map privacy](history.md#map-privacy-and-units)

**Keep local trip history database (Beta)** is checked by default. Removing an account stops its tasks and retains trips, detailed tracks and recovery evidence. Adding the same authenticated account reconnects its archive; synchronization resumes under your selected options. If unchecked, the next account removal deletes that account’s managed archive and recovery copies. Unrecognized files are retained with a Repair. This setting does not delete Recorder history. Do not edit a running database or registry manually; see [migration](migration.md).


## Export and import history databases

In the account’s **Configure** form, select **Export or import history database (Beta)** and submit. The next menu provides **Export database** and **Upload and import database**. These operations require a Home Assistant administrator.

- **Export:** select one or more vehicles across loaded accounts. Click the administrator-bound download link, valid for ten minutes. Filenames identify UTC creation time, account/vehicle counts, scope fingerprint and export ID; the manifest includes the schema, counts and time range. It contains consistent SQLite snapshots, historical source evidence and a versioned SHA256 manifest; no password or sign-in session is included.
- **Import:** first sign in to every account represented in the package, upload the ZIP (or a supported earlier SQLite database), select vehicles, then confirm the backup and merge. Account ownership, schema, references, raw payload hashes and ride identities are checked before merging. Better saved geometry survives a newer simplified response; repeated imports are deduplicated.
- Each account merges all selected source databases in one transaction. Temporary recovery snapshots are removed after a validated commit; failed merges retain a recovery point. Accounts completed before a later account fails remain committed; retrying the package is safe. Existing options, live authorization and active sync jobs are not replaced.

Packages are private GPS records, not diagnostics. Transfer them securely; they are not encrypted by the integration. Uploads are limited to 100 MiB compressed and 512 MiB expanded, at most 16 accounts. Earlier packages may include up to 16 source snapshots per account; these are consolidated rather than kept as separate databases. New exports contain one SQLite per account. Distinct historical originals live inside the main database and count toward its capacity. Verified old migration/import copies are automatically removed; failed or unrecognized files are retained for review. Back up the full HA configuration before upgrading; keep external exports for migration or rollback.

The archive stores identical monthly responses once while keeping the date, vehicle and page of every observation. On the first upgrade from archive format 8, existing data stays readable and Ninebot prepares a recovery copy. An account at its configured capacity can still open and export its trips when sufficient disk space is available. A filtered export keeps just the originals needed by the selected vehicles.

If an earlier import still shows only the start and end of a ride, import the original backup that contains its detailed route once more. The archive can use the older path, including repeated observations at a stop, while keeping the latest ride detail. Rides for which every available copy contains only endpoints keep those endpoints.

## Connection interruptions

Temporary cloud or vehicle-discovery failures retain verified same-period trip statistics and saved history. Live readings keep their actual response age and become unavailable when stale. Recovery retries automatically; you do not need to remove/re-add the account. Controls for a vehicle missing from discovery remain blocked until it is verified again. Download integration diagnostics to inspect discovery retries, transport cooldown and actual status intervals. Configured polling intervals are targets; cloud outages and rate limits can delay new readings.

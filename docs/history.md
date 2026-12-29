# Ride history, maps and statistics

[简体中文](history_zh.md) · [Setup and options](guide.md) · [Documentation](README.md)

This guide covers the 2.6 series. For the previous stable release, see the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/history.md).

Use the bundled dashboard card to replay and compare saved rides, or use native Home Assistant views for position, dates and trends. The replay interface is a preview. Its archive Actions and storage run independently.

## Choose the right view

| What you want | Use | Data source |
|---|---|---|
| Current vehicle position | Device location tracker / HA Map | Fresh cloud telemetry; Recorder can retain observations. |
| A ride or several routes with linked metrics | Bundled history map card | Saved account archive. |
| Rides on dates | Native Calendar | Local recorded rides; no GPS or implicit cloud fill. |
| Day/month trends | `get_statistics` and explicit `import_statistics` | Verified aggregates; native statistics-graph after import. |
| Automations or a custom dashboard | Response Actions | Bounded lists, detail chunks, provenance and coverage. |
| Trip reports and vehicle transitions | Native Event entities | New or revised trip reports, confirmed completion and concrete status transitions after a baseline. |

For a new archive, [enable scanning and detail synchronization](#enable-preservation-and-synchronization), then [add the map](#add-the-history-map). When part of a route is missing, [check the saved detail and scan progress](#read-progress-correctly). Browsing saved rides makes no cloud request.

<a id="ride-keepsakes"></a>

## Compare commutes, receive a receipt and keep your favourites

- **Ask about the selection.** With two to five rides on the map, open **⋯ → Ask about these rides**. Ask “How far did we ride in total?” or “What if we drop the second ride?” [Compare total distance with the rides that have energy readings](assistant.md#selected-distance).
- **Compare routes.** Open the map link in an [Assistant comparison](assistant.md#compare-saved-rides). A numbered pin identifies each saved route. Where routes overlap, choose by vehicle and departure time. Selecting a ride updates its distance, duration and energy. A ride with only endpoints still contributes its recorded measurements.
- **Receive a ride receipt.** [Import the Companion automation blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.18%2Fblueprints%2Fautomation%2Fninebot%2Fride_receipt.yaml), select the vehicle’s Ninebot ride event entity and enter your phone’s `notify.mobile_app_…` action. One fresh completion sends distance, duration and available Wh. Tap the notification to open that ride. A timely correction uses the same notification tag; on platforms that support notification replacement it updates the existing receipt. Late history and startup catch-up do not send new arrival alerts.
- **Make a monthly postcard.** From the HA sidebar, open **Ninebot Ride Archive**, choose an account, open the date above the map, then expand **Ride collections** to select rides. Save them to **Weekend routes** or **Commute routes** on this browser. Choose the month and create the PNG. Only distance, duration and energy appear by default. Select the route sketch separately to include up to five saved shapes. Open and export check access again. This month's totals cover the selected rides with coverage shown for missing data.
- **Compare a phone GPX locally.** In the [standalone example](#standalone-replay), choose a file to see its dashed route, GPS distance and recorded duration alongside your rides. The browser sums distances between adjacent points inside each segment and excludes breaks between segments. A duration appears when point times carry explicit UTC offsets, follow the route order and give separate segments non-overlapping time windows. Ninebot ride totals and postcards use the vehicle archive.

<a id="map-departure"></a>

### Check range before leaving

1. Select one to five saved rides on the dashboard card or the Ninebot sidebar map. Open **⋯ → Departure check** in Ride details.
2. For a single ride, choose **One way** or **Round trip**. For several rides, **All legs** adds every distance once. **Round trip** doubles only the reference ride. **Same route** uses its distance once for every vehicle you check. Choose the reference by its map number.
3. Select up to five vehicles in the current view. Enter the reserve in km and an optional minimum battery level. Select **Check range**. Vehicles with the same name keep their map numbers.

**One vehicle, several possible trips** · Select **Pick a route** and one vehicle. The map checks each ride at its recorded length against the same range reading. With 31.9 km reported and an 8 km reserve, an 18 km ride leaves 5.9 km to spare. A 24 km ride falls short by 0.1 km. Include the return leg in the saved distance if you need it. A missing or zero distance stays unconfirmed. Select a result to highlight that ride on the same map. Past duration is shown for reference.

The result shows when you checked, when Home Assistant received each reading and how much range remains after the reserve. Each account’s distances come from one local archive snapshot. A reading below either requirement rules that vehicle out. When a reading expires, its verdict disappears. Check again to use the latest local readings. Range is an estimate.

The check uses existing local readings, including rides with no saved track. It needs history access for the source vehicles, range access for each vehicle being checked and battery access if you set a minimum. It runs in the signed-in map, outside shared replay links and offline copies. [Assistant examples and follow-ups](assistant.md#ride-departure)

<a id="two-riders"></a>

### Two riders leaving together

Put exactly two rides on the map, one complete distance per rider. In **Departure check → Two riders**, choose two to five vehicles and a reserve for each. You can also require the same minimum battery level on both vehicles. Select **Suggest vehicles**.

Each rider gets a different vehicle. Among confirmed pairs, Ninebot chooses the one that leaves the larger buffer for the rider with less range to spare. For example, routes of 18 and 24 km with an 8 km reserve fit vehicles reporting 33 and 40 km respectively. That leaves margins of 7 and 8 km. Swapping the vehicles would leave only 1 km on the longer route.

Ties follow the displayed order. A vehicle shared by several accounts counts once, using the first selected entry in list order. Incomplete readings are shown separately from a definite shortfall. The suggestion clears when a contributing reading expires. Select a route to highlight it on the map. The vehicles receive no commands.

<a id="ride-review"></a>

### After the ride

Select two to five rides on the dashboard or sidebar map. Highlight the reference, then open **Ride details → After the ride**. The other rides count as the legs you took. To check a detour, highlight your usual trip and select both parts of today’s trip. The table subtracts the reference from the combined distance, riding time and energy. Time between rides is excluded.

If only one of two legs reports 90 Wh, the table shows 90 Wh for that leg and leaves the total and difference blank. Zero is a reading. A saved track is optional. Opening the section reads the selected summaries from your local archive. Close the details to discard the comparison.

<a id="offline-ride-journal"></a>

## Save a printable ride journal

In **Ride collections**, select the rides in the order you want to read them, then choose **Download ride journal (HTML)**. The file opens on a phone or desktop and can be printed without a connection to Home Assistant. Each row shows distance, duration and energy. The totals show how many rides reported each measurement. A missing total is labeled **Unknown**.

Choose **Include departure dates** to add each ride’s Shanghai calendar date. The file contains the selected measurements and optional dates. Vehicle names, identifiers, route shapes and exact departure times stay in the archive. At download, the panel checks each selected ride and confirms the current user still has access to every vehicle in the file. A downloaded copy remains readable by its holder. [Try it with sample rides](#standalone-replay)

## Download a ride ledger

In the dashboard map’s date filters, choose one vehicle and up to 31 days, then select **Download rides (CSV)**. Each row represents a saved ride that ended in that range, using Shanghai dates. Open the file in Numbers, Excel or another spreadsheet to compare distance, energy and average Wh/km. A missing measurement leaves its cell empty. A measured zero appears as 0.

The ledger includes exact start and end times, reported ride duration and elapsed clock time in separate columns. Vehicle identifiers and coordinates stay in Home Assistant. The export reads up to 500 rows in five local pages. If the archive changes during the read or a row has inconsistent dates, download again after checking the range. A selection over the limit needs a shorter range.

<a id="departure-hours"></a>

## See when rides depart

Import the script blueprint, create a script for one Ninebot vehicle, and choose 1–31 completed Shanghai dates ending yesterday. The default is seven days. The script reads the local archive and returns the report privately to the caller by default. [Import the blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.68%2Fblueprints%2Fscript%2Fninebot%2Fdeparture_hours.yaml) · [Blueprint source](../blueprints/script/ninebot/departure_hours.yaml)

Call the saved script with a response variable to use the report in another action. The report includes `start_date`, `end_date`, `time_zone` and `status`. A report marked `observed` or `partial` includes `observed_rides` (the total), `departure_hours` (24 counts from 00:00 through 23:00), and `peak_hours` (all hours tied for the most departures). A covered period with no rides returns zero and an empty `peak_hours` array.

Coverage requires a complete local list for each selected month, received after that month’s last selected Shanghai date. A saved ride that might have departed in the range and lacks a usable pair of times also leaves a gap. With a gap, the report shows `partial` if it could count departures and `insufficient_evidence` if it could place none. `range_too_large` means more than 500 rides matched. Both `insufficient_evidence` and `range_too_large` return just the dates, timezone and status.

To see a chart after running the script, enable **Also show the chart in Home Assistant Notifications** and choose English or Simplified Chinese under **Notification language**. Other users of the same Home Assistant instance can see the notification. It highlights all busiest hours and labels partial coverage. Choose fewer days if more than 500 rides match.

For a custom script or a phone shortcut, call `ninebot.get_recorded_trips` with `projection: departure_profile`, one `device_id`, and inclusive `start_date` and `end_date`. One local read gives the same report for completed rides that started on those Shanghai dates and have valid start and end times.

Callers using the paged `projection: departure_hours` format can still add the 24 counts across pages until `next_cursor` is empty. Check each month’s receipt time and the first page’s `coverage.has_unplaced_departures` before interpreting a zero.

<a id="calendar-ride-summary"></a>

### Match rides to calendar times

Choose a calendar where you mark the actual time slots for commuting or another ride activity. In **Developer tools → Actions**, select **Ninebot: Summarize rides in calendar time slots**, then choose one vehicle and that calendar. With both dates blank, the report uses the previous Monday through Sunday in Shanghai. You can also select 1–7 completed dates.

A ride counts when it departs on a selected date and fits fully inside one timed event. Two overlapping events count the same ride once. A ride that departs on a selected date and only partly overlaps the timed events appears in `overlap_only_rides`. All-day events have their own count and do not define ride times. For a ride that runs across Sunday midnight, its departure determines which week to query.

When a timed event spans or starts at the first midnight, `rides_in_progress_at_start` gives a separate lower bound for saved rides already underway then. With insufficient evidence, the count is empty. The ride totals still follow departure dates.

The action returns the matched ride count, km, seconds, Wh and distance-weighted Wh/km. A zero energy reading counts as measured. If one ride lacks energy, the total and its Wh/km stay empty, with the number of measured rides shown alongside. Read `status` before reporting a weekly total. `partial` describes the observed matches, `insufficient_evidence` means the archive cannot establish a count, and `no_timed_windows` means the calendar supplied no usable times. For more than 128 calendar entries or 500 saved departures, request fewer days.

The original HA user needs access to this vehicle’s ride history and permission to read and use the selected calendar. Calendar event titles, places and notes stay out of the response and script variables. The action reads saved Ninebot records; the selected calendar uses its own HA provider. [Home Assistant calendar actions](https://www.home-assistant.io/actions/calendar.get_events/)

```yaml
action: ninebot.get_calendar_ride_summary
data:
  device_id: YOUR_NINEBOT_DEVICE_ID
  calendar_entity_id: calendar.commute
response_variable: commutes
```

<a id="export-ride-calendar"></a>

## Export rides to a personal calendar

**A range of dates.** In the dashboard ride card, open **Choose a ride → Date and vehicle filters**. Select one vehicle and up to 31 dates, then choose **Download calendar (ICS)**. The card exports saved rides that ended on those Shanghai dates, up to 500 per file. It needs permission to read the vehicle’s ride history. The file contains times, distance, duration and energy. Each event has an opaque ID derived from the account archive, vehicle and ride. Re-adding the same account, moving its archive to another HA installation or correcting a ride’s time preserves that ID. A calendar app decides how it handles another import with the same IDs.

A partial-coverage notice means some selected dates lack a complete local month receipt observed after those dates, or a ride may fall within the range but has missing, reversed or conflicting timestamps. An empty selection produces no file. Each download rechecks access and the archive revision. Automations can use the same events with `ninebot.get_recorded_trips`, `date_basis: end` and `projection: calendar_events`. [iCalendar event identifiers](https://www.rfc-editor.org/rfc/rfc5545#section-3.8.4.7)

**A hand-picked collection.** In **Ride collections**, choose **Export format → Calendar with exact ride times → Download calendar (ICS)**. Home Assistant checks the selected vehicles again at download. A ride with conflicting clock readings is omitted from the calendar; its recorded energy can still be compared. Open the file in a calendar app and choose its destination. On a Mac, choose **File → Import** in Calendar. To keep the events on the Mac, choose an **On My Mac** calendar. [Apple Calendar import](https://support.apple.com/guide/calendar/icl1023/mac)

Each event carries its recorded start and end, distance, duration and energy. When the reported riding time differs from the interval between departure and arrival, the event lists both. Your calendar displays the time in its own timezone. The file carries these readings and an opaque event identifier. Events are marked private and free. The browser rechecks access to the selection and reports how many events have usable intervals. Repeated references to the same ride produce one event. Conflicting times are skipped. Re-exporting the same ride keeps its event identifier when the HA address, signed-in HA user, Ninebot account and vehicle identity are the same. Calendar applications handle repeated imports according to their own rules.

Collection downloads use HTTPS or localhost. The two export methods have separate event IDs. For repeat imports into one destination, keep using the same method. Enable **Ride calendar** to browse the live local archive from the HA calendar sidebar. [HA calendar](https://www.home-assistant.io/integrations/calendar/)

<a id="ride-quiz"></a>

## Guess a ride from a clue

In **Ride collections**, select two to five rides. Choose **Guess by numbers** for a clue using the recorded distance, duration and energy. **Guess by route shape** adds an unlabeled fragment from the selected ride when it has a continuous set of samples. The browser draws it locally. A ride with only endpoints uses its measurements.

Pick a vehicle and departure time, or press **Reveal ride**. **Show on map** selects the corresponding route and readings. The panel checks current access before each reveal or handoff. [Try the standalone sample](#standalone-replay).

<a id="commute-scatter"></a>

## Compare the last four weeks of commutes

1. Open **Ninebot Ride Archive** in the HA sidebar and choose an account. Open the date above the map, expand **Ride collections**, check the rides you want, choose **Commute routes** and select **Save selection to collection**. On a later visit, choose **Commute routes → Open collection**.
2. The chart includes saved commutes that started today or on one of the previous 27 dates in Shanghai. Read duration in minutes from left to right and average consumption in Wh/km from bottom to top. Expand **Shortest ride** or **Lowest Wh/km** to see every ride tied for that value. Ties use the recorded measurements before display rounding. A conflicting duration leaves the ride eligible for a measured Wh/km but excludes it from the time comparison and scatter plot.
3. Select a point to open the ride on the same map. For overlapping points, pick the vehicle and departure time. **Rides on the chart** offers the same choices by keyboard. Endpoint-only rides show their two recorded positions. A ride with only a summary still opens its statistics.

Open **Time and energy together** to compare the rides with usable duration, energy and distance. A ride stays in the list when no other eligible ride is as good on both measures and better on at least one. A faster ride and a more efficient ride can both appear. Exact ties keep their original numbers. Conflicting durations are excluded from this comparison. Select any result to replay it on the map.

Wh/km uses the ride's recorded Wh divided by its distance in kilometres. A recorded zero Wh counts when distance is positive. **Energy not recorded** lists rides with missing Wh, which can still qualify for shortest time. Another list identifies missing duration or unusable distance. The coverage line counts readable, dated favourites in this collection. Opening the collection reads local summaries. Selecting a ride rechecks access and loads its saved geometry as needed.

## Enable preservation and synchronization

In account options, review **Automatically sync trip details (Beta)**, **Automatically scan trip history (Beta)**, storage quota and history request budget. Calendar, preservation and automatic sync are Beta features and default off for new accounts; existing choices are retained. Enable preservation and automatic sync to start background acquisition. Turning preservation off keeps saved data but suspends background work. Location response/display consent is a separate option; protecting archived GPS/backups remains necessary.

First discovery persists a fixed baseline from the client's `200001` month lower bound through the bootstrap month for each owned vehicle. This is a **client search policy**, not an official earliest-history boundary. Empty months do not prove earlier history is impossible. Work is resumable and budgeted, so a first scan may take a long time. New months, current/previous-month changes and older gaps have separate incremental scheduling; stable saved details are reused instead of continually downloaded.

Month pages and detail requests share the durable account budget (default 60 logical calls/hour; numeric input 1–120, or 0 for no hourly quota, not recommended), with fairness between vehicles and priority below live telemetry/controls. Retries/backoff, authentication, pause, backup and storage guards apply. Restarting does not reset a positive request budget. Zero only removes that quota; request serialization and upstream backoff still apply. Recent details can receive bounded stability follow-up; late arrivals/corrections do not require rescanning all stable months. Within the local 150–180-day risk band, pending details prioritize older confirmed ride ends; this is not a guaranteed server deletion deadline.

### Manual and incremental controls

The automatic previous-month check can reuse a verified page chain for that vehicle from the same Shanghai calendar day when it still matches the latest local month receipt. Reuse spends no history request. An explicit repair can still recheck the month. A saved detail and its completed checkpoint commit together, so an interrupted run can continue with missing details under the existing account budget.

After the first week of the month, regular polling can reuse a verified empty result for the previous month if it was received after that week. The current month continues to refresh. Failed background REST detail requests yield to live readings and retry through the shared history budget and backoff.

The vehicle's **Sync history / Pause history sync** diagnostic buttons (Sync also resumes paused work) use the same scoped Action. They do not operate vehicle locks. History mutations require HA control permission; status is read-only. Preservation must be enabled; manually requested work can proceed while automatic sync is off without enabling new automatic scans.

```yaml
action: ninebot.sync_history
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  operation: synchronize
  # Optional: target 1–12 distinct months rather than rescan everything.
  months: ["202609", "202610"]
response_variable: sync
```

Repeated requests join active work. `force: true` reschedules selected month lists (current month if omitted), not destruction/redownload of protected geometry. Read `operation: sync_status`; use `pause`/`resume` to preserve checkpoints. A currently in-flight request cannot be unsent, but stale/paused results are fenced before commit.

Existing `start`/`continue`/`status`/`cancel` range jobs remain supported (up to 360 selected months and three missing months per call). `repair`/`repair_continue`/`repair_status`/`repair_cancel` target sparse months. They share request budgets and do not certify a complete cloud history simply because the requested months were visited. Prefer `synchronize` for current incremental operation; do not repeatedly start overlapping jobs.

<a id="saved-track-review"></a>

### Review rides approaching 180 days

Some older cloud details contain just a start and an end. To see which routes you have already preserved, import the [ride archive review script](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.10%2Fblueprints%2Fscript%2Fninebot%2Ftrack_preservation_window.yaml), choose one vehicle and run it. The default report covers rides turning 180 days old today or during the next six Shanghai dates. The age is a planning reference; availability depends on the response for that ride.

| What the local archive contains | What the report shows |
|---|---|
| The ride is listed and its detail is missing | `missing_detail`. A list reference can help you request its detail separately. |
| The server marked the saved route as simplified | `server_simplified`. Two samples without an explicit server flag appear as `two_samples`. |
| Sampled geometry is already saved | `sampled_unverified`, with its valid point count. A later simplified response is shown separately in `latest_simplified`. |
| A saved detail has one point, an empty or invalid route, an incomplete scan or no classification yet | The report returns the corresponding condition. A saved detail can exist in all of these cases. |

**Read `track_summary` first.** If the archive changes during paging, the review restarts once. A remaining `archive_changed` reason marks a partial result. The missing total and the obsolete `next_cursor` are empty. Run the same review after synchronization settles.

Choose one vehicle and 1–31 Shanghai end dates with `ninebot.review_track_window`, or import the updated script above. Existing copies keep their original behavior until you reimport. Neither path fetches cloud details or returns coordinates.

| Report | How to use it |
|---|---|
| `complete` | `observed_rides` and `missing_details` cover the local period. For example, if page one has 97 gaps and page two has one more, the answer is 98. Cloud availability remains unknown. |
| `partial` | `counts` covers only the rides inspected. `missing_details` is null. Check `reasons` for incomplete months, uncertain end dates or a read limit. |
| `insufficient_evidence` | No usable rides and incomplete evidence. Verify the relevant months before concluding that no rides occurred. |

`missing_examples` gives up to three ride references. `preserved_after_simplification` counts rides that still have a sampled route despite a later simplified response. The review reads up to 20 local pages with a three-second budget and can restart once after an archive change. Narrow the dates if a limit is reached.

To list individual rides, `limit` controls the first page and `counts_on_page` describes that page alone. Continue with `ninebot.get_recorded_trips` using `projection: track_availability`, the same dates and sort, and `cursor` set to `next_cursor`. Restart the review if the archive changed.

**Optional reminders.** Enable the script’s reminder switch or pass `notify: true` as an administrator or from an HA automation. Include only rides turning 180 days old today or in the next 30 Shanghai dates. Each complete run posts one generic HA notification per vehicle with newly missing details. The first run includes existing gaps. The private reminder list survives restarts. Later complete runs retire filled gaps and expired entries. The script runs when called. You choose when to run it and whether to request any details separately.

### Read progress correctly

- **Sync state** describes the current acquisition phase. Waiting for request budget is local scheduling, not an application for Ninebot permission. Inspect `next_request_at`, `retry_at`, `sync_phase` and errors before intervening.
- **Month-scan progress** separates processed, verified and gapped months. Page totals, membership and references must agree. A conflicting or invalid month in a response keeps that response out of statistics. History scans retain the captured page as evidence of the gap.
- **Saved-detail progress** covers discovered ride IDs. 100% does not mean all cloud rides were discovered or that every saved route has a full geometry.
- **Synced with limited tracks** means the baseline scan and detail saving have completed. Some saved routes are simplified, consist of a single point, or have missing, invalid or incompletely verified geometry. See `simplified_tracks`, `single_point_tracks` and `unavailable_tracks`. These counts can overlap. **Completed with gaps** covers unresolved month scans.
- **Last successful sync** records accepted page/detail progress; task completion is separately identified by `last_completed`. A historical completion time is not erased merely because current verification is pending.
- **Month trip list completeness** uses verified pagination when the saved page chain matches the displayed observation for that vehicle and month. Local reconciliation can also establish coverage when retained rides agree with that observation's count and total distance and meet the time checks. Otherwise the value is the fraction of rides returned in that response. See `coverage_basis`, `returned_coverage` and `verified_pages`.

Missing/foreign vehicles are not queried through stale ownership. Saved evidence remains, and a positive rediscovery can resume the checkpoint; absence from one accepted list does not prove physical unbinding.

Synchronization progress sensors and controls appear in device diagnostics. Sync state and last-success entities additionally require debug mode; the calendar follows its own option. A diagnostic category does not change Recorder retention.

Each vehicle also has two archive counters in **Diagnostics**. **Trip count** counts distinct trips saved locally across all months, including trips with a summary only. **Simplified trip count** counts trips whose best saved route is marked as simplified by the server. A retained detailed route continues to count as detailed after the server starts returning only start and end points. Missing details and unclassified routes are excluded from the simplified count. The `details_pending_classification` attribute reports saved details whose quality metadata still needs to be checked. The counters work with background sync and debug mode off.

## Add the history map

Use the bundled **Ninebot trip card** for archived polylines and replay. It shares the native Home Assistant map component for drawing, while the stock **Map** dashboard card reads the tracker and its Recorder history. Use a calendar entity or a Ninebot device ID to select a replay target. [Home Assistant Map card](https://www.home-assistant.io/dashboards/map/)

1. Install/load the integration. Review location/history options above.
2. In **Dashboard → Resources** (enable advanced mode if needed), add `/ninebot-static/ninebot-trip-card.js` as **JavaScript module**.
3. Add a manual card and choose your vehicle's actual calendar entity or HA device ID:

```yaml
type: custom:ninebot-trip-card
entity: calendar.REPLACE_WITH_VEHICLE_RIDE_CALENDAR
limit: 20
```

The resource and visual editor are bundled; no additional card repository is required. The integration registers a fixed static path, **not** dashboard resources/cards automatically. For `Custom element not found: ninebot-trip-card`, check that the resource loaded as a module, that the integration is loaded, then hard-reload the browser/app frontend. Find the installed integration version on its integration page.

Open the date above the map to choose a ride. The map opens with its saved route and the ride’s distance, duration and energy. Choose **Recorded time** to explore where the selected vehicles were at a particular time.

![Two synthetic rides on one map, with the selected ride’s distance, duration and energy below.](assets/replay/ride-map-en.png)

Use `device_id: REPLACE_WITH_VEHICLE_DEVICE_ID` instead of `entity` if the calendar feature is off. For multiple vehicles (up to five, including different loaded accounts):

```yaml
type: custom:ninebot-trip-card
title: Ride history
vehicles:
  - entity: calendar.REPLACE_WITH_FIRST_VEHICLE
  - device_id: REPLACE_WITH_SECOND_VEHICLE_DEVICE_ID
    name: Second vehicle
limit: 40
# Optional inclusive Shanghai business dates:
# start_date: "2026-09-01"
# end_date: "2026-09-30"
```

`limit` is the **total** page size (1–100), including sizes smaller than the vehicle count. Lists merge genuinely newest-first; each vehicle has a bounded source buffer, and an empty vehicle does not restart. Date/vehicle changes require a local read; ordinary HA telemetry updates do not requery history.

### Replay saved routes

1. Open the date above the map and choose **Yesterday** for rides that overlap the previous Shanghai calendar day. This shortcut is available on the dashboard and in the HA archive. Select a ride to return to the map. **Filters** lets you choose another range or vehicle. The dashboard shows departure dates and times in your Home Assistant time zone.
2. To overlay rides, turn on **Compare rides** in the picker and use **+** or **−** beside a ride. Up to five rides can share the map. Tap overlapping route markers to pick by vehicle and departure time. Switching routes preserves the viewport.
3. Open **⋯** to compare the current ride with the selected total, focus a route, keep only the current ride or ask about the selection.
4. Choose **Recorded time** and drag the clock to see each vehicle’s most recent observed position in the active ride’s time window. A gap removes that vehicle’s marker. Dragging stays local and keeps whole-ride totals in view.
5. **Follow replay** keeps the cursor in view. **Show all routes** fits the selection. When the local archive changes, choose **Read latest** to update it.

The comparison uses the summaries for the selected rides, including those with only a point, endpoints or no coordinates. The selected column includes the current ride. With a single ride, the card shows one value column.

| Metric | How the selected value is calculated |
|---|---|
| Distance, duration, energy | Sum of the recorded km, duration or Wh for the selected rides. |
| Energy per km | Total Wh ÷ total km. |
| Average speed | Total km ÷ total recorded hours. The two durations are both counted when rides overlap. |

Each metric needs all applicable source readings. A dash and **2/3 rides usable** mean two of three selected rides have usable inputs for the metric. Confirmed zero contributes to totals and can be a numerator. Energy per km needs positive distance for each ride. Average speed needs positive, non-conflicting recorded duration for each ride. For example, two selected rides totaling 12 km, 45 minutes and 240 Wh show **16 km/h** and **20 Wh/km**. These are averages over whole rides.

The chooser, map and statistics share one ride selection. Each ride belongs to a vehicle and source month, so matching ride IDs on two vehicles stay separate.

With VoiceOver, activate the numbered route button labeled with vehicle and departure time. The current route button has a pressed state. On iPhone, swipe up or down on the replay slider to change position. On Mac, use the slider adjustment commands. [Apple's VoiceOver guide](https://support.apple.com/guide/iphone/iph3e2e2281/ios)

The card reads up to four chunks of 512 source rows at a time and retains up to 4,096 samples per ride in browser memory. Select **Read more saved points** to continue. A simplified route with two usable positions shows its start and end. A single usable position gets one marker. The archive retains any better saved geometry when later cloud data is simplified. Cloud reports of a 180-day detailed-track window are observations.

If a saved ride has no detail yet, enable [detail preservation](#enable-preservation-and-synchronization) or fetch it explicitly using [Get trip detail](#query-actions). Check that it was saved, then choose **Read latest**.

On a detailed saved route, **Relative speed · slow → fast** colors the active ride according to its own reported speed samples. Tap the legend to show the vehicle color alone. The map leaves gaps in the source open. A single speed value or an endpoint pair has no speed gradient.

Open the dashboard card or **Ninebot Ride Archive** in the Home Assistant sidebar. Choose a ride to see its saved route. Choose **Recorded time** and drag to a clock time to locate one or more vehicles from HA Recorder. The active ride sets the window, up to six hours. If a vehicle has no positions during that window, its saved route stays visible. Only vehicles with a recorded position get a time cursor. Switching recorded time off and on reuses the observations for the current selection. Choosing a different time window reads that window from Recorder.

Tap a colored archive sample to see the ride’s start time. The tooltip identifies samples whose own timestamp is unknown. In **Recorded time**, a position is timestamped with its actual HA update. When viewing two vehicles with archive access, a disabled tracker on one vehicle leaves the other vehicle’s timeline available.

As you drag, **5 s earlier** means the marker still shows the last observation, five seconds before the cursor. **Between matching readings** means Recorder saw the same coordinates on either side of the selected moment. If the tracker becomes unavailable or the gap exceeds five minutes, its marker disappears. The slider’s accessible value includes each vehicle’s number, name and reading status.

With at least two vehicles selected, **Next time with all positions** appears when a later stretch of the active ride’s window has a usable Recorder position for each one. The button moves to the start of that stretch and can advance to the next separate stretch. It uses the positions already loaded. Each marker still shows its vehicle’s own observed position and reading status at the selected time.

Home Assistant records tracker history under the entity ID. The time slider shows observations since the current tracker’s last registry update. Replacing or renaming the tracker, or editing its registry settings, can shorten the visible window. An open map clears cached locations if the tracker binding changes. Saved ride routes remain available in the archive. On older registries with no creation date, the recorded-time window starts when Ninebot first recognizes that tracker after loading the account.

Home Assistant Recorder supplies these positions with their actual HA update times. Each selection reads local history once. An unavailable tracker or five minutes without an observation breaks the line. A vehicle has no cursor during a gap. Recorder retention, tracker permissions and the account’s location setting determine what appears. The trip archive retains its own route when Recorder has aged out. [Home Assistant History](https://www.home-assistant.io/integrations/history/)

### Where did these rides pass through the same area?

Select at least two saved rides on the card or in **Ninebot Ride Archive**. Open **Shared sampled areas** below the map. Each numbered square marks a fixed map cell with samples from two or more selected rides. Click a square or its matching area button, then choose the ride by vehicle and departure time. Use the same controls with Tab and Enter or Space.

The browser compares the already loaded archive samples. Zooming or dragging the Recorder clock keeps the grid fixed. Multiple samples from one ride count once per cell. Endpoint-only, thinned and incomplete tracks have separate coverage counts. A shared cell shows where both routes have observations. Simultaneous travel requires timestamps from both vehicles.

<a id="new-sampled-areas"></a>

### Where does this ride have different samples?

Select two or more saved rides, highlight one and open **New sampled areas**. The other selected rides form the reference. If the map shows **1 of 3**, one of this ride’s three sampled cells has no sample in the reference. Highlight another ride to reverse the comparison. Choose a numbered cell to center the same map on a saved point.

The browser counts each fixed cell once per ride. It skips endpoint-only, single-point, stale, thinned and partially loaded tracks. A reference with no usable tracks gives no result. A valid comparison can give zero. Gaps in the samples and differences in coordinate systems affect the count. A new cell is relative to this selection, so it cannot establish a first visit.

The [standalone viewer](#standalone-replay) can use a local GPX file as the sole reference. Choose **Compared with GPX** to compare the highlighted ride. Removing or replacing the file clears that comparison. Where clipboard access is available, **Copy counts** copies just the two counts and their label. Coordinates, vehicle names and dates stay out of the clipboard.

### Export one ride’s track samples

In the dashboard card or the **Ninebot Ride Archive** sidebar, select a saved ride, open **Details** and choose **Download archived track samples (CSV)**. The file stays on your device and contains precise coordinates. Each row preserves the source sequence, coordinates, speed and auxiliary reading. A sequence gap identifies a missing source sample. The two ends of a simplified ride are labeled separately.

Cloud samples carry no verified point time, coordinate system or speed unit. Their time column is empty. For positions with observed times, use **Recorded time** on the map. A download reads up to 5,000 source samples from the local archive and rechecks location access before saving the file.

### Map privacy and units

The dashboard card and sidebar use the default Home Assistant basemap and its light/dark styling when a compatible Map Tiles service is available. The sidebar can load that map when opened directly. **No basemap** means the bundled [Leaflet](../custom_components/ninebot/frontend/vendor/leaflet/LICENSE) view is drawing the saved route. If the built-in Map card also shows a blank background, check the Home Assistant Map Tiles service and reload the view once it is available. [Home Assistant Map Tiles](https://www.home-assistant.io/integrations/map_tiles/)

Enable **Show vehicle location** for saved coordinates. The map plots the original coordinates. The coordinate system and the physical meaning of the fourth trail column are unverified. Explicit ride-detail responses preserve that column as `distance_delta_raw`, including zero.

The card clears private tracks on a user, connection or vehicle-filter change, loss of archive access, or removal from the dashboard. A date edit keeps selected routes only while the local archive subscription is active. List pages expire when the archive changes. Track geometry stays in browser memory for the open card. GPS returned by an explicit Action can also appear in automation traces.

Place native calendar or statistics cards next to the replay card for longer-term views. Earlier YAML with `statistics_entities` still loads. Configure the corresponding statistics graph as a separate card.

<a id="local-archive-replay"></a>

## Open your saved ride archive

Open **Ninebot Ride Archive** in the Home Assistant sidebar, or visit `/ninebot-archive`. With multiple accounts, choose one first. Open the date above the map, expand **Dates and vehicles**, select vehicles and Shanghai business dates, then choose **Show rides**. Select a ride to return to the map. To overlay a second trip, reopen the date, choose **Compare another ride** and select it. Open **⋯** for the full comparison and Assistant.

If yesterday had just one ride, **Compare another ride** opens the date filters. Choose the second commute's date and select **Show rides**. The first route stays on the map at the same sample, even if its date falls outside the new range. Select the second ride to compare them.

The panel reads local archive pages and saved details through your signed-in Home Assistant session. The account must have **Show vehicle location** enabled. Restricted users need read access to the vehicle’s calendar and tracker. Switching accounts or losing the connection clears the current selection, routes and totals. When Home Assistant reports access withdrawal, the panel clears the view and discards pending results. An active track subscription also rechecks permissions in memory every ten seconds. The panel uses Home Assistant’s map when Map Tiles is available. The configured map service supplies the basemap. Ride geometry is drawn in the browser. The bundled local grid is available on older frontends and when Map Tiles is unavailable.

The panel shows 20 rides per page and keeps the five most recent pages in memory. Returning to a cached page reuses its list. When the panel goes into the background, it clears the map and pauses playback. On return, it checks the current account and location permissions. If the archive version still matches, it restores the page and rereads the selected ride’s geometry locally before displaying it. A changed archive restarts paging. With access withdrawn, the route and statistics stay cleared.

<a id="portable-rides"></a>

## Take selected rides offline

On the dashboard history map or the **Ninebot Ride Archive** sidebar, select a ride and use the comparison control to add up to four more. Focus the ride you want to open first. Under ride details, open **Offline copy** and choose **Export selected rides**. Open the downloaded HTML to see every ride’s distance, duration and energy, including the ride that was selected at export. These readings are visible with scripting off.

The file contains distance, duration and energy, with local vehicle numbers and the same ride numbers as the map. Vehicle names, archive identifiers and travel dates stay on the server. **Include precise tracks** applies to one export. It resets when the request starts, including when you need to retry. Selecting it adds locally saved coordinates after a fresh access check for every selected vehicle. The limit is 5,000 source samples per ride. A missing energy reading stays unrecorded. A simplified route with only its start and end shows two separate points. A downloaded copy remains available to whoever holds it.

For interactive comparison, choose **Open exported rides** in the [standalone replay page](#standalone-replay) and select that HTML file. It restores the selected ride and map numbers. All file reading and replay take place on your device.

**On iPhone.** Save the HTML in **Files → On My iPhone**. After disconnecting, tap it in Files. iOS chooses the viewer for that file; its **Open With** menu lists the available apps. In a document preview, each ride has its own heading and measurements. The heading marked **Selected at export** identifies the original choice. [Apple’s Files guide](https://support.apple.com/guide/iphone/iphe4bff8827/ios)

For the interactive map in Safari, first load the standalone replay page while the local server is reachable. Once the sample map has appeared, you can disconnect and choose **Open exported rides**. At a shared route marker, choose a numbered vehicle and ride. The details button and dialog name the selected ride. Closing the dialog returns focus to the button that opened it.

<a id="standalone-replay"></a>

## Try replay outside Home Assistant

From a checkout of this version, run `node examples/ride-replay/serve.mjs` at the repository root and open **http://127.0.0.1:8765/replay/**. Choose the August and September rides on different vehicles, compare their totals and drag the playback slider. The two rides share an upstream ride ID. Switching or scrubbing updates the active point while each ride’s distance and energy stay fixed.

To open the example on a phone on the same trusted Wi-Fi, pass the computer’s LAN address after the port, for example `node examples/ride-replay/serve.mjs 8765 192.168.1.20`. Replace that address with your computer’s and open the printed URL in Safari. The server serves the viewer; the selected file stays on the phone.

The [standalone replay page](../examples/ride-replay/) is included in the source checkout. It opens with sample rides and can also read an [exported selection](#portable-rides) from your device. It shares selection, route rendering and statistics with the HA map.

## Ride summaries and vehicle events

Numeric day/month/latest-trip sensors retain their meaningful identities, units and history. Use **average consumption** for Wh/km; today/yesterday averages divide energy by distance from the same complete ride set, never mix a chart distance with partial-list energy. No rides or zero distance yields no average. Monthly/today/yesterday keep distance, trip count, duration, energy and average consumption. Latest trip is one record, with distance, duration, energy, average consumption and maximum/average speed; it does not need a redundant count-of-one sensor.

An empty response that conflicts with activity already observed for the same month leaves the saved values and their original observation time in place. The coordinator retries through its normal schedule. For vehicles identified on the motor business line, paging uses the same route as the monthly query. A resumed history run completes a partially saved month on that month's original route.

**Vehicle trip event** replaces the two standalone latest-start/end timestamp sensors. Read `latest_start_time`, `latest_end_time` or the small GPS-free `latest_ride` object from the existing event entity. Event identity stays unchanged; update automations that referenced the retired sensors. The event timestamp is when HA observed an event, not the ride's physical start/end. `reported` means a new recent cloud record, `updated` a revised report, `completed` a stable completion, and `late_reported` a late completion report. Power-on is not inferred to be a ride start. Historical imports update the latest-data attributes without replaying ride events.

**Vehicle state event** emits the concrete type `powered_on`, `powered_off`, `charging_started`, `charging_stopped`, `locked`, `unlocked`, `seat_locked` or `seat_unlocked`. Each transition is published separately; `changes` retains the full same-receipt batch and `summary` describes that transition. `observed_at` is cloud observation time; `observation_revision` identifies the receipt. The legacy `state_changed` type can restore an old display but is no longer emitted. Update automations filtering that generic type.

**Enable vehicle events (Beta)** is on by default and controls both entities. You can still disable either entity individually. On startup or reconnection, observation resumes with a baseline. Gaps and unknown values break the chain of observed transitions. Each newly accepted status or trip reading can produce events once. A delayed older reading cannot repeat a charging notification or a trip revision. Completion is deduplicated across restarts. Live reports use the existing polling schedule.

Duration sensors keep seconds internally and suggest hours with **four decimals** for display. The initial migration runs once. Later changes to units and precision follow user settings. The replay card formats duration from seconds, for example **45 sec**, **31 min 46 sec** or **1 hr 2 min 3 sec**.

Diagnostic entities can appear in Recorder. Use explicit Recorder filters to exclude them. See [coverage and statistics](#coverage-and-statistics) for how monthly and daily totals are validated.

## Query Actions

Use Developer Tools → Actions or a response-capable automation/script. Identify the vehicle with its **HA device ID**. Month input is `YYYYMM`; dates are inclusive Shanghai business days. Field definitions are available for the [2.4 action schemas](../custom_components/ninebot/services.yaml) and [2.3.0](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.0/custom_components/ninebot/services.yaml).

| Action | Use and limits | Cloud / write behavior |
|---|---|---|
| `ninebot.get_first_ride_date` | Earliest saved departure and its calendar anniversary. | Local read of one vehicle. Returns Shanghai dates. |
| `ninebot.get_recorded_trips` | Date-scoped pages, `limit` 1–100, earliest departure first. Set `sort: desc` for newest first. Choose `date_basis: overlap` (default), `departure` or `end`. The end rule matches the weekly report. Existing calls using `departures_only: true` select departures. Continue a page using its original rule and order. Set `projection: departure_profile` for a single [departure hours report](#departure-hours). | Local read. Ride pages return scalars, receipts, precision, provenance, coverage and `detail_saved`. |
| `ninebot.get_trips` | One month's rides; page/limit and optional details | Local-first; explicit refresh or missing data can query cloud. Returned rows do not prove full pagination. |
| `ninebot.get_trip_detail` | Ride ID plus verified query month; optional point chunks | Local-first by default; `local_only: true` guarantees no cloud fallback. |
| `ninebot.get_history` | Bounded month-range continuation | Can fill missing months; not the same as a local date page. |
| `ninebot.get_statistics` | 1–6 months, optional daily data | Default local-only; `refresh: true` explicitly queries needed month observations, not details. |
| `ninebot.import_statistics` | Verified closed day/month aggregates | Writes to Recorder; no cloud and no `refresh: true`. |
| `ninebot.sync_history` | Incremental/range/sparse tasks, progress, verification/reconstruction | Operation-specific: sync can query cloud; verify/reconstruct are local-only. |
| `ninebot.get_entity_migration` | Identity mapping | Local-only, private identity data. |

```yaml
action: ninebot.get_recorded_trips
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  start_date: "2026-09-01"
  end_date: "2026-10-08"
  limit: 20
  sort: desc
response_variable: rides
```

Use `next_cursor` as `cursor` with identical device/date/sort. Default Action order remains `asc` for older automations. Descending cursors are single-use after successful authorization/read, expire after 15 minutes and are bounded to eight continuations/account. Local date reads support at most 1,830 days, 5,000 scanned rides and 8 MiB per call; narrow the scope on a budget error. Future/ongoing/conflicting/undated rides are not fabricated into completed history.

Descending continuation versions track the relevant vehicle catalog; unrelated vehicle/progress updates do not invalidate them. Ascending compatibility keeps its account revision fence. Reload/reopen invalidates cursors. Receipts/coverage are fresh per response, not an immutable database snapshot across calls/accounts.

```yaml
action: ninebot.get_trip_detail
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  ride_id: REPLACE_WITH_RIDE_ID_FROM_RECORDED_LIST
  query_month: "202610"
  local_only: true
  include_track: true
  point_offset: 0
  max_points: 500
response_variable: detail
```

Each detail response allows 1–2,000 points; continue from `track_summary.next_offset` even through invalid rows. Coordinate opt-in and history/tracker read permissions are required for GPS. `local_only` cannot be combined with `refresh: true`. A cloud fetch needs current live access and a unique verified vehicle/month/detail mapping: call Get trips with the correct month first if mapping is absent. Do not guess another vehicle's detail ID.

Confirmed electric motorcycles with a supported session use their own cloud route for trip details, including background preservation. If a saved ride is missing its track, fetch that ride's cloud detail again. Older rides may still return just two points or no track.

Response `field_states`, sources, units, precision and `detail_context` distinguish missing/null from zero, list facts from detail facts, geometry receipts from newer scalars, and local partial integrity from complete data. Arbitrary full raw JSON is not an Action response. Identical pure local detail reads can share only their in-flight work; consumed page cursors remain independent. Cloud calls are not automatically replayed by the card.

Restricted HA readers need read access to the vehicle's Ninebot calendar and, for GPS, tracker. Full readers follow standard HA permissions. Checks run before work and before returning; ownership/generation still applies. Synchronization mutations/statistics imports need control permission. Trusted no-user-context automations keep normal HA behavior.

With history-detail synchronization off, enabled daily sensors can still fill a capped current-month list one page per account update. This uses the shared hourly budget, ownership/pause checks and bounded retries, and stores normalized list facts only. Full-history discovery and detail/track downloads remain off. Complete local indexes are reused; missing or conflicting metrics remain explicitly unknown rather than being replaced with zero.

### Find your first saved ride date

Select a vehicle in **Developer tools → Actions → Ninebot: First saved ride date**. The action reads the earliest departure among completed rides with valid times in that vehicle’s local archive. The date follows Shanghai time even when a ride crosses midnight. Restoring older rides can move this date earlier.

Automations can call `ninebot.get_first_ride_date` and read `first_departure_date` from the response. On its calendar anniversary, `anniversary_years_today` gives the number of whole years. A February 29 ride has its anniversary on February 29. An empty archive returns `status: no_valid_record` and a null date. The local result describes saved rides. Purchase, activation and binding dates have separate meanings.

For an annual reminder, create an empty **Text** helper under **Settings → Devices & services → Helpers**. Import the blueprint, select the vehicle and its helper, then choose a phone notification or speaker announcement. The reminder runs on the anniversary in Home Assistant’s local calendar. In that action, `{{ anniversary_years }}` gives the number of years. After delivery, the automation stores the year in the helper to prevent another reminder if older rides are imported. [Import the ride anniversary blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.60%2Fblueprints%2Fautomation%2Fninebot%2Fride_anniversary.yaml)

## Coverage and statistics

The calendar, trip list and most recent saved ride share the same local selection. Browsing a long archive only checks month completeness where older rides may have dropped off a newer list. A partial list retains them. A verified complete replacement updates the visible list.

For the first locally recorded departure in a period, choose ascending order, enable **Only rides that started in the date range**, and request one row. The ordinary overlap view also includes rides already underway at the start of the first day. Both views use Shanghai dates, report missing months and retain the same filters when paging.

Cloud monthly totals, the latest returned list, accumulated local rides, saved details, geometric quality and integrity checks are **separate evidence scopes**. Stored list completeness or a zero missing-month count never proves the upstream's entire history. `upstream_history_complete` remains unverified.

Today/yesterday count, duration and Wh need a verified complete selection or locally accumulated IDs/count/distance that reconcile with the month; energy and duration additionally reconcile independently. Missing/conflicting fields stay unknown; proven empty windows return zero. Rides are attributed wholly to their Shanghai **end date**, with no invented midnight allocation. Month boundaries can require adjacent-month evidence.

Daily distance prefers the server's daily mileage chart (`server_daily_chart`); when that value is missing, verified ride distances can supply `returned_unique_rides`. Count, duration, energy and matching ride-based average consumption use the whole-ride end-date selection. Check the returned `distance_basis` before comparing these projections. Recorded-trip pages include rides overlapping the requested dates. Use daily-statistics responses for totals by ride end date.

Numeric entities retain verified values for the same date/month through a short outage or restart. Attributes preserve the actual receipt time and distinguish `current`, `cached`, `awaiting_day_close` and `reported_history`; cached values do not claim a new cloud observation. Yesterday can show its last verified same-day report while waiting for a closing report. A new day/month never inherits the previous period's totals. After setup and at Shanghai midnight, demanded trip data is scheduled promptly through the existing coalesced requests and backoff. Archive updates notify affected entities without another poll.

Strict `get_statistics` daily responses and Recorder imports still require post-day-close observations for historical days and sufficiently fresh current-day evidence. Entity display continuity does not certify a period as complete for historical import. A first-ever account can remain unknown while its index is being filled; zero-distance average consumption is undefined, with `availability_reason: zero_distance` rather than an invented average.

`get_statistics` separates server month totals from conditional daily values; omitted future padding is not a zero. Missing months invalidate the affected complete-range summary. Wh/km is matching `sum(Wh) / sum(km)`, not mean per-ride ratios; zero distance cannot produce a valid intensity. Daily/month totals reset, so they are not forced into `total_increasing` entities.

<a id="shortcut-receipt"></a>

### A ride receipt on your phone

In **Developer tools → Actions**, choose **Ninebot: Get period statistics** and select the vehicle. Enter `yesterday` or `last_week` for **Day or week** and leave the month fields empty. Last week runs from Monday to Sunday in Shanghai. You can also use `today`, `this_week`, an ISO date (`2026-11-30`), an ISO week (`2026-W49`), or up to seven consecutive dates (`2026-11-30/2026-12-02`). An open week ends today.

For an **iOS 17+ shortcut**, add Home Assistant **Perform action**, select your server, and enter `ninebot.get_statistics`. Copy the vehicle’s HA device ID from the action editor's YAML view. Set **Action data** to the following JSON.

```json
{"device_id":"YOUR_HA_DEVICE_ID","period":"yesterday","include_daily":false}
```

Pass the response to **Get Dictionary from Input**. Read `ride_count`, `distance_km`, `duration_s` and `energy_wh` from `summary`. Display them with **Show Result** or read them aloud with **Speak Text**. A blank metric means that part of the period is missing. For example, `summary.known_days.energy_wh = 5` for a seven-day scope means energy is available on five days and the week's total is unknown. Zero is a measured value. [Companion Shortcuts](https://companion.home-assistant.io/docs/integrations/siri-shortcuts/#perform-action)

Day and week receipts make one local archive read. The signed-in HA user needs read access to that vehicle's history; a restricted user needs access to its enabled Ninebot calendar. Set `include_daily: true` for dates, observations and source details. Mileage may come from the reported day chart; count, duration and Wh follow the day a ride ended. The receipt gives the number of distance days from each source. Use the month fields for server month totals or an explicit refresh.

For average energy use, read `summary.energy_intensity_wh_per_km`. The receipt divides total Wh by total km for the same rides across the selected days. Two commutes of 2 km at 80 Wh and 8 km at 80 Wh give **16 Wh/km**. If a day lacks ride distance or energy, the full-period value is empty. `summary.energy_intensity_coverage` gives the number of covered days, their ride distance, energy and weighted Wh/km. A confirmed day with no rides counts toward coverage. A period with zero distance has no per-kilometre value. These fields are available with `include_daily: false`.

To compare two completed weeks, call `ninebot.get_statistics` for one device with `period: last_week`, `compare_previous_week: true` and `include_daily: false`. A past ISO week such as `2026-W40` selects that week and its predecessor. Read the dates, Wh, Wh/km and coverage in `comparison.periods`. The changes in `comparison.difference` subtract the previous week from the selected week. [Ask the Assistant about two weeks](assistant.md#weekly-energy-comparison)

<a id="weekly-ride-summary"></a>

### A weekly ride summary at home

Import the weekly summary blueprint, choose one vehicle and set a Monday delivery time in Home Assistant’s local timezone. Add a Companion notification or an announcement as the delivery action. Use `{{ weekly_message }}` for its message. English and Simplified Chinese are available.

The summary lists the last closed Shanghai week, with rides, km, Wh and distance-weighted Wh/km. A partial metric gives the number of known days, such as **pending (6/7)**. The change from the preceding week appears when both averages have complete evidence. To build a custom notification, read the structured `weekly` response in the same action. [Import weekly ride summary](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.63%2Fblueprints%2Fautomation%2Fninebot%2Fweekly_rides.yaml)

<a id="ride-yearbook"></a>

### See a riding yearbook on your phone

Import the script blueprint, select one vehicle and choose this year through last month or the previous calendar year in Shanghai time. For phone delivery, add a Companion notification under **Action when the yearbook is ready** and set its message to `{{ yearbook_message }}`. Choose English or Simplified Chinese. For another Home Assistant action, call the script with a response variable. [Import the ride yearbook](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.83%2Fblueprints%2Fscript%2Fninebot%2Fride_yearbook.yaml) · [Blueprint source](../blueprints/script/ninebot/ride_yearbook.yaml)

Up to two local reads use monthly observations received after each month ended. The report gives km, riding time in seconds, Wh and ride count. Each metric has an `observed` value and a `covered_months` count. Coverage below `month_count` gives a subtotal, and a measured zero counts as covered. If all 12 months report distance and at least one has riding distance, `farthest_months` lists every month tied for the most km. In January, the current-year option reports that there are no completed months. The current Home Assistant user needs access to the selected vehicle’s history.

<a id="android-ride-glance"></a>

### Yesterday’s rides on Android and Wear OS

Add a **Template** widget on your Android home screen or a **Template** tile from the Companion app’s Wear OS settings. Replace the three example IDs with the count, mileage and energy sensors for one vehicle.

```jinja
{% set count = 'sensor.example_yesterday_ride_count' %}
{% set distance = 'sensor.example_yesterday_mileage' %}
{% set energy = 'sensor.example_yesterday_ride_energy' %}
{% macro value(id) -%}
  {{ ([states(id), state_attr(id, 'unit_of_measurement')] | reject('none') | join(' ')) if has_value(id) else 'Pending' }}
{%- endmacro %}
<b>Yesterday’s rides</b><br>Rides {{ value(count) }} · Distance {{ value(distance) }}<br>Energy {{ value(energy) }}
```

The widget follows those three entity states and their displayed units. A missing reading appears as **Pending**. Wear OS schedules tile updates. To ask about a different period, open the **Assist** tile with a conversation agent that has access to Ninebot. [Android widgets](https://companion.home-assistant.io/docs/integrations/android-widgets/#template) · [Wear OS tiles](https://companion.home-assistant.io/docs/wear-os/#tiles)

<a id="empty-archive-month"></a>

### When the list of rides changes

A complete monthly response or a verified run through every page identifies the rides in that vehicle's month. If a later response lists only part of the month, rides withdrawn by the complete list stay out of maps, calendars and daily totals. An explicit later listing can bring one back. For example, after a complete list of A and a partial page of A and C, the archive shows A and C. A count of three still means one ride is unaccounted for. A saved track for B remains available for backup and recovery.

The account archive carries these observations across restarts and selected-vehicle imports. Upgrading recovers the most recent exact list when its local source is still available. An older partial archive can continue to show previously seen rides until a complete list supplies the missing evidence.

### A restored month reports zero rides

An older backup can contain three saved trips and a later month summary reading zero. The map, calendar and local Assistant keep those three trips available with their saved details while list coverage is unverified. A matching original empty list or a verified empty page chain confirms the zero and removes those trips from the current list. Their archived records and details remain available for recovery. If this happens while paging, start a fresh query in either sort order.

### Native charts

```yaml
action: ninebot.import_statistics
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  start_month: "202608"
  end_month: "202609"
  include_daily: true
response_variable: imported
```

Import reads existing data and queues up to eight native series: day/month distance (km), energy (Wh), ride count and duration (s). Recorder must run; HA timezone must be `Asia/Shanghai`. Only closed verified periods enter; no spreading monthly Wh across days. `status: queued` means queue acknowledgement, not a durable commit. Repeated imports compare the committed values, cumulative sums and metadata first. Identical series return `status: unchanged` with `unchanged_points` and queue no writes; chart configurations remain available. Changed periods replace previous values, and corrections rebuild later cumulative sums without double counting. Missing updates retain prior verified points with warnings. Incompatible metadata/units or over 12,000 points/series reject the batch.

New Recorder series use the authenticated account and vehicle. On the same HA installation, removing and re-adding that account keeps the series IDs. Imports continue an existing 2.2.x series when its configuration entry can be traced to this account. If several series exist for a metric, the response names the one updated in `statistic_id` and lists the others in `other_statistic_ids`. Existing charts keep their references and Recorder labels. The returned card uses the current vehicle name and language. Changing the display name alone queues no writes. For an entry removed before this mapping was available, keep its old chart ID for historical viewing. Ride database exports carry rides only. For a move to another installation, restore the local mapping from a Home Assistant backup and include the Recorder database. Back up an externally hosted Recorder database separately.

Use returned `dashboard_cards` or the actual returned `statistic_id`:

```yaml
type: statistics-graph
title: Daily distance
chart_type: bar
period: day
days_to_show: 90
stat_types: [change]
entities:
  - entity: ninebot:REPLACE_WITH_RETURNED_DAY_DISTANCE_ID
    name: Distance
```

Enable HA's History integration for statistics cards. It normally loads through `default_config`. Use `period: month` for monthly series and a separate card for each unit. Native graphs and calendars have their own date controls. Adjust the display window to see older imports, or call `get_statistics(refresh: false)` for a specific range.

### Calendar and events

```yaml
type: calendar
entities: [calendar.REPLACE_WITH_VEHICLE_RIDE_CALENDAR]
initial_view: dayGridMonth
```

The read-only calendar shows valid past ride times/metrics from local storage. It does not fetch missing months/details or write Recorder. Its current state may be `off` when only past rides exist; browse dates rather than attributes. Complete-list withdrawals can remove current selections while preserving evidence; partial omissions retain known rides. Queries are bounded to five years, 5,000 rides and 8 MiB. Newer HA can subscribe to changed calendar ranges; older supported HA can navigate/read normally.

<a id="retained-calendar"></a>

**Removing and adding an account again.** Keep the local history database when you remove the account. After signing back in to the same account, enable **Ride calendar** again. Once the calendar has saved its identity in a writable archive, each previously recorded ride keeps its Home Assistant event ID, even after several removals. Check the calendar selected on your dashboard if Home Assistant created a new entity.

The first setup with this change preserves the IDs in use at that point. It cannot identify earlier subscriptions or remove copies already imported into a personal calendar. Deleting the archive starts a new calendar identity. A Ninebot archive import keeps the destination’s identity. [ICS downloads](#export-ride-calendar) keep their own IDs.

Trip Event state is the timestamp of the most recent report/update/completion event, not last-ride end. Completion requires at least two independent successful travel observations with the relevant ride facts unchanged for at least ten minutes; startup/re-enable sets a baseline and does not replay historical rides. IDs are durably deduplicated; later corrections can emit a report-update event, but never repeat the completion event. Unknown before the first new event is expected. Restored event timestamps never trigger automations; rides during downtime can be missed.

A native `type: map` card with the location tracker and `hours_to_show: 24` displays positions recorded by Home Assistant. Open the bundled history map to play a trip saved in the account archive.

An interrupted historical month read may already have a complete verified page on disk. Once its claim or retry delay expires, the scheduler checks local page evidence first. A matching page advances discovery even when the hourly budget is exhausted. Active claims and future retry deadlines still take precedence.

## Verification and recovery

The account-scoped SQLite archive holds normalized facts and credential/profile-redacted compressed business evidence. Each detail can retain the latest payload and independently selected better geometry; a newer simplified/empty response must not erase a better saved route. When the same vehicle and ride are indexed in more than one month, each saved detail keeps its original source month. There is **no automatic TTL**, but quota/disk/backup settings apply. 180-day cloud observations are not a contractual retention guarantee. Protect saved details before the server potentially simplifies them.

Quota exhaustion pauses writes instead of silently evicting rides. Healthy reads and ordinary telemetry can continue when storage permits; structural startup failures remain strict. HA pre/post-backup hooks pause/drain archive writes and keep allowed reads available; they do not create/upload a backup themselves. See [upgrade and rollback](migration.md#archive-schema-and-rollback).

| Local operation | Contract |
|---|---|
| `verify` / `verify_continue` / `verify_status` | Bounded payload/reference audit; manual calls inspect at most eight objects. Background local audit uses the existing timer, checkpoint and low priority, not cloud budget. |
| Object receipts | Identity/hash/source/checker-bound evidence; unchanged receipts can avoid re-decoding, daily bounded deep checks still catch latent corruption. A receipt is not a future disk guarantee. |
| Quarantine | Retains bounded corrupt bytes without deleting sources; oversized objects stay in place, missing objects are recorded as missing, not copied. |
| Partial read | Validates latest and selected geometry independently; a surviving role is readable with explicit integrity/source warnings. Writes remain strict; a partial read does not clear Repair. |
| `reconstruct` / `reconstruct_continue` / `reconstruct_status` / `reconstruct_pause` / `reconstruct_cancel` | Durable local reconstruction from retained evidence with a private recovery point, identity/ownership/reference/byte budgets. No cloud download or guessed data. |
| Recovery-source search | Searches only managed copies, with persisted bounded continuation and exact digest/owner/ride/source checks. Captured filename bounds are not an immutable filesystem snapshot. |
| Missing-object startup recovery | Narrow validated schema-5 recovery from managed copies; preserves the original before atomic publication. Arbitrary schema/index corruption is not automatically repaired. |

Reconstruction keeps `.recovery-<job_id>.sqlite3` beside the archive, space-checks before copying and verifies its hash. Active reconstruction recovery points remain available for the job. Successful account consolidation removes verified inactive copies after their evidence has been merged. Missing/invalid recovery points enter `blocked_recovery` without endless retries; restore the matching original before explicitly continuing. A backup may itself contain an invalid derived index and is not a certified restore image.

Quality-only corrections keep newer scalar observations and selected geometry. Explicit identity contradictions, missing parents/links or unprovable memberships stay unavailable/blocked. Byte-corrupt roles can be restored only from exact matching managed originals after bounded quarantine; partial repair preserves readable roles and reports gaps. Old checker jobs retain their cursor and cannot retroactively certify a wider new contract. Verification of raw objects, references, normalized projections and cloud completeness are separate scopes.

Use the current `sync_status`, `verify_status` or reconstruction result to distinguish pending/invalid/repaired/with-gaps outcomes. Do not delete private storage or manually replace a live database to improve a percentage. Keep unresolved Repairs and evidence for supported recovery. Detailed boundaries live in [architecture](architecture.md#storage-and-integrity); original version-specific behavior remains in [release history](../CHANGELOG.md).

History belongs to the authenticated account, not the configuration entry. Removing/re-adding an account retains and reconnects its archive by default. Use the [archive export/import tools](guide.md#export-and-import-history-databases) for selected vehicles or multiple accounts; imports merge facts and better tracks without starting cloud queries. Distinct historical page evidence from merged sources remains inside the canonical account database; an absent discovery baseline can resume validated committed page coverage with in-flight request claims reset; an existing local baseline is never replaced.

Some backups index one ride under adjacent source months. Merge accepts the overlap when one validated archive proves both memberships for the same account, vehicle and ride, and the detail identifiers agree. Importing either backup first retains the newest measurements and best verified route. A conflicting identity or unproven membership stops the import and leaves the original archive available.

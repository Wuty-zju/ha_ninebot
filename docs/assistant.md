# Ninebot Assistant

[简体中文](assistant_zh.md) · [Setup](#enable-it) · [Tool reference](#ask-about-local-data) · [Permissions](#privacy-and-limits) · [History tasks](#reviewable-history-tasks-beta)

Ask about a vehicle’s latest reading, an archived ride or a statistic. Ninebot returns local evidence to the conversation host you already use. For earlier versions see the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/assistant.md) and the [single-API upgrade](#upgrade-to-the-single-ninebot-api).

<a id="ninebot-assistant--21-preview"></a>

<a id="compare-saved-rides"></a>

## Ask about two rides and open them on the map

Ask “Compare my Monday and Friday commutes. Which used less electricity? Which used less per kilometre?” Identify the vehicles and dates if several rides match. The `compare_recorded_trips` tool accepts two to five local ride references in the order selected. Grant **Individual trips** on each vehicle. An AI Task pinned to one vehicle can compare rides on that vehicle. For different vehicles, use the Ninebot API or an unpinned task with access to each.

A 1.2 km ride using 90 Wh consumes less energy in total than a 2.4 km ride using 120 Wh. The second ride is more efficient at 50 Wh/km versus 75 Wh/km. Together they use 210 Wh over 3.6 km, or 58.3 Wh/km. Missing energy gives a coverage count and an unknown combined result. A measured zero counts; a zero-length ride has no Wh/km.

Choose the map link in the answer to replay that exact selection in Home Assistant. The link lasts ten minutes and is bound to the requesting HA user. Opening it requires current archive, tracker and location access on every selected vehicle. The text comparison can work with scalar access alone. Coordinates stay in the map client. [Using the replay controls](history.md#ride-keepsakes)

Ask “Which of these rides was both quick and efficient?” The comparison returns the original positions of rides unbeaten on duration and Wh/km together and counts the rides with both measurements. Equal consumption rates keep every tied ride, even when the journeys have different lengths. Values that only look equal at the displayed precision retain their measured order. The selection can span vehicles and dates.

If you ask how to choose a commute, **Search help** can return the comparison steps with a versioned guide citation. A question about your own rides uses **Compare selected recorded rides** with the current selection. It reports how many rides had both duration and usable Wh/km. After removing a ride, the next comparison uses the order shown in the last reply.

Select two to five saved rides and ask “Did these rides overlap?” The answer gives each pair’s common time in Shanghai time. Rides meeting at an endpoint have zero overlap. Missing or conflicting times remain unknown. The comparison uses departure and arrival clocks, including for older rides with only two map points.

<a id="charging-report"></a>

<a id="charge-progress"></a>

## Check charging from your phone

Ask “How long have you seen this vehicle charging, and how much has the battery level changed?” Use `get_vehicle_status` with `metric: charge_progress`. The [current report](guide.md#charge-progress) runs through the last successful vehicle update. If Home Assistant missed the start, the Assistant can still report a fresh battery level. It leaves elapsed time and change unknown. No meter data goes to the Assistant.

Ask “Is my vehicle charging, and how much power did it report?” **Vehicle status** access lets Assist or MCP get a charging report from one cached vehicle. The status reading gives the main battery percentage and charging flag. The separate battery reading gives charging power in W. Each shows its own observation time and freshness. A reported 0 W stays zero. The time to full is unknown when the time field is empty or its format is unverified.

Ask “How many percentage points to 80%?” to include a target. The tool calculates the gap from a fresh main-battery reading. An older observation stays visible with its time, while the current gap stays unknown. To be notified when the threshold is crossed, set up the [charge alert](guide.md#charge-alert).

In the iOS Companion app, use **Assist prompt** with a Ninebot-enabled conversation agent. In Shortcuts, **Perform action** can call `ninebot.ask` with the same question, the selected device and a configured tool-capable AI Task. Read `answer.text` from the response. A query uses the last readings already received by Home Assistant. [Companion Shortcuts](https://companion.home-assistant.io/docs/integrations/siri-shortcuts/)

For a day or week on your phone, a shortcut can also call the native statistics action directly and display a receipt. [Day and week receipt](history.md#shortcut-receipt)

<a id="battery-pack-readings"></a>

## Read individual battery packs

Ask “What temperature did my second battery pack report?” or “Which packs support cycle counting?” With **Vehicle status** access, `get_vehicle_status` accepts `metric: battery_packs`. The first four packs appear in report order. Use `pack_index` from 1 to read one pack, including later entries. Positions apply to that observation and can change when batteries are exchanged.

Each row gives the available voltage in volts, temperature in °C, and cycle count when counting is supported. The reply includes the local observation time and marks a stale reading. An explicit empty list contains zero packs. If the report omitted the list, the count is unknown. The query uses the cached battery report.

The same report includes the main battery chemistry and the vehicle’s reported support for Apple Find My and cycle counting. A missing flag stays unknown. Pack counts follow the returned list. A pack can carry its own cycle-count reading, while Find My support describes a feature and gives no location or pairing state.

<a id="open-one-ride"></a>

## Open one saved ride

Ask “Show me the route for my ride home last Friday.” Select the vehicle and departure time if several rides match. The Assistant can resolve the ride from the local archive, read its saved detail and return **Open this ride on the map**. The panel draws the saved route. Select **Recorded time** to see where Home Assistant observed each chosen vehicle at a particular time. A ride with only endpoints still shows those positions. [Map and timeline](history.md#replay-saved-routes)

A single-ride map link lasts ten minutes and belongs to the signed-in Home Assistant user. The vehicle must have saved points and you must have location and tracker access. In an external MCP client, open the returned path on the Home Assistant instance you connected. For an ordinary question about distance or duration, the tool reads just the scalar detail.

<a id="ask-map-selection"></a>

## Ask about rides already on the map

1. On the Ninebot dashboard card or in **Ninebot Ride Archive**, select two to five rides, then choose **Ask about these rides**. The numbered list follows the map selection order, including rides on different vehicles.
2. Enter “What if we drop the second ride?” The answer lists the remaining rides in order and numbers them again for the next question. The original map selection stays available for a new comparison.
3. Ask “How far did we ride in total?” The answer uses the current list. Check the ride numbers beside the energy subtotal to see which rides it covers.

The map reads scalar values directly from the local archive. These questions work without configuring a conversation model. Automations can send the returned `selection_ref` and a `question` to `ninebot.ask`. The reference is valid for up to ten minutes from the initial selection. Every follow-up checks the original user's current access to all participating vehicles, including a vehicle removed from the comparison. The map clears the answer when access is withdrawn.

<a id="selected-distance"></a>

### Total distance for selected rides

From 2.5.7, rides count towards the distance total even if the vehicle reported no energy use for a ride. Take three rides of 1.2 km at 90 Wh, 2.4 km at 120 Wh and 0.7 km with no energy reading.

| Selection | Total distance | Rides with measured energy | Average across all selected rides |
|---|---:|---|---:|
| Rides 1, 2 and 3 | 4.3 km | Rides 1 and 2 cover 3.6 km at 210 Wh, or 58.3 Wh/km | Unknown |
| Drop ride 2 | 1.9 km | Ride 1 covers 1.2 km at 90 Wh, or 75 Wh/km | Unknown |
| Drop ride 3 from the original list | 3.6 km | Both rides total 210 Wh | 58.3 Wh/km |

For a distance question, pass `metric: distance_km` to `compare_recorded_trips`. Read the total from `combined.distance_km`. A missing distance leaves that total unknown. The count in `quality.known.distance_km` includes recorded zeroes. The energy subtotal uses `known_subset.distance_km` for rides with both a positive distance and a recorded energy value.

<a id="ride-departure"></a>

### Check a departure using saved rides

In 2.5.9, select rides on the [Home Assistant map](history.md#map-departure) and open **Ride details → Departure check**. Choose the vehicles you might take, the reserve and, optionally, a minimum charge. The check reads the local archive and the most recent valid status for each vehicle. It works without a model or track points.

| Plan for the three rides above | Distance checked | Assistant tool inputs |
|---|---:|---|
| Ride all legs once | 4.3 km | `route_mode: continuous` |
| Follow ride 2 out and back | 4.8 km | `route_mode: round_trip`, `ride_position: 2` |
| Compare vehicles on the route of ride 2 | 2.4 km | `route_mode: same_route`, `ride_position: 2` |

**Assist and MCP.** Take the latest `selection_ref` from `compare_recorded_trips`. Send it with one of the choices above to `compare_trip_range` for two to five selected `vehicle_refs`, or `get_vehicle_status` with a single `vehicle_ref` and `metric: precise_range_km`. Positions start at 1 in the current list. Leave out `distance_km`. If a required leg has no distance or the total is zero, choose another route. A missing energy reading does not change the distance.

**Change one condition.** A successful check returns a `departure_ref` for the plan, including plans entered in kilometres. To change just the reserve, call the same tool with that reference and `reserve_km: 5`. The rider can also use the following Home Assistant action with the returned reference.

```yaml
action: ninebot.ask
data:
  departure_ref: "<latest departure_ref>"
  question: "Reserve 5 km"
response_variable: updated_check
```

Use the new `updated_check.departure_ref` to ask “Minimum battery 90%” or “Check again”. These specific follow-ups run locally without an AI Task. Each check preserves the vehicle order, route and unchanged thresholds, reads the current local data and checks access to every source and target again. A new route or vehicle list needs a new check. Only the original user can reuse a reference, for up to ten minutes from the first check or the original ride selection, whichever expires first. A follow-up does not extend that time.

Keep each number together, for example “reserve 5.5 km”. If you remove an account or change its Assistant permissions, start a new check for any plan that used that account.

<a id="ride-follow-up"></a>

### What is the total distance without the second ride?

From 2.5.8, the first AI Task call in `ninebot.ask` can ask for total distance or overlap between rides. Selecting a device binds the task to that vehicle. Otherwise each ride needs its own vehicle reference. For a tool call choose either `metric: distance_km` or `include_clock_overlap: true`. Missing times leave overlap unknown. Two recorded intervals that do not intersect give zero seconds.

For the three rides above, run these next steps as the same Home Assistant administrator. Here `first` is the `response_variable` from the initial ride comparison.

```yaml
- condition: template
  value_template: "{{ first.selection_ref is defined and first.outcome == 'evidence' }}"
- action: ninebot.ask
  data:
    selection_ref: "{{ first.selection_ref }}"
    question: What is the total distance without the second ride?
  response_variable: remaining
```

The follow-up reads the local archive without another model call. The answer is **1.9 km**. Rides 1 and 3 become 1 and 2. Use `remaining.selection_ref` for the next question. The second ride means position 2 in that list. Choose the vehicle again to switch vehicles. A map link appears only with replay access.

## Enable it

1. On a compatible Home Assistant installation (native tools supported from **2026.11**), open **Settings → Devices & services → Ninebot → Configure** for the account. Select **Configure Ninebot Assistant**, then **Enable Assistant for this account**.
2. Choose a vehicle. Grant the reads you want to share. **Edit another vehicle** repeats this step before saving. A newly discovered vehicle has no Assistant grants.
3. Choose **Ninebot** in a tool-capable conversation agent or the native MCP Server. Sign in as an active HA administrator. Try “How many rides did I take yesterday?” with a vehicle granted **Summary statistics**.

| Vehicle setting | What a host can receive |
|---|---|
| Vehicle status | Cached scalar observations such as battery charge or lock state, with freshness. |
| Summary statistics | One vehicle’s day or month metrics, units, coverage and a guided check of one metric. |
| Individual trips | A local ride list and saved scalar details, including the ride references needed for the next query. |
| Sync health | Archive coverage, saved counts and the scheduler’s recorded state. |
| History tasks | A separate level for previewing gaps, reading your tasks or submitting a request for human approval. |

Each private call checks the signed-in user, current vehicle ownership and the grant for that operation. A settings change while a call is running can invalidate the entire result. Enabling vehicle controls on the device page grants no Assistant permissions.

## Choose a host and model

| Entry point | Setup | Response |
|---|---|---|
| Assist / Conversation | Select the **Ninebot** tool collection in your existing conversation agent. | The host composes its reply from tool results. |
| External MCP client | Connect to HA’s authenticated MCP Server. Use `/api/mcp/ninebot` for the dedicated collection. | Native MCP tool schemas and results under the signed-in HA user. |
| Automation / Developer tools | Pass a tool-capable `ai_task` entity to `ninebot.ask`. | A bounded set of verified tool results and a display answer for supported results. |

The model can run locally or with a provider. A host that offers MCP prompts can also load the Ninebot prompt using its prompt picker. The integration uses the host’s model and HA’s authentication. [Home Assistant LLM API](https://contributors.home-assistant.io/core/internals/llm-api/) · [MCP Server](https://www.home-assistant.io/integrations/mcp_server/) · [AI Task](https://www.home-assistant.io/integrations/ai_task/)

## Check MCP API selection

The main URL `/api/mcp` follows the native MCP Server options. Turn off **Expose all AI tools** to restrict it to the selected collections. **Read-only** on that URL filters out the application-writing tool. With **Expose all AI tools** enabled, newly registered collections also become available.

The dedicated `/api/mcp/ninebot` URL selects the Ninebot API directly. It uses the per-vehicle permissions even when the main endpoint’s selection or read-only filter differs. Set a vehicle’s task level to **Off** or **Preview only** to prevent applications across all hosts. The catalog has eleven query tools, four task preview/status tools and one application tool. Household totals require two distinct vehicles with statistics access. Range comparison needs two with status and precise-range access. Discovery is the union of permitted operations. Calling a listed tool for another vehicle still requires that vehicle’s grant. [MCP configuration](https://www.home-assistant.io/integrations/mcp_server/#configuration-options)

## Query through an existing AI task

```yaml
action: ninebot.ask
data:
  ai_task_entity_id: ai_task.your_model
  device_id: your_ninebot_device_id
  question: How many rides did I take yesterday?
response_variable: ninebot_answer
```

Read `outcome` first. With `evidence` or `partial`, read `results` or display `{{ ninebot_answer.get('answer', {}).get('text', '') }}`. The optional `answer.text` is assembled from locally validated receipts. Its `request_ids` identify the supporting calls. A host may word its own answer differently.

If multiple vehicles match, `needs_input` can return `next_step.choices`. Pick the intended HA device and repeat the question with its `device_id`. This also works for identically named vehicles. With an explicit target, the tool call is bound to that vehicle. The query Action is read-only and supports an explicit selection outside the first discovery page. A denied call discards private evidence.

<a id="daily-follow-ups"></a>
<a id="weekly-activity"></a>

## Which days did I ride last week?

With **Summary statistics** access, ask “Which days did I ride last week?” The Assistant reads the local archive once and returns one row per Shanghai date, Monday to Sunday. This week ends at today’s observations. Each row distinguishes rides that ended that day, a confirmed zero, mileage reported without a matching count, and a gap in the records. The current day stays open.

The native tool is `explain_statistics` with `metric: weekly_activity` and `period: last_week`, `this_week` or a date in that week. A ride crossing midnight counts on its end date. The daily mileage chart can assign distance differently. Ask about an individual day’s coverage to check the page receipts and mileage sources.

### How much energy did our two vehicles use yesterday?

Select the vehicles, then ask “How much energy did these two use yesterday, in total and per kilometre?” Assist or MCP reads the selected archives for the same Shanghai day or week. Its answer gives each metric’s coverage. If either vehicle is missing energy, the combined Wh stays unknown. If the saved rides account for 300 Wh over 12 km, their average is 25 Wh/km even if the daily mileage chart reports 13 km. A task bound to a single vehicle can use its own statistics.

<a id="weekly-energy-comparison"></a>

Ask “Did I use less energy per kilometre last week than the week before?” Use `explain_statistics` with `metric: weekly_energy_comparison` and `period: last_week`, or give a date in a completed week. Both weeks come from one local archive read. The answer gives total Wh, weighted Wh/km, coverage and the signed change for each measure. A verified week with no riding has 0 Wh and no rate. A week with missing energy has an unknown total.

A gap now includes the available reason, such as a missing month, an observation taken too early or an incomplete ride list. Older archives can report zero without an original list. A matching month response or verified empty page is required to count a confirmed quiet day.

### What time do I usually leave?

The receipt lists the total ride count and the count in each busiest hour separately. With five rides and two each at 07:00 and 18:00, both hours appear. The local archive supplies the date range and hourly counts.

Ask “What time did I usually leave in the last four weeks?” Choose a vehicle. The assistant counts departures in 24 hourly buckets for the last 28 **completed** Shanghai dates and reports every busiest hour, including ties. A midnight departure belongs to the new day. A record with unusable times can leave the period only partly covered.

“And the other vehicle?” reuses the exact dates in the preceding answer and checks the other vehicle’s current statistics permission. The report comes from the local archive and contains only counts. In an MCP client use `get_statistics` with `metric: departure_hours` and `period: last_28_days`. A receipt’s `start_date` and `end_date` can be reused as `YYYY-MM-DD/YYYY-MM-DD`.

<a id="compare-trip-range"></a>

### Will the reported range cover a planned trip?

Ask “I have 24 km to ride and want to keep 8 km in reserve. How much range would remain?” Supply the whole route, including the return if relevant. With 40 km of fresh **precise range**, the answer gives a margin of 8 km and the observation time. When the reading is missing or stale, the answer explains the gap. The tool checks current vehicle consent and permission to read its precise-range sensor before returning the result. In MCP use `get_vehicle_status` with `metric: precise_range_km`, `distance_km` and optional `reserve_km`.

For two to five vehicles, leave the conversation unbound and select the vehicles by their Home Assistant references. Ask “Compare the first and third vehicles for a 24 km round trip with 8 km in reserve.” For matching names, use the references shown by `get_vehicles`. Results follow your selection order. A reading of 32 km just meets the plan. If the first vehicle is short and the other has a stale reading, the answer stays open.

The [same local action](guide.md#compare-trip-range) serves automations and the Assistant. It reads no coordinates and makes no vehicle requests. Losing access to one of the selected vehicles prevents the comparison from returning any readings.

<a id="departure-plan"></a>

### Which vehicle meets both requirements?

> Compare the two vehicles above for a 24 km round trip. Keep 8 km in reserve and start with at least 80% charge.

A scooter reporting 32 km at 79% falls short by one percentage point. A second reporting 31.9 km at 90% falls short by 0.1 km. Neither qualifies. To try a shorter reserve, ask “What if I keep just 5 km?” Check the answer for the total distance, reserve, charge threshold and each vehicle’s observation time. The second scooter qualifies if the readings stay the same.

From 2.5.4, pass `target_percent` (1–100) with `distance_km` and `reserve_km` in **one** `compare_trip_range` call. For one vehicle, use `get_vehicle_status` with `metric: precise_range_km` and the same plan. Use [`meets_plan` for each vehicle](guide.md#departure-plan). A known shortfall rules it out. Without a shortfall, a missing reading leaves the decision open. Checking both values requires status access and read permission for both sensors. Omit the threshold for a range-only answer.

A changed plan needs a new comparison. In a conversation, keep the previous tool call and the vehicle order available. If a client only has a text summary, restate the full plan and verify the new receipt. The `ninebot.ask` action produces no verified answer when the model skips the read. The status overview omits a restricted main battery level. A direct request for it or for the charging report requires read access.

### Longest rides in a month

Ask “How long was my longest ride last month?” The statistics tool can check both the longest duration and the longest distance; they may belong to different rides. Use `explain_statistics` with `metric: monthly_ride_records` and a month. A local automation can call `ninebot.get_statistics` with the same start and end month and `include_ride_records: true`. The result gives the largest measured values, ties and coverage. A whole-month record requires a closed month, a verified ride list and a valid reading for every ride. An incomplete archive gives the best observed value among saved rides. A ride may already be listed when its distance arrives later. The response dates the reading with its latest eligible observation and keeps the original month receipt in `month_received_at`.

Ask “How many days did I ride this month, and what was my longest streak?” Use the same statistics tool with `metric: monthly_riding_days`, or request one month from `ninebot.get_statistics` with `include_daily: true`. One saved, identifiable ride ending on a Shanghai date confirms a riding day even when the monthly list has a gap. A verified closed day with zero rides breaks the streak. The answer gives the longest confirmed run and its dates. When unresolved days could extend it, the answer also gives the upper bound. Today's open date stays pending until a ride is observed.

<a id="day-map"></a>

### Open a day from the weekly report

Say “Show the rides from last Tuesday on the same map.” Select the vehicle if needed. **Individual trips** access lets the Assistant look up that day's saved rides. A day shown in the weekly report uses the Shanghai date when each ride ended, including a ride that ended exactly at midnight. On the first day of a month, the local list also checks the previous month's archive.

The Assistant requests up to six rides for that date. For one ride it can offer a replay link. For two to five it can offer one comparison map. At six rides or another page, choose the rides to compare. Map access is checked again when the link opens. If no rides match, the reply describes the local selection. Ask about daily coverage to find out whether the archive is complete.

<a id="daily-coverage"></a>

## Were all of yesterday’s rides recorded?

Give the Assistant **Summary statistics** access to the vehicle and ask “Were all of yesterday’s rides recorded?” The local check groups distinct rides by their end date in Shanghai time. It compares their distance with the saved cloud daily chart and, when available, the daily total repeated on individual ride rows. A repeated total contributes once. The tool is `explain_statistics` with `metric: ride_coverage` and a single date or `yesterday`.

A cloud report with zero rides and an explicit empty list (including `null`) can verify an empty month. If the list key is absent, the mileage chart remains useful but the ride count alone cannot verify coverage. For the first Shanghai date of a month, both monthly observations must extend beyond that day to capture rides that ended after midnight.

| Answer | What the archive shows |
|---|---|
| Mileage matches | The month’s ride IDs are accounted for, an observation covers the end of the day, and the daily totals agree at their reported precision. A verified empty day can show zero. |
| Repeated page or missing pages | A repeat returned no new ride IDs. A missing page means the saved list falls short of the reported count. The month-level gap can leave the requested day uncertain even when its mileage matches. |
| Mileage differs or coverage is unverified | The available totals disagree, or the archive lacks sufficient identity, time or source evidence. For an open day the answer remains provisional. |

The reply gives observed ride count, kilometres and the local receipt time. A trip may have a complete list entry and an endpoint-only route. The check reads the local archive without fetching details. With **Vehicle status** access you can also ask whether ACC is on or the seat latch is locked. These readings describe accessory power and the latch respectively.

<a id="statistics-follow-ups"></a>
<a id="compound-statistics"></a>

## Follow up on a statistic

Start with a single measure and a selected vehicle. Each follow-up reads the archive again under the caller’s current permissions. Two vehicles can share a name, so the selection uses the Home Assistant device ID.

| Follow-up | What changes | What carries forward |
|---|---|---|
| “What about yesterday?” or “What about last month?” | The period, relative to the new question’s date in Asia/Shanghai | Vehicle and metric |
| “And energy use?” | The metric becomes total energy consumed in Wh | Vehicle and exact start and end dates |
| “And the other one?” | The vehicle, if there is exactly one other visible choice with statistics access | Exact dates and metric |
| “How much energy did the other vehicle use last month?” | Vehicle, period and metric together | The previous device ID identifies which vehicle to leave out |

For example, ask about last month in November and follow up on energy use in December. The answer still covers October 1–31. A month-to-date receipt records the last included day. If the archive now offers a longer monthly summary, the tool asks you to confirm the expanded period.

<a id="vehicle-choice-follow-up"></a>

**Choosing from a numbered list.** Ask on November 30, “How much energy did the other vehicle use last month?” With three vehicles called City, the Assistant lists the two alternatives in order. Reply “the second one” to select the second entry on that list. Even on December 1, the query still covers October 1–31 in Wh. A change to the permitted roster never shifts the numbering.

For `ninebot.ask`, pass the returned `next_step.query_context` with the reply. A picker may still send an explicit `device_id`. Assist and MCP clients show the choices in the returned order. When the user picks a number, call `get_statistics` with just that row’s `choice` value. Home Assistant holds the original vehicles, metric and cutoff for 15 minutes. If the menu expires, ask for the choices again. The tool checks both vehicles’ current statistics access before returning a fresh receipt. An unavailable choice produces no reading.

Assist and MCP clients use the latest single-metric receipt’s `query_context`. It contains `device_id`, `metric` and either `date` or `month` with `through_date`. Pass that selection to `get_statistics` as `vehicle_ref`, `period`, `metric` and, for months, `through_date`. For one change, use a short value such as `last_month` or `energy_wh`. A combined follow-up uses one object, for example `"change": {"vehicle": "other", "period": "last_month", "metric": "energy_wh"}`. For an object, choose `previous` or `other` explicitly. Ninebot resolves the vehicle and the preceding Shanghai calendar month, then reads the requested total once. If several vehicles could be meant, choose one first. A revoked statistics grant ends the query without returning a value.

In an automation, pass the complete selection back to `ninebot.ask`. An explicit `device_id` pins the Action to that vehicle.

```yaml
action: ninebot.ask
data:
  ai_task_entity_id: ai_task.your_model
  question: And energy use?
  query_context: "{{ ninebot_answer.query_context }}"
response_variable: next_answer
```

The new receipt identifies the source, observation time and coverage. If access changes during a read, Ninebot discards that result. Conversation hosts manage messages already displayed in chat.

## Ask about local data

| Native tool (`ninebot__` prefix) | Inputs | Reads |
|---|---|---|
| `get_vehicles` | None | Authorized HA references, labels, `allowed_reads` and local readiness flags. |
| `get_vehicle_status` | `vehicle_ref`, optional `metric` and metric-specific inputs | For a charge target, use `metric: charging_report` with `target_percent: 80` (1–100). For one [battery pack](#battery-pack-readings), use `metric: battery_packs` with its report position. Use `precise_range_km` for a [departure](#ride-departure). |
| `compare_trip_range` | Two to five distinct `vehicle_refs` and a distance or [ride selection](#ride-departure). Optional `reserve_km`, `target_percent` and `language`. Resume with `departure_ref`. | Returns each vehicle’s margin, receipt time and result. Requires current status access for every vehicle. |
| `get_household_statistics` | Two to five distinct `vehicle_refs`, `period`, optional `language` | Shared day, week or closed Shanghai month (`last_month` or `YYYY-MM`). Returns distance, total Wh, weighted Wh/km and per-metric coverage. Each vehicle requires Summary statistics access. [Monthly report](guide.md#household-calendar-month) |
| `get_statistics` | Vehicle, `period`, optional `metric`, `other_vehicle`, `through_date`, `change` | Business-day or monthly statistics. Use one metric for a numerical question. |
| `explain_statistics` | Vehicle, `period`, `metric`, optional `language` | One metric, its quality and any further evidence justified for that vehicle. |
| `get_recorded_trips` | Vehicle, `start_date`, `end_date`, optional `sort`, `date_basis`, `limit`, `cursor` | Lists up to 31 days, default 10 and maximum 20 rides per page. Newest first by default. Use `date_basis: departure` for the first departure in a period (`sort: asc`, `limit: 1`) and `end` for a weekly report day. The default, `overlap`, includes rides underway at midnight. The first departure page flags saved rides with incomplete times that could fall in the range. Each page reports any entries omitted for conflicting timestamps. |
| `compare_recorded_trips` | Two to five ordered `rides` with `vehicle_ref`, `query_month`, `ride_id`; for follow-ups, `selection_ref` and an optional one-based `exclude_position` | [Total distance](#selected-distance), per-ride Wh and Wh/km, weighted results, measured positions and their distance. A separate map link requires replay access. |
| `get_trip_detail` | Vehicle, `ride_id`, `query_month`, optional `open_map` | Read saved measurements for the ID and month from the ride list. Request a [map link](#open-one-ride) to replay its locally saved geometry. |
| `get_sync_health` | Vehicle | Distinct saved rides, verified/simplified details, plan progress and request pacing. |
| `search_help` | `query`, optional `language`, `include_procedures` | Public help for the installed version. Enter a topic’s English or Chinese title to open it directly. Request its checklist for steps such as comparing commutes or reopening a weekly ride. |

Statistics accept `today`, `yesterday`, `this_month`, `last_month`, `YYYY-MM-DD` or `YYYY-MM` from 2000 through the current business date. Dates use **Asia/Shanghai**. A question submitted through the Action before midnight keeps that business date for the entire turn. In Assist or MCP, reuse the first receipt’s explicit dates for further reads within the same question. Current-month totals run through today.

<a id="review-track-preservation"></a>

### Which of my tracks are reaching 180 days?

Choose a vehicle and ask, “Which rides reach 180 days in the next week, and which details are still missing?” The trip-records permission for that vehicle is sufficient. `get_recorded_trips` with `preservation_days: 7` resolves the window in Shanghai time and selects rides by end date. For another page, reuse its explicit dates, projection and sort with `next_cursor`. To look up a known interval, give `projection: track_availability` and both dates directly.

From 2.3.10, the first result includes a local period summary alongside the individual rides. Ask “How many are missing details across all pages?” A complete review gives the total. A partial review names the gap and reports only what was observed. Assistant reads never send reminders or download details.

The answer distinguishes a missing detail, a saved pair of samples, and a track explicitly simplified by the service. A saved longer route can coexist with a later simplified response. The report reads the local index without coordinates or cloud requests. A ride’s age helps plan a review. Its current availability on the server can be confirmed only by a separate cloud read. [Track preservation and coverage](history.md#saved-track-review)

<a id="statistics-check"></a>

## Read the evidence

**Example.** Two rides yesterday and zero rides on a complete, closed day are both valid observations. In 2.2.12, `explain_statistics` returns just the requested metric. Its `evidence.outcome` explains what the check did.

| Outcome | What was read | How to use it |
|---|---|---|
| `metric_verified` | One local statistical read. The period is closed, the value is available, it has an observation time, and the source confirms coverage. | Report the value and its date, unit, observation time and source. |
| `coverage_review` | The metric, applicable public guidance and sync health only if this vehicle permits it and the read budget allows it. | Cite the metric’s recorded reason. `data.steps` lists the calls that actually ran. A missing grant is reported as `sync_health_outside_grant`. |

A closed day uses its verified ride window. A closed month uses a server summary observed after the period ended. Today may have a useful value and still be open. `quality.partial` indicates incomplete diagnostic evidence. A null measurement stays unknown. When a source records a gap, the underlying cause may still be unresolved.

| Evidence | Interpretation |
|---|---|
| `query.as_of` and `received_at` | The first is the query time. The second is when the contributing measurement or archive receipt was observed. |
| `distance_basis` and business date | Daily distance can come from the server’s daily chart. Ride-based totals use the entire ride on its ending business date. A list page selects overlapping rides. |
| Page coverage | `quality.page_as_of` carries the selection cutoff through each cursor page. Month observations and `has_more` distinguish an empty page from a verified empty period. |
| `archive_counts` and `details` | Whole-vehicle archive counts include imports and summary-only rides. The synchronization plan has its own denominator. |
| Vehicle status | ACC reports accessory power. The seat latch reports its lock state. For a single reading, use the freshness and timestamp from its own source group. |
| Speed and energy | Trip maximum and distance divided by total duration describe different metrics. Point-sample units remain unverified. The battery health score is a reported score. |

The map reads precise geometry through the separate authorized dashboard path. Use the card to replay a saved route or compare whole rides. [Ride archive and map](history.md)

<a id="data-diagnosis"></a>

### Why did my data stop yesterday?

Select a vehicle and identify the reading, trip metric or sync state. Each has its own clock. A November 5 observation at 23:50 cannot confirm the ride count for November 6, even if the battery level just updated.

| Ask | What Assistant checks | How to read the result |
|---|---|---|
| Why is the battery level from yesterday? | `get_vehicle_status` shows the last successful update for vehicle status, battery and profile separately. Main battery level comes from vehicle status. | A stale value describes an earlier reading. A later attempt may have left that reading unchanged. |
| Why is today's ride count unknown? | `explain_statistics` checks the local observation for the requested date and metric. | Today's daily statistics need an observation today within the last 30 minutes. A finished day needs an observation after it ended. |
| Why is there mileage but no energy for yesterday? | The daily chart can supply distance independently. Count, duration and energy depend on rides ending that day and their respective fields. | Incomplete lists or missing fields can leave energy unknown. The first day of a month also uses the previous month's records. |
| Were there really zero rides yesterday? | Check that the local ride window covers the closed period. | Complete coverage can confirm zero. A zero so far today can change. Average energy per kilometre is undefined at zero distance. |
| Why is history waiting for budget? | `get_sync_health` reads the vehicle's sync state and account schedule. | `waiting_budget` means local pacing. At 60 requests per hour, month and detail requests share a minimum interval of 60 seconds. `waiting_retry` indicates a retry delay. |

`next_request_at` is the earliest time a request could run. Check progress again after that time. A queue can delay work. This timestamp cannot establish a balance, cloud permissions or the cause of a missing day.

A statistics grant is enough to check a metric. Without sync access, Assistant reports that it skipped the sync check. A `not_authorized` error stops the read. Confirm the selected vehicle and current grants. These checks leave cloud polling, sync jobs and retry schedules unchanged.

From 2.3.12, a single-metric check reports `evidence.diagnosis` with `observation`, `coverage`, `value_state` and `sync_check`. For example, `verified_zero` confirms a closed-period zero and `observed_zero` describes a running value. See `quality.metric.reason` for the recorded reason.

## Versioned help

**Try asking “Where can I check the last automatic renewal?”** Assistant uses the [renewal guide](guide.md#session-renewal) for the installed version. Check the actual timestamps in account options or in the downloaded diagnostics. Automatic and manual attempts have separate records. Keep your account, credentials and diagnostics file out of the conversation.

Ask “How do I open exported rides offline on my iPhone?” for the Files and Safari instructions. Ask “How do I compare ride energy and plug electricity on my dashboard?” for the two blueprints, the card and the meaning of a missing meter day. Once Ninebot is enabled for your conversation agent, these questions read only the bundled guides. [Offline rides](history.md#portable-rides) · [Home charging dashboard](guide.md#home-charging-comparison)

Public instructions, field meanings and support cases are bundled with the integration. The search checks applicability to the installed release and returns up to three matches in 4 KiB. Each result carries the knowledge version, language, permanently pinned source and a ready-to-display `citation`. General questions such as “How does the map compare two rides?” need no private measurements. You can also ask “How do I add my rides to my phone calendar?” or “How do I find last month’s home charging cost?” The calendar guide covers exporting saved rides. The charging guide explains the dedicated plug meter, recorded credits and fixed-price alternative. Ask “How can I check which rides are approaching 180 days?” for the local review steps. The receipt distinguishes routes with only two saved samples from routes explicitly marked as simplified. A question about a particular vehicle needs a corresponding data receipt.

## Task checklists

Set `include_procedures: true` when you want a guided task. A matching checklist gives the required inputs, permitted reads, maximum number of calls, stop conditions and the evidence to inspect. For example, **SK05** starts with the selected period and metric. Follow-up reads use the same vehicle and its own permissions. The default search returns topics and citations only.

<a id="reviewable-history-tasks-development"></a>

## Reviewable history tasks (Beta)

1. For the selected vehicle choose **Preview only** or **Allow requests**. The default is **Off**. Preview up to 31 business days. The response identifies missing local details and the maximum number of attempts.
2. The host can submit a local application only with **Allow requests**. Submission returns `task_recorded: true` and a task ID. If a reply was interrupted, check the original user’s task list.
3. Sign in as the same HA administrator, open **Ninebot Assistant** in the sidebar, review the vehicle, dates and attempt limit, then choose **Approve and synchronize**. The normal history scheduler performs the work.
4. Check saved results or select **Cancel task** to stop its remaining work. The panel shows actual attempts, retries, expiry and durable progress. A native notification can link to the request.

| Task tools | Vehicle permission |
|---|---|
| `task_vehicles`, `preview_detail_sync`, `get_tasks`, `get_task` | Preview or request access. Saved tasks belong to the requester. |
| `request_detail_sync_approval` | Request access, review service ready and write tools permitted by the host. |

Each plan freezes up to 20 missing details. The shared attempt allowance is twice the selected count, capped at 20, including retries. `requests.maximum_detail_attempts` and its older alias `maximum_after_approval` describe this allowance. Human approval is valid for ten minutes. Approved work expires after 24 hours; restoring an official HA backup requires fresh approval.

## Privacy and limits

Vehicle labels, dates, scalar readings and ride references may reach the chosen model host. Precise positions, complete routes, credentials, raw responses and logs are excluded from Assistant results. Its tools have no vehicle-control or database-import operations. A generic Home Assistant tool collection has its own permissions.

Local query limits are 20 admissions per user per rolling minute, two concurrent reads across the API, ten seconds per tool result and 16 KiB per result. A listed ride is limited to 2 KiB. The diagnostic workflow uses one admission for setup plus one for each read actually taken. Idempotent local Actions can retry a confirmed busy response once; `query.local_action_attempts` records those attempts. A cursor or a denied read is never replayed automatically.

## Upgrade to the single Ninebot API

Since the 2.2.9 preview the dedicated URL is `/api/mcp/ninebot`. Hosts with an explicit API selection should remove **Ninebot tasks**, select **Ninebot**, save and open a new session. The retired `/api/mcp/ninebot_tasks` URL returns 404. If you used earlier task grants, open **Review existing task access**, choose each vehicle’s task level and apply. Existing requests retain their original review rules. [Version changes and rollback](migration.md#move-between-22-releases)

## Troubleshooting

| Symptom | First check |
|---|---|
| The tool collection is missing | Confirm Core supports native tools, an account has Assistant enabled and the host selected **Ninebot**. |
| `not_authorized` or a choice is requested | Check the authenticated administrator, selected HA device and that vehicle’s read grants. A denial establishes no fact about a trip. |
| A query disappears during a conversation | Refresh the MCP tool list. If statistics access was withdrawn, other permitted readings, such as battery charge, remain available. Choose a current query to continue. |
| A total is unknown | Request the exact metric and business date. Inspect its observation time, per-metric quality and coverage. |
| Only the endpoints appear | Check the saved detail’s geometry in the map. An endpoint pair does not contain an intermediate path. |
| The sync tool is absent or waiting | Check the vehicle’s task level, host read-only setting, review service and any `retry_after_seconds`. |
| A failure needs investigation | Capture one attempt with HA’s debug logging, then download the redacted diagnostic. [User guide](guide.md#troubleshooting) |

[Developer reference](development.md) · [Synthetic evaluation cases](../tests/fixtures/assistant/evaluation-tasks.json)

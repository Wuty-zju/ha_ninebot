# Changelog

Choose a version to see what shipped. The [user guides](docs/README.md) cover setup and current behavior. For the original account, entity and archive redesign, read the [2.0 development history](docs/releases/2.0.md). The stable [2.2.0 release](#220) includes the optional Assistant.

## 2.6 previews

[Changes by version / 逐版变化](docs/roadmap.md#preview-26)

## 2.6.0

[Upgrade from 2.4](docs/migration.md#upgrade-from-24-to-26) · [简体中文](docs/roadmap.md#stable-26) · [2.5 preview history](docs/roadmap.md#preview-25)

- Build a [departure check](docs/history.md#map-departure) from saved rides. Add legs, double a one-way ride or use one ride as a reference. A missing Wh value no longer hides known distance.
- Compare the reported range and charge on the same vehicle. Check up to five vehicles before a [calendar event](docs/guide.md#calendar-departure), review [charging progress](docs/guide.md#charge-progress) or trigger a [ready notification](docs/guide.md#charge-ready).
- Ask the [Assistant](docs/assistant.md#ride-departure) to change the reserve or battery threshold. Each check reads local data and verifies access again.
- Read each account’s selected rides in one archive transaction. Clear expired map decisions and invalidate old ride references when access changes.

## 2.5.9

- [Check a departure from the map](docs/history.md#map-departure). Add the selected legs, double a single ride for a round trip or use one ride to compare vehicles. The check uses saved distances and current local readings.
- [Change the reserve or minimum charge](docs/assistant.md#ride-departure) without re-entering the route and vehicle order. The Assistant checks access and reads the data again on each turn.

## 2.5.8

- Bring distance and ride-time overlap questions to the first `ninebot.ask` tool call. Keep the vehicle fixed when the caller chose a device. Assist and MCP use the same reading options.
- Ask “What is the total distance without the second ride?” to recalculate once from the current list. The answer numbers the remaining rides and links to the map when replay is authorized.

## 2.5.7

- Show total distance and energy coverage separately on the history map and in Assistant answers. Ask “How far did we ride in total?” or drop a ride to recalculate from the local archive.
- Return an unknown total when a ride lacks distance. Keep rides with a recorded zero in the distance count and exclude zero distances from Wh/km.

## 2.5.6

- Select one vehicle in the departure blueprint or compare up to five. The blueprint selects the appropriate local action and exposes the IDs of qualifying vehicles and vehicles with missing readings separately.
- Apply native automation conditions before checking a trip. Queue simultaneous triggers and follow the calendar example to check ahead of a commute. Re-import the [blueprint](blueprints/automation/ninebot/trip_range.yaml) to use these changes.

## 2.5.5

- Add `ninebot.charge_ready` to the automation editor. While a vehicle charges, trigger once when a fresh status update first meets the battery and range targets together.
- Share the vehicle’s status updates with the existing departure check. Ignore repeated reports, gaps and restarts above the thresholds.

## 2.5.4

- Ask the [Assistant or an MCP client](docs/assistant.md#departure-plan) to check the full route, reserve and minimum battery together. A vehicle can qualify only on its own readings.
- See the shortfall for each selected vehicle and distinguish an unknown result from a confirmed mismatch. The tools recheck both sensor permissions before returning the comparison.
- Respect a restricted main battery sensor in the status overview, individual battery queries and charging reports.

## 2.5.3

- Set a minimum main battery level in the [departure checks](docs/guide.md#departure-plan) and the optional automation blueprint. Each vehicle must satisfy both the range and charge thresholds on one status update.
- Identify a confirmed shortfall even if the other reading is missing. Leave the new input blank in actions to keep the range-only response.

## 2.5.2

- Check [charging progress](docs/guide.md#charge-progress) in Home Assistant or ask the Assistant how long this charge has been observed and how much the main battery level changed.
- After a gap in observations, a new battery reading can still be shown even when the start time is unknown. Completed receipts and dedicated meter reports keep their existing behavior.

## 2.5.1

- Ask the [Assistant](docs/assistant.md#compare-trip-range) which selected vehicles have enough reported range for the same trip. The answer keeps your selection order and shows the margin and observation time for each vehicle.
- Compare only vehicles with current status and precise-range access. If permission changes before delivery, the comparison returns no private readings.

## 2.5.0

- [Compare reported range](docs/guide.md#compare-trip-range) for two to five vehicles with one local Home Assistant action. Check the margin against a full trip and your chosen reserve, with the receipt time for each vehicle.
- Use the optional [departure blueprint](blueprints/automation/ninebot/trip_range.yaml) to handle a confirmed match, a shortfall on every vehicle or insufficient readings separately.
- Keep public help and task checklists available in the 2.5 series. The integration now declares cloud connectivity for Marketplace filters.

## 2.4.0

Changes since [v2.3.0](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.0) include the [2.3.1–2.3.16 previews](docs/roadmap.md) and the following release fixes.

- **Account continuity.** Share renewal across vehicles, choose the renewal window and compare automatic and manual results in [account options](docs/guide.md#session-renewal). Changing profiles preserves an early refusal delay for the same session. Retained archives preserve ride calendar event IDs.
- **History.** Route supported motorcycle detail queries using the vehicle’s business line ([#413](https://github.com/Wuty-zju/ha_ninebot/pull/413)). Reuse verified pages and eligible empty months, resume interrupted detail work and protect better geometry. Delayed updates no longer repeat recent event notifications.
- **Maps and exports.** Open the archive sidebar directly, check [tracks approaching 180 days](docs/history.md#saved-track-review) across local pages and take up to five rides [offline](docs/history.md#portable-rides). A changing archive drops invalid continuations. Each export asks separately for precise coordinates.
- **Energy.** See distance, Wh and weighted Wh/km for a [closed household month](docs/guide.md#household-calendar-month). Compare [one charge](docs/guide.md#charge-session) or an entire month with meter readings. Ride energy and wall electricity stay separate.
- **Assistant.** [Diagnose stale readings](docs/assistant.md#data-diagnosis), coverage gaps and verified zeroes using the vehicle’s current permissions. Bilingual help covers renewal records and checks topic availability against the packaged version.

[Upgrade from 2.3](docs/migration.md#upgrade-from-23-to-24) · [中文升级指南](docs/migration_zh.md#upgrade-from-23-to-24)

## 2.3.16

- Check the current expiry and the next [renewal window](docs/guide.md#session-renewal) in account settings. Automatic renewals and manual refreshes each show their latest time and result.
- Compare expiry before and after each attempt in Home Assistant diagnostics. The account keeps the two records across restarts. Viewing them makes no cloud requests.

## 2.3.15

- See how early each [session renewal](docs/guide.md#session-renewal) option takes effect and the approximate interval for a 30-day session.
- Find the one-time renewal checkbox just above diagnostics. Its help text explains when it runs, which vehicles it covers and where to find the result.

## 2.3.14

- Choose [how early to renew](docs/guide.md#session-renewal) for each account. The default starts eight days before expiry and leaves vehicle polling unchanged.
- Request one renewal when saving account settings. Home Assistant reports the result and clears the checkbox for the next visit.
- Keep eligible reads working after a temporary early renewal failure. All vehicles share retry delays and respect rate limits.

## 2.3.13

- Renew the account session before the client's automatic refresh can interrupt vehicle updates. Concurrent vehicle and trip requests share one renewal.
- Back off together during temporary failures. If the session needs a new login, use [Reauthenticate](docs/guide.md#session-renewal) on the existing account.
- Keep [ride calendar event IDs](docs/history.md#retained-calendar) when you retain the local archive and add the same account again.

## 2.3.12

- Ask the [Assistant](docs/assistant.md#data-diagnosis) when vehicle status, battery data and the profile last updated. A later unsuccessful attempt leaves the last successful observation intact.
- Check a statistic for a specific day or month. Answers distinguish a confirmed zero from a running total, stale data and gaps in the ride list.
- With sync access, see the account's request interval and earliest eligible time. The Assistant keeps retry delays and permission limits separate from data coverage.

## 2.3.11

- Run [Get charging session report](docs/guide.md#charge-session) to see the last observed charging duration and change in battery level alongside the electricity measured at a dedicated plug.
- Add the optional [Home Assistant template](blueprints/template/ninebot/charge_session.yaml) and [dashboard card](examples/home-charging/session.yaml). The card shows how closely the meter readings cover the charge. Shared loads, resets and gaps leave the energy value empty.
- Existing charging receipts and automations keep their fields. This report reads local Recorder history on demand and adds no vehicle polling.

## 2.3.10

- Check rides reaching 180 days with the updated [archive review script](docs/history.md#saved-track-review). It counts missing details across local pages and lists up to three rides to check first.
- Opt into a single Home Assistant reminder when a vehicle has new missing details. Complete checks retire filled gaps and remember prior alerts across restarts.
- Ask [Ninebot Assistant](docs/assistant.md#review-track-preservation) about the full date range. An incomplete review shows what was checked and what is still unknown.

## 2.3.9

- Ignore delayed vehicle and ride reports that arrive after a newer observation. A historical backfill can no longer evict a ride still in the current report and repeat its notification. Genuine changes to the ride still produce an update.
- Ask [Assistant](docs/assistant.md) how to read exported rides offline or compare ride energy with a charging plug. Both topics link to the English and Chinese guides.
- Find the first release with each feature in the [2.3 release table](docs/roadmap.md). The setup instructions now show the order of the two history switches.

## 2.3.8

- Read every exported ride’s measurements in a static preview, navigate by ride heading and find the original map selection. [Offline rides on iPhone](docs/history.md#portable-rides)
- In the standalone map, choose between overlapping routes by vehicle and ride number. Ride details name the selection and return focus to the same control when closed. An already-open map can load another saved ride file after the local server disconnects.

## 2.3.7

- Export up to five rides from the map and open the HTML file offline. The file keeps the map’s ride numbers and current selection, together with distance, duration and energy. Choose **Include precise tracks** to take saved geometry along. [Offline rides](docs/history.md#portable-rides)
- Open the same file in the standalone replay page to compare routes. Missing energy stays unrecorded, gaps split the route, and an endpoint-only ride shows two separate markers.

## 2.3.6

- Compare last month’s ride energy for up to five vehicles with one plug’s metered electricity on a native Home Assistant dashboard. Both sources use the same Shanghai month and refresh from local records. [Dashboard setup](docs/guide.md#home-charging-comparison)
- The card shows which vehicles and days are covered, labels shared plugs, and distinguishes an observed meter reading drop from a break in Recorder’s cumulative sum.

## 2.3.5

- Ask Assist or run **Household ride totals** for a closed Shanghai calendar month. Compare total distance, energy and weighted Wh/km across selected vehicles from their local archives. The report shows the contributing vehicles, missing measurements and differences between monthly totals and rides grouped by end date. [Household calendar months](docs/guide.md#household-calendar-month)

## 2.3.4

- Reuse a verified empty previous month after the late-arrival window so regular polling can focus on the current month.
- Let failed background detail requests retry through the history scheduler. Commit newly validated detail bodies without decoding them again.

## 2.3.3

- Reuse verified month pages for the same day's automatic reconciliation without spending a history request.
- Save fetched trip details and their synchronization checkpoints together. Interrupted runs resume with the remaining details and keep the best saved geometry.

## 2.3.2

- Load the Home Assistant basemap when the Ninebot Ride Archive is the first panel opened. The sidebar uses the host map loader and keeps the route-only view available when the system map is unavailable.

## 2.3.1

- Fetch ride details for supported electric motorcycles in both manual lookups and background history sync. The request follows the vehicle's history route within its account. A saved detailed track remains available when the cloud returns a simplified one. [#413](https://github.com/Wuty-zju/ha_ninebot/pull/413)

## 2.3.0

Changes since [v2.2.0](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.2.0) bring the 2.2.x preview series together.

- **Ride history.** Motorcycles and e-bikes follow their respective travel data paths. The local archive resumes interrupted scans, reuses verified pages and keeps the best saved track when an older ride comes back with only its endpoints. Review coverage per vehicle. [Ride history](docs/history.md)
- **Maps.** Compare up to five saved rides, including overlapping routes. Scrub across actual Home Assistant tracker observations for multiple vehicles. Recorded positions carry their observation times. The standalone example can overlay a GPX file in the browser. [Map and replay](docs/history.md#add-the-history-map)
- **Assistant.** Assist and MCP share the Ninebot tool catalog and per-vehicle grants. Follow-up questions can keep the selected date, vehicle and metric. Household day and week totals identify which vehicles contributed data. Cloud tasks require review. [Assistant guide](docs/assistant.md)
- **Home automations.** Use native actions and blueprints for a ride yearbook, Activity receipts and charging reports. The local archive supplies the ride figures and coverage. [Home automation guide](docs/guide.md)
- **Recorder continuity.** Removing and re-adding the same account keeps new ride statistics together. Existing 2.2.x series with a verified local owner retain their chart IDs. If two histories already exist, the import receipt identifies both and updates one. [Native trend charts](docs/history.md#native-charts)

中文说明见[使用指南](docs/guide_zh.md)、[行程档案和原生趋势图](docs/history_zh.md#原生趋势图)及[车辆助手](docs/assistant_zh.md)。

## 2.2.85

- Add ride and charging receipts to **Home Assistant Activity** with an optional automation blueprint. Select a vehicle and a message language. Completed rides show their reported duration, distance and energy. Observed charging sessions show the start and end percentages when present.
- Compare a phone or bike computer GPX in the standalone replay example. Its dashed route now shows the distance between recorded points within each segment. File timestamps give segment duration when coverage is complete. The file stays in the browser and keeps its own measurements.

## 2.2.84

- In **Recorded time**, choose **Next time with all positions** to jump across gaps and find the next part of the timeline with a usable reading for every selected vehicle. Each marker keeps its own observation time. The dashboard and sidebar reuse the loaded history.
- Open a Ninebot help topic by its English or Chinese title. The external MCP example reader now displays the commute comparison and weekly ride replay checklists with their sources.
- Ask which older trips still have detailed tracks or how to read a plug’s recorded charging credits. Answers link to the guide for the installed version.

## 2.2.83

- Generate a **ride yearbook** with a native Home Assistant script. Select a vehicle and choose last year or the completed months of this Shanghai calendar year. The report includes distance, riding time, energy and trip count.
- Each metric shows how many months support it. Months with missing readings stay out of its subtotal. When all twelve months have mileage, the report lists every month tied for the highest positive distance. Use the structured response in an automation or send the short report to your phone.

## 2.2.82

- On the shared map’s **Recorded time** slider, see whether each vehicle was observed at the cursor, was reported at the same position before and after it, or was last seen a few seconds earlier. An unavailable tracker or expired observation removes its marker.
- The slider announces each vehicle’s number, name and observation status, including when two vehicles share a name. Dragging continues to use the loaded Recorder window.

## 2.2.81

- When repeated connection failures affect one vehicle and the cause is uncertain, another vehicle may make one due status request. A successful reply restores that vehicle’s normal status updates during the cooldown.
- Explicit rate limits and local service failures still apply to the whole account. Active history requests finish in their existing slot and vehicle commands retain their original admission rules.

## 2.2.80

- A monthly home-charging receipt can now use the cumulative cost sensor of the charger’s dedicated plug, including time-of-use prices and credits. The fixed-price estimate remains available for homes using a single tariff.
- Energy and cost are checked separately against local Recorder history. A missing cost leaves the measured kWh visible, and a recorded zero stays zero.

## 2.2.79

- Review saved track quality by ride and date with `ninebot.get_recorded_trips`. The local result separates a missing detail, an explicitly simplified response, two unlabelled samples, and a longer track already preserved. Other vehicles can keep syncing while you page through this vehicle’s saved tracks.
- Import the 180-day review script to see which rides reach that age this week. Choose a vehicle and a date window, then use the result in an automation or notification. It reads indexed metadata and returns no coordinates.
- Ask Assist which rides reach 180 days this week. The existing local trip tool uses the selected vehicle’s trip-records permission, keeps the dates fixed when paging, and rechecks access before returning the result.

## 2.2.78

- In Assist or MCP, choose two to five vehicles and ask how much energy they used together yesterday or last week. The local receipt separates the daily mileage chart from the rides used for weighted Wh/km and includes coverage and the observation time for each vehicle.
- The tool appears when two different vehicles grant statistics access. It checks every selected vehicle again before returning the local result. Public help now explains weighted household energy and shared sampled map areas with release-specific sources.

## 2.2.77

- Save identical monthly business responses once per account. Each receipt keeps its own observation time, vehicle, source month and page. Vehicle exports include only the originals their records use.
- An archive at its configured limit can finish the format upgrade and remain readable when disk space permits. The original format-8 recovery copy stays available. Subsequent startups recognize an unchanged copy without rereading the file.

## 2.2.76

- Monthly totals and distance goals can read a saved month without decoding each individual ride. The answer keeps the original coverage, observation time and reported zero values.
- For a selected calendar window that includes midnight at the beginning of the report, the action separately reports a ride already under way when there is local evidence. Its distance, time and energy still count once, on the departure date.

## 2.2.75

- Add up distance, time, rides and energy for up to five selected vehicles in a single local Home Assistant action. Each metric reports how many vehicles have full coverage. Average energy consumption uses the distance and energy of the same rides.
- Set your own monthly distance goal with an optional script blueprint. It returns the recorded kilometres, observation time and kilometres remaining, and works with a dashboard gauge, an automation or an iOS shortcut.

## 2.2.74

- Select two or more saved routes on the same Home Assistant map to see where their recorded positions fall in the same area. Open a highlighted area to choose a trip, even when routes overlap.
- The overlay uses the samples already on screen. Endpoint-only trips stay available for comparison, and the native location-history timeline remains available alongside the routes.

## 2.2.73

- Ask how much reported range would remain after a known route and reserve. The answer includes the vehicle’s precise range and its observation time. A missing or stale reading leaves the margin unknown.
- Departure-hour answers now give the total number of saved rides and the count in each busiest hour separately. Tied hours appear together with the original dates.
- The status tool respects access to the precise-range sensor in individual readings, overviews and final answers.

## 2.2.72

- Ask how to export saved rides to a personal calendar or calculate home charging costs from a dedicated plug. Ninebot returns a guide link for the installed version in English or Chinese.
- Repeated help requests reuse an index of the bundled public guides. Each reply receives its own copy of the citations.

## 2.2.71

- Use **Check trip range** in an automation to compare a planned distance and reserve with the vehicle’s latest precise range. The response includes the margin in kilometres, the source field and when Home Assistant received the status.
- A stale or missing reading leaves the margin empty. Each vehicle keeps its own sensor permission and cached status.
- Select a vehicle and a Home Assistant calendar to summarize rides inside the calendar’s timed events. The report covers the last completed Shanghai week by default, with ride count, distance, duration, energy and weighted Wh/km.
- Overlapping events count a ride once. The receipt identifies partial overlaps, missing archive coverage and unmeasured values. Event titles, locations and notes stay out of the report.

## 2.2.70

- Keep comparing saved routes when one vehicle has no active location tracker. The map marks that vehicle’s missing Recorder observations and follows the others along the shared timeline.
- Route and relative-speed overlays identify the ride’s departure time when individual samples have no timestamp. Recorder paths display their actual observation times.
- Download a selected ride’s archived track samples from **Details** as a local CSV. It preserves source order, gaps and simplified endpoints. Each download checks location access.

## 2.2.69

- Ask when a vehicle usually sets off. Ninebot can summarize the preceding 28 completed Shanghai dates or a chosen range and show each busiest hour, the ride count and archive coverage.
- Asking about another vehicle retains the dates on the preceding receipt, including across midnight. Each answer checks the selected vehicle’s current statistics permission.

## 2.2.68

- Get a complete local departure-hours report in one Home Assistant action. Choose a vehicle and 1–31 completed Shanghai dates to see all 24 hourly counts and every hour tied for the most departures.
- The departures blueprint uses the same action. Its receipt distinguishes a covered zero, partial dates, missing evidence, and more than 500 matching rides.

## 2.2.67

- Maps, calendars and daily totals remember when a complete month or a verified page sequence withdraws a ride. A later partial page keeps the gap visible. The original ride and its saved track remain in the account archive.
- Account archives now carry the exact list and its source across upgrades, selected-vehicle exports and merges. A later listing can restore a ride. Dates and IDs from older backups are used only where the saved source supports them.

## 2.2.66

- Estimate last month’s home charging cost from the charger’s dedicated energy meter, a fixed price per kWh and a currency of your choice. The optional script blueprint returns the result locally and can pass it to a Home Assistant action such as a phone notification.
- The report follows the Home Assistant calendar month. Missing hourly readings, an unavailable opening measurement or a calendar boundary between hourly samples leave the cost unreported. A measured zero is preserved.

## 2.2.65

- Download a personal calendar for one vehicle and up to 31 dates from the dashboard ride card. Events include saved times, distance, duration and energy in the selected language. The date export works with ride-history permission alone.
- Date exports keep the same event ID when an account is re-added, its archive moves to another Home Assistant installation, or a ride time is corrected. The download checks the current permission and archive revision, and reports incomplete local coverage.

## 2.2.64

- Ask how to move the recorded-time clock on a multi-vehicle map, export rides to Numbers or Excel, set a departure battery reminder, or use the weekly and hourly ride reports. Guide answers cite the instructions for the installed release in English and Chinese.
- Map comparison help distinguishes whole-ride totals from the location marker at a chosen time. Earlier previews keep their original replay instructions.
- The map card and its editor choose the same language for regional settings. Traditional Chinese in Taiwan and Hong Kong, German in Austria and Brazilian Portuguese now resolve to the matching existing translations.
- The dashboard shares English fallback strings across its 21 languages. The label module is about 39 kB smaller before compression.
- Battery and charging changes now run their affected integration checks without selecting the entire runtime suite. Public metadata still passes HACS and Hassfest.
- Compare a charging session with a dedicated household meter in native Home Assistant History. The guide shows how to read the energy used across one session.
- An Assistant request for the earliest departure now flags saved rides with missing times. If a page omits a ride with conflicting clocks, the receipt includes that count.
- Run a chosen Home Assistant action after a vehicle enters a zone and stays there. The optional arrival blueprint defaults to 30 seconds and cancels when the vehicle leaves or loses location.
- The departure battery check also accepts native Home Assistant triggers. Scan a tag by the door on a selected weekday to check the vehicle’s latest main battery reading.

## 2.2.63

- Import the Monday ride summary to send last week’s ride count, distance, energy and weighted Wh/km to a phone or speaker. Partial weeks show the number of known days.
- Find when you usually set off. A native script groups one vehicle’s archived departures by hour for 1–31 completed Shanghai dates. It returns all 24 counts and any tied peaks. You can enable an English or Chinese shared notification.
- The hourly report distinguishes confirmed idle periods from gaps. If more than 500 rides match, it asks for a shorter range. Conflicting ride times are counted once across successive archive pages.

## 2.2.62

- The history map now binds a Recorder window to the registered Ninebot tracker for each vehicle. Replacing or renaming a tracker retires loaded positions and pending reads in the dashboard and sidebar. The time slider includes actual observations since each current tracker’s last registry update.
- Monthly distance and duration records use measurements received by the time of the query. A known ride can have a confirmed place in the month before its measurements arrive.
- A later detail correction carries its own observation time in the Action and the optional Assistant's answer. The Action also returns the original month receipt time.

## 2.2.61

- Ask Assist or MCP whether selected rides overlapped in time. Each pair reports its shared interval on the Shanghai clock, including across midnight. Rides that just touch have zero overlap, and incomplete timestamps stay unknown. The comparison uses the existing local archive and each vehicle’s current permission.

## 2.2.60

- Find a vehicle’s first saved departure date across the local ride archive. The native action returns a Shanghai date and the number of years on its calendar anniversary. It performs one scoped archive query without coordinates or cloud requests.
- Restored earlier rides and corrected month lists are reflected on the next read. Cross-midnight rides use their departure date and leap-day anniversaries fall on February 29.
- A ride anniversary automation can send a phone notification or announcement. A per-vehicle Home Assistant Text helper remembers the year after the chosen action completes.

## 2.2.59

- Ask how many days you rode this month and which dates form your longest streak. Assist and MCP use the same local statistics as a Home Assistant action. A confirmed ride counts even when another page is missing.
- A closed day with a verified zero breaks the streak. Mileage-only days, unresolved dates and an open date without a ride stay visible, with an upper bound when the archive could support a longer run.

## 2.2.58

- Restore a detailed route with stationary observations when a vehicle first saved a simplified version with only endpoints. Backup import order no longer changes which of those two routes appears.
- Reimporting the original detailed backup can recover an affected earlier import. The latest detail receipt stays independent of the saved route, and repeated imports use the same completed receipt.
- Import local ride statistics to Recorder with one shared metadata read and one shared history read across active series. The importer checks control permission again immediately before writing, and includes the first local month for archives starting in January 2000.

## 2.2.57

- Download one vehicle’s saved ride summaries as a CSV spreadsheet from the dashboard date filters. Choose up to 31 days. Overnight rides belong to their Shanghai end date.
- The ledger distinguishes missing energy, measured zero, reported duration and elapsed time. It reads local summaries with current access on every page and includes no coordinates, account or vehicle identifiers.
- Personal calendar exports also show reported riding duration and elapsed clock time separately when they differ.

## 2.2.56

- Check the main battery before departure with a native automation blueprint. Pick a vehicle, time, weekdays, percentage target and action to run when the battery is low.
- The response action `ninebot.check_charge_target` reports the latest permitted reading, time and gap in percentage points. Missing or stale readings have distinct outcomes.

## 2.2.55

- Scrub the actual Home Assistant Recorder clock on the dashboard or in the ride archive. Select several vehicles to see their last observed positions at the same instant. Gaps hide individual markers.
- Saved cloud routes open as static geometry with optional relative-speed colors. Switching views shares an in-flight local read while preserving each viewer's access checks.

## 2.2.54

- Ask for a month's longest ride distance and duration in Assist, or select ride records in the local statistics action. The two records are calculated independently and each reports ties and coverage. Older or incomplete lists show the greatest measured value among the saved rides.

## 2.2.53

- Dashboard maps now follow each selected vehicle's current location permission. Withdrawing one vehicle's permission removes its saved route while leaving the other routes and permitted trip totals visible. Returning from the background checks access again.

## 2.2.52

- The Home Assistant archive opens a ride or commute directly on the map. **Recorded time** follows observed positions across vehicles. The current time and readings stay in place when the same window is reopened, and a ride with no Recorder history keeps its saved route.

## 2.2.51

- A charging session that Home Assistant observes from start to finish can send a receipt with the elapsed time and the change in main battery percentage. The **Ninebot charging receipt** automation blueprint lets you choose a vehicle event and a notification action.

## 2.2.50

- Choose **Relative speed · slow → fast** on a detailed saved ride to see where its speed samples were relatively slower or faster. The map keeps route numbers and overlap selection when comparing vehicles. Endpoint-only rides retain their two recorded positions.

## 2.2.49

- Compare two completed weeks in Home Assistant, Assist or an MCP client. A single local query reports total energy, weighted Wh/km and the change in each. Where records are partial, the answer gives the measured days for each figure.

## 2.2.48

- The Home Assistant ride archive can replay one or more vehicles at the same observed time. Select a ride, choose **Recorded time**, and drag across its duration. Positions come from local Recorder history. Gaps remain visible, and scrubbing uses the observations already loaded.

## 2.2.47

- Day and week receipts report average energy use in Wh/km from the distance and energy of the same recorded rides. When a day lacks either measure, the receipt gives the covered days and their average separately. Home Assistant automations and phone shortcuts can read both from the compact response.

## 2.2.46

- The playback slider distinguishes the current ride's source point from each compared ride's point. In the Home Assistant archive and standalone viewer, the current ride description also includes its date and time.
- Tapping the close icon returns to the map even when mobile Safari delivers the touch without a click.

## 2.2.45

- In the Home Assistant ride archive, **Compare another ride** opens the date filters when the current list has no other ride to add. Search another day and select a commute without losing the first route or its playback position.

## 2.2.44

- In the dashboard or the Home Assistant ride archive, open the date above the map and choose **Yesterday** to see saved rides for the previous Shanghai calendar day.
- Each ride button includes its departure date in its accessible name. When routes overlap, the archive and standalone viewer focus the current ride in the chooser. Closing it returns focus to the ride selector above the map.

## 2.2.43

- The Home Assistant archive and standalone replay page now open on the same map layout as the dashboard. Use the date to choose or compare rides, open Collections to save rides and export them, and open details to inspect whole-ride statistics. The standalone example also supports a local GPX overlay.
- The interface returns keyboard focus to the ride picker after a route choice and uses the dashboard language for its main controls. Account changes and withdrawn access clear the previous map, readings and selection.

## 2.2.42

- The trip card opens on the current route with its distance, duration and energy. Select the date to browse rides by day or compare up to five on the same map. The details sheet holds whole-ride comparisons and questions about the selection. Existing card configurations continue to work.

## 2.2.41

- Use the existing Get period statistics action with `period: yesterday` or `last_week` to return a compact ride receipt. It gives distance, ride count, duration and energy, with measured days for each total. An iOS Companion shortcut can show the result directly. Ask Ninebot help for the setup steps in English or Chinese.
- Day and week questions in Assist now read only the requested dates from the local archive. An open week ends on the date resolved for the question, even if the action runs after midnight. Month reports and Recorder imports retain their existing inputs.
- If a query disappears during the conversation, the sample MCP client checks the current tool list and clears earlier ride data from its reply and trace.

## 2.2.40

- Download a printable ride journal or calendar in one step. Before handing a file to the browser, the Home Assistant panel checks that the current user can still read every selected vehicle. Saving a postcard from its preview uses the same check.
- An older favorite can carry conflicting clock readings. The Assistant keeps its measured duration, distance and energy available. Calendar export omits the disputed event, and an optional journal date is shown as unknown.

## 2.2.39

- The map, calendar, latest ride and Assistant keep previously saved trips visible when an older backup has a zero count but lacks an original month list. The local detail view can still open those rides.
- A matching empty response or verified page chain updates the list. Both paging orders start again when that evidence changes the selected rides. The archive keeps the original local records and saved details.

## 2.2.38

- The commute chart and Assistant compare Wh/km before display rounding. Equal rates share a marker at the same duration and keep every eligible ride in the minimum. Small measured differences retain their original order. A ride with conflicting times can still qualify for a measured energy comparison.
- The calendar guide describes which user, account and vehicle keep the same event identifier. The history guides link to the Action fields for both preview and stable installations.

## 2.2.37

- The recorded trips Action and Assistant can select rides by overlap, departure or end date. The end rule matches the weekly report, including exact midnight and overnight rides. Older departure-only calls still work.
- Ask to map one day’s rides. A single ride can open directly, two to five can share a map, and a larger selection prompts a choice. Each lookup uses the local archive and the caller’s current access.

## 2.2.36

- Daily statistics, weekly Assistant replies and monthly list coverage now distinguish a verified empty month from an older zero-count record that lost its ride list. A matching original or verified empty page can establish the zero. Reported daily mileage remains available independently.
- The weekly receipt explains missing counts. Local multi-day statistics group rides by their Shanghai end date once per ordinary month window. The first day still reconciles both months and handles corrections to the same ride.

## 2.2.35

- Choose Calendar in the ride collection to save an iCalendar file for the selected trips. Events carry recorded start and end times, distance, duration and energy, with an opaque identity per ride. They are marked private and free.
- The HA archive and standalone replay use the same local export. Each selected ride is checked for access first. The result reports how many records supplied a usable interval. The printable HTML journal remains the default format.

## 2.2.34

- The battery pack report in Assist and MCP now includes the main battery chemistry and reported Find My and cycle-count support. Per-pack readings remain in the vehicle’s reported order. Missing support flags stay unknown.
- Chinese replies for single vehicle readings and battery packs now include the local source and freshness in Chinese. The bundled, version-aware help covers both battery equipment and weekly ride activity.

## 2.2.33

- Ask which days you rode this week, last week or during the week of a particular date. Assist and MCP read the vehicle’s local statistics once and distinguish ended rides, verified zero counts, mileage-only reports and missing records. The current day stays open.
- On the first of the month, final daily ride counts also require a closing observation from the previous month. A sensor can display its provisional count while the archive waits for that observation.

## 2.2.32

- Ask how many percentage points remain to a charge target. Assist and MCP use a fresh main-battery observation. If it is stale, the last reported reading stays visible and the current gap stays unknown.
- Import the native charge-target automation blueprint from the guide. Choose the vehicle’s main battery and charging sensor, a target and a notification action. When charge crosses the target, the automation allows up to 30 seconds for the charging state to arrive and checks the level before sending one alert per observed charging session.

## 2.2.31

- Calendar, latest-ride and recorded-trip reads skip months whose prior membership cannot affect the selection. Existing archive indexes handle the lookup. This reduces repeated work on accounts with years of history.
- The archive continues to retain rides omitted from partial pages and to honor complete replacements and cross-month memberships. Existing databases can use the change immediately.

## 2.2.30

- Ask for the first locally saved ride that started in a chosen period. Assist and MCP can request the earliest or latest departure directly from the local archive. The response names the date rule, order and coverage.
- The Browse recorded trips action also offers a departure-only filter. The default view continues to include overnight rides that overlap the range. A continuation stays bound to its original dates, filter and order.

## 2.2.29

- Save selected rides from the history panel or standalone replay as a single HTML file. The rows retain selection order and show distance, duration and energy. Each total gives its coverage. Departure dates are optional.
- Every selected ride is checked again before download. The file opens offline and prints without map tiles, scripts, vehicle identifiers or precise locations.

## 2.2.28

- Ask about charging to see the main battery percentage, charging flag and power together. The read-only vehicle-status tool reports when the status and battery snapshots were received and marks stale readings. Measured zero stays zero.
- The time to full stays unknown when the sources omit it or return an unverified format. English and Simplified Chinese replies are available to Assist and MCP. The phone guide shows how to request the same report from Companion Shortcuts.

## 2.2.27

- Ask how to find a commute that is both quick and efficient. Public help returns a bilingual, versioned reference. Its optional checklist explains how to use the local comparison tool, preserve the original selection order, and report ties and the number of rides with both measurements.
- When the first checklist exceeds the help response limit, its cited explanation can still be returned. Vehicle access remains subject to the existing individual-trip grant.

## 2.2.26

- Select two to five rides in Ride collections to play a round using distance, duration and energy, or choose an unlabeled route sketch. The sketch uses one local sample chunk and draws in the browser. Rides with only endpoints use their recorded measurements.
- Reveal the archived ride and open its existing replay map. The panel checks access again at reveal and replay, and clears the round when access or account changes. The same experience works in the standalone sample.

## 2.2.25

- Ask for a pack’s voltage, temperature or cycle count using the existing Vehicle status permission. Assist and MCP return the selected pack’s last local observation and its freshness.
- Battery counts now distinguish an explicit empty pack list from a missing list. Pack numbers refer to the order in the current report. A supported zero cycle count remains zero.

## 2.2.24

- Ask to replay one saved ride in Assist or an MCP client. The answer can open that exact ride on the existing Home Assistant archive map, including a ride with only its endpoints.
- A single-ride link is created on request, belongs to the signed-in user and expires after ten minutes. The panel checks current location and vehicle access again before showing recorded points.

## 2.2.23

- Check daily mileage against saved motorcycle month pages, including existing archive originals. A local reference audit recognizes both supported vehicle routes.
- Daily coverage distinguishes an explicitly empty list from a response missing its list. On the first of the month, archived observations from both months must cover the end of that day.

## 2.2.22

- See which rides combine shorter travel time and lower Wh/km in [Commute routes](docs/history.md#commute-scatter). The list keeps ties and shows how many rides had comparable measurements.
- Ask the [Assistant](docs/assistant.md#compare-saved-rides) the same question for a map selection. Ride numbers follow the displayed order across vehicles.

## 2.2.21

- Ask [whether yesterday’s rides were recorded](docs/assistant.md#daily-coverage). The Assistant reconciles the local list with daily mileage and distinguishes a repeated page, missing pages and conflicting totals.
- Read ACC power and the seat latch through the Assistant using the same status fields as the vehicle integration.
- Both archive maps label the fourth track value **Auxiliary track sample** and retain its original numeric value.

## 2.2.20

- Compare the last four weeks of [saved commutes](docs/history.md#commute-scatter) by duration and Wh/km. Expand the shortest time or lowest consumption to see all matching rides. Rides with missing energy have their own list.
- Select a point to replay that ride on the same archive map. Overlapping points offer a numbered choice by vehicle and departure time. Endpoint-only rides keep their available measurements and two map markers.

## 2.2.19

- Select two to five archived rides on the dashboard map or in the sidebar archive and choose **Ask about these rides**. Drop one by its displayed number to compare the remaining rides. [Map questions](docs/assistant.md#ask-map-selection)
- Average energy uses recorded Wh divided by the corresponding distance. A partial answer identifies the contributing rides and their distance. Map questions and follow-ups recheck access to every vehicle in the original selection.

## 2.2.18

- Ask which ride used less energy overall or per kilometre and open the exact selection on one [Home Assistant replay map](docs/assistant.md#compare-saved-rides). Compare saved samples in order, including overlapping routes on different vehicles.
- Receive a [ride receipt](docs/history.md#ride-keepsakes) with a link back to the local archive. Select favourite rides for a monthly PNG postcard, with an optional route sketch. The standalone replay example can overlay a local GPX file.

## 2.2.17

- Reply “the second one” to a [numbered vehicle choice](docs/assistant.md#vehicle-choice-follow-up). The Assistant keeps the displayed order, original dates and energy metric. Current access to both vehicles determines whether it can return a reading.

## 2.2.16

- Choose the intended HA device when several vehicles share a name. The [statistics follow-up](docs/assistant.md#vehicle-choice-follow-up) keeps the original month and metric, then reads the selected archive under the current permissions.
- Browse large [local ride archives](docs/history.md#local-archive-replay) without reloading cached pages. Returning from the background rechecks access before restoring the selected route and sample.

## 2.2.15

- Ask how much energy another vehicle used last month in a single follow-up. Ninebot resolves the vehicle, Shanghai calendar month and metric before reading its local statistics. The answer includes the selected dates, source and coverage. [Assistant guide](docs/assistant.md#compound-statistics)
- Open **Ninebot Ride Archive** in the Home Assistant sidebar to replay saved local rides by account and date. Changing accounts, losing the connection or withdrawing access clears previous routes and totals. [Archive guide](docs/history.md#local-archive-replay)

## 2.2.14

- Follow a statistic to the previous month or change the measure to energy consumed in Wh. Each question reads the selected vehicle under the current permissions. Monthly receipts preserve the last included day, including when the next question arrives in another month. [Assistant guide](docs/assistant.md#statistics-follow-ups)
- Run the [standalone ride replay example](docs/history.md#standalone-replay) locally. Compare August and September rides on two vehicles with the same upstream ride ID. The example reuses the dashboard card’s route selection, point cursor and whole-ride statistics.

## 2.2.13

- Follow up on one daily statistic. “What about yesterday?” uses the new business date. “And the other vehicle?” keeps the previous date and checks the other vehicle’s current statistics grant. The Action returns a fresh, attributable reading or asks for a device when several are visible.
- Share route selection, replay position and whole-ride statistics between the history map and future frontends. Cross-vehicle and cross-month selections retain their identities. Browsing or scrubbing loaded routes uses the local cache.

## 2.2.12

- Compare the active ride with up to five saved rides on one map. Distance, duration, energy, average speed and energy per kilometre use whole-ride data. Each missing measure shows its own coverage.
- Keep just the current route without restarting playback. The selected points and statistics are already local.
- Explain one statistic with that vehicle’s statistics permission. A verified reading for a closed period uses one local read. For unresolved coverage the tool consults public help and reads sync health only with the same vehicle’s grant.
- Reorganize the English and Chinese manuals around installation, daily use, access, maintenance and recovery. The Assistant guide and diagrams trace each answer to its owner and evidence.

## 2.2.11

- Tap overlapping route markers to choose a ride by number, vehicle and start time. The active ride, its totals and the replay cursor change together on the same map.
- Dragging the slider pauses playback immediately. The slider’s accessible name identifies the ride. Its value includes the position among saved points and the original point number, including gaps in the archive. [Ride replay](docs/history.md#replay-saved-routes)

## 2.2.10

- When multiple vehicles are eligible, `ninebot.ask` returns a labelled device choice for each one. Two vehicles can share a name. Select the device before reading trip or status data. Discovery also reports the read permissions for each vehicle.
- The Action resolves relative periods in Asia/Shanghai at the start of the question. Queries completed after midnight retain that date. A month summary that has already expanded beyond the requested window returns a retry result.
- Request one statistic with the optional `metric` argument or omit it for the summary. The answer identifies the vehicle, observation time, source and coverage. Daily ride metrics include the rule for assigning an overnight ride to its ending date. [Assistant guide](docs/assistant.md#query-through-an-existing-ai-task)

## 2.2.9

- **Assistant upgrade:** `/api/mcp/ninebot` is the single dedicated endpoint. The old `ninebot_tasks` API and `/api/mcp/ninebot_tasks` URL are removed. Update clients using the old URL. In MCP Server or a conversation host with an explicit tool selection, deselect **Ninebot tasks** and keep **Ninebot** and your other selections. If the old collection was your only Ninebot selection, review permissions before opting into **Ninebot**. [Upgrade instructions](docs/assistant.md#upgrade-to-the-single-ninebot-api)
- Configure status, summary statistics, individual rides, sync health and task access per vehicle. With full query access, **Ninebot** offers eight query tools. When review is ready, preview access raises the total to twelve and request access to thirteen. `ninebot.ask` continues to use at most the eight query tools for the selected vehicle.
- Previously task-enabled accounts with selected vehicles confirm task access once. Existing pending or approved requests can continue under their original permissions while confirmation is pending. New requests require the vehicle's request permission and still need the original requester to approve them in Home Assistant.
- Update the English and Chinese guides, diagrams and cited Assistant help to match the single collection and vehicle task permissions.

## 2.2.8

- Select a compared ride from its numbered map marker or matching route chip. Switching a previously loaded route updates the playback and summary in place. The comparison shows distance, duration and energy totals independently, retaining unknowns when some rides lack a reading.
- Read a single cached vehicle metric through the native Ninebot tools. The AI Task Action can return that reading with its unit, observation group, time and freshness. An ambiguous multi-vehicle request can explicitly ask for a vehicle selection.
- Refresh the English and Chinese user guides and add an Assistant architecture diagram. Cited replay help explains the difference between the sample cursor and the latest device-tracker position.

## 2.2.7

- Compare rides from different date ranges on one map while the archive subscription is active. Revisit the last five list pages from memory. Playback controls sit over the map, with a scale ruler and optional camera follow at the current zoom.
- Bind an explicitly selected Assistant vehicle directly to the HA Action, including vehicles outside the first discovery page. Scoped discovery and public help validate only the required vehicles. Assist and MCP can look up the cited dashboard replay guide in English or Chinese.

## 2.2.6

- Rebuild the ride history card with a shared Home Assistant map, date and vehicle filters, a ride library and playback controls. Comparing rides keeps each route's color and the map view as focus changes. The layout adapts to dashboard width and theme.
- Discard pending history pages and routes when the archive session becomes unavailable. Read the active selection again after the local notification feed reconnects.
- Report whole-archive counts alongside the active synchronization plan in native Ninebot Assistant tools and rendered Action replies. Add cited English and Chinese help for saved trips, simplified tracks and coverage.

## 2.2.5

- Show the discovered vehicle type in device diagnostics. Electric bicycles and electric motorcycles have localized names and icons. Other reported types retain their scalar value.
- Show the total saved trip count and the number of trips with a confirmed simplified route for each vehicle. Both use the local archive across all months, including imported history.
- Integrate the original monthly coverage contribution from [#289](https://github.com/Wuty-zju/ha_ninebot/pull/289) into the mainline with the vehicle, month and receipt checks. Thanks to [@yang605256182](https://github.com/yang605256182).

## 2.2.4

- Show verified pagination or local reconciliation in the current-month list diagnostic when the archive supports the displayed observation. Keep the individual response's coverage visible. Thanks to [@yang605256182](https://github.com/yang605256182) for identifying the issue in [#289](https://github.com/Wuty-zju/ha_ninebot/pull/289).
- Distinguish a completed sync with limited tracks from unverified months. Show counts for simplified, single-point and unusable tracks in diagnostics.
- Preserve the accepted month totals and observation time when a later page stops a history run. Retain the page and its usable ride records for recovery.
- Show start and end markers for saved two-point tracks that the server marked as simplified. Retain the best available geometry and the trip summary as older cloud records provide fewer points.

## 2.2.3

- Rebuild the local ride card around one Home Assistant map. Overlay rides across vehicles and play, pause or scrub saved samples. Older frontends use the bundled route view.
- Display recorded trip pages and saved detail in `ninebot.ask`, including page bounds, archive observation times, reviewed units and explicit unknowns. The bundled help index also recognizes exact trip tool names.
- Document how to pair the replay card with native calendar and statistics cards. Cloud detail acquisition remains available through the existing Action and background sync.

## 2.2.2

- Use the confirmed motor route for trip pagination as well as the first monthly read. Saved page chains keep their original route when resumed. Daily statistics can reuse a recent verified first page.
- Keep the last observed month and its original timestamp when an empty reply conflicts with verified activity. Report an unknown trip count when a zero count conflicts with the reply's own totals or rides. See [#224](https://github.com/Wuty-zju/ha_ninebot/issues/224).

## 2.2.1

- Correct monthly trip and latest ride reads for vehicles discovered on the motor business line. Thanks to [@yang605256182](https://github.com/yang605256182) for the contribution in [#283](https://github.com/Wuty-zju/ha_ninebot/pull/283).
- Include the observed business line in vehicle diagnostics and aggregate counts for the account.

## 2.2.0

This maintenance release brings 33 releases since 2.0.0 into the stable line.

| Versions | Development milestones |
|---|---|
| 2.0.1–2.0.4 | Sign-in and discovery diagnostics, native dashboard sections, Marketplace packaging and download accounting. |
| 2.1.0–2.1.4 | Optional vehicle-scoped local Assistant tools, bilingual help, human-reviewed history tasks and more reliable session and archive cleanup. |
| 2.1.5–2.1.10 | Pinned help citations, optional task checklists, explicit business dates and observation times for saved pages. |
| 2.1.11–2.1.16 | Consistent task and budget contracts, native AI Task queries and permission checks across changing vehicle grants. |
| 2.1.17–2.1.22 | Local statistics explanations, partial results after provider interruptions, scoped vehicle selection and documented MCP access rules. |
| 2.1.23–2.1.28 | Per-vehicle support evidence, model-aware control routing, preserved confirmation observations, cross-month track protection and display-ready cited answers. |

**Maintenance in 2.2.0**

- Reuse a complete, verified local month page after a history request or retry becomes due. An exhausted cloud budget can still permit local progress.
- Import overlapping same-account archives in either order when verified month memberships agree. Preserve the newest measurements and the strongest saved track independently.
- Recheck the same task grant before returning progress or review data. Revoking and granting access again during a read requires a new request.
- Keep all 19 help topics and 10 checklists available at the installed stable version, with their original source links and applicability checks.
- Enforce the existing 91% coverage threshold from unrounded counts on both supported test environments. The release and full regression checks now use the same entry point.

[Installation](README.md) · [Upgrade](docs/migration.md) · [中文安装](README_zh.md) · [中文升级](docs/migration_zh.md)

## 2.1.28

- Keep a ride’s best saved track accessible when verified lists report the same ride in adjacent months. Archive reads, recovery and account transfers check each source against its recorded ride membership.
- Put the complete troubleshooting citation ahead of each help excerpt. Ninebot Assistant now guides compatible conversation hosts to answer from the returned evidence. The `ninebot.ask` action can return display-ready help and statistics directly from its verified tool results.

## 2.1.27

- Add versioned English and Chinese Assistant help for command errors, confirmation deadlines, backend codes and observed control routes.
- Validate the month reported by live trip queries and archived pages before assigning rides to the requested month.

## 2.1.26

- Route controls for vehicles explicitly identified as motor in the native cache through the managed native command path, correcting the pinned REST proxy's ebike-only control routing.
- Preserve bounded upstream result codes and recognized backend error categories in support diagnostics and logs.
- Report the observed control route without exposing vehicle identities; retain the existing telemetry service and command confirmation behavior.

## 2.1.25

- Preserve completed control-state reads when the local confirmation window expires, with an explicit deadline indicator in diagnostics and DEBUG logs.
- Keep proxy command errors separate from confirmation deadlines and clarify empty-history troubleshooting.

## 2.1.24

- Add versioned English and Chinese help for missing vehicle data, control outcomes and battery cycle support.
- Include reviewed local query failure context in authorized cached-status responses while filtering unknown fields and values.
- Clarify how the existing read-only tools and task checklists separate field meanings, current status, statistics and history gaps.

## 2.1.23

- Include bounded per-vehicle month counts, list field states and history progress denominators in downloaded diagnostics.
- Retain safe query failure context and add correlated control-result DEBUG logs, including local rejections and state confirmation.
- Keep empty scan denominators unknown and share the same progress calculation between entities and diagnostics.
- Explain empty-history progress, unsupported metrics and control receipts in the English and Chinese troubleshooting guides.

## 2.1.22

- Add cited bilingual help for native MCP API-selection settings and main versus individual URLs.
- Recognize exact configuration keys and retain version filtering, account consent and human-review requirements.

## 2.1.21

- Bind an existing vehicle selection to per-task Assistant tools, avoiding repeated model-supplied identifiers while preserving public MCP parameters and access checks.

## 2.1.20

- Clarify archive business dates, exact vehicle references and denied-access guidance for Assistant hosts.
- Direct task cancellation to the original requester's native review panel, distinguishing expiry and new applications from cancellation.

## 2.1.19

- Keep recorded Assistant evidence independent of provider-side tool-result formatting.

## 2.1.18

- Preserve verified Assistant tool results when the model provider fails later in the query, returning explicit partial status.
- Recheck permissions before returning retained evidence; discovery alone and failed reads remain failures.

## 2.1.17

- Add a bounded local statistics check combining actual metric quality, synchronization health and cited help.
- Accept explicit YYYY-MM periods using the existing monthly statistics contract.
- Recover once from verified temporary busy errors on idempotent local reads, preserving the original user and query deadline.

## 2.1.16

- Close a multi-vehicle consent race in native Assistant queries by rechecking every captured scope after asynchronous permission checks.

## 2.1.15

- Add an optional `ninebot.ask` response Action using an existing Home Assistant AI Task provider, with no required model vendor.
- Return actual local tool results, quality and sources; generated prose does not replace measured values or saved records.
- Bound each query's duration, tool calls, concurrency and response size, and require explicit selection for multi-vehicle reads.
- Recheck the original user's consent and ownership before returning results; cancel active queries when the Assistant API is withdrawn.

## 2.1.14

- Clarify daily mileage sources, whole-ride end-date attribution and overlapping trip-page selections in versioned Assistant help.
- Explain score 0 as the integration's unsupported-display rule, preserving the distinction from battery health or SOH.
- Scope MCP read-only guidance to the global route and retain account consent, request budgets and separate human approval for task applications.
- Verify native MCP route policy and per-turn Conversation selection updates, with matching bilingual guides.

## 2.1.13

- Focus account-budget help on request pacing, avoiding unrelated task-application matches.
- Recognize preview and application tool names in help, including their native prefixes, and clarify that approvals share the account request budget.
- Add native MCP checks for untrusted device metadata and distinguish tool-I/O cancellation from provider-generation deadlines.
- Align evaluation contracts with account-scoped cursors, local missing-detail errors and recorded task applications.

## 2.1.12

- Distinguish selected details from the shared attempt allowance, including retries, in task previews, applications and progress.
- Preserve the earlier preview allowance field and document the matching English and Chinese response contracts.

## 2.1.11

- Preserve task identifier types and constraints when combining the native read/help and task APIs, in either selection order.
- Share the task-reference validator and serializer while retaining existing authorization and execution checks.
- Clarify preview, application submission and later human approval in task guidance and the bilingual user guide.

## 2.1.10

- Query one explicit historical business date through the native Assistant statistics tool, reusing local daily projections and their metric quality.
- Keep existing relative periods and distinguish verified empty days from missing observations; reject future dates before reading the archive.

## 2.1.9

- Preserve trip and month observation times in native Assistant pages, including empty results and continued pages.
- Distinguish the current query time from the page's fixed selection time, and apply the per-ride size limit to the final returned fields.

## 2.1.8

- Focus help retrieval on matching topic keywords, keeping prose-only discovery when no topic keyword matches.
- Clarify the version boundary for sign-in support logs in the bilingual guides and versioned help corpus.
- Check native Conversation API reuse, current-user permissions, Action responses and cancellation alongside the existing MCP canary.

## 2.1.7

- Add a development reference host for evaluating period statistics, synchronization health and versioned help through the native Ninebot MCP collection.
- Validate checked receipt presentation with dates, metric quality, observation times and source citations, retaining the test model’s draft separately.
- Exercise explicitly requested task checklists within the reference host’s existing tool and request limits.

## 2.1.6

- Keep public-help answers focused on documented concepts by default; retrieve advisory task checklists only when explicitly requested for a specific task.
- Clarify the distinction between general synchronization guidance and a selected vehicle's current synchronization state in English and Chinese.

## 2.1.5

- Separate unverified raw-sample unit guidance from maximum/average-speed and battery-score help, and return ready-to-use pinned-source citations with the knowledge corpus version.
- Document native MCP prompt selection and keep task-evaluation boundaries aligned with native human review.

## 2.1.4

- Keep closed Assistant task drivers detached when restoration finishes after account shutdown or replacement.
- Close read-only archive connections when validation or initialization fails, preserving the original database.
- Resume temporary history-busy retries after restart instead of treating saved scheduler state as invalid.
- Clarify cached-data capabilities, group observation times, ACC and seat-latch semantics in the native Assistant tools.
- Ground period answers in the selected vehicle, business dates, coverage and returned sources.
- Distinguish the unverified fourth track column, energy, power and latch-unlock labels; curate Traditional Chinese archive and command feedback.
- Refresh field-to-entity evidence, local-history action descriptions and Assistant task consent across shipped languages.
- Tighten synthetic evaluation privacy checks and scope descriptive field checks to their actual consumers.

## 2.1.3

- Skip Recorder writes for unchanged statistics while retaining corrections and chart configurations.
- Drain active client operations and late subprocess creation before releasing session resources, including concurrent close and repeated cancellation.
- Keep vehicle-discovery completeness bound to its own payload during metadata lookup.
- Reject pending query receipts when the broker closes during final consumer authorization.

## 2.1.2

- Add an optional, separate native task API for previewing missing trip details, requesting review and reading progress.
- Review exact vehicles, dates, selected identities, request limits and expiry in a native administrator panel before approving cloud work.
- Run approved scopes through the existing history scheduler with durable checkpoints, bounded retries, shared account pacing and verified saved results.
- Preserve caller identity and account/vehicle consent through execution; support cancellation, restart recovery and approval-safe backups.
- Add native review/result notices and two versioned task checklists alongside the local read tools.
- Verify the packaged panel, native HA WebSocket, task runner and SQLite result together with synthetic data.

## 2.1.1

- Add versioned public-help search with eleven bilingual topics, immutable source references and bounded local retrieval.
- Include eight read-only task checklists for vehicle selection, statistics, saved trips, synchronization and troubleshooting.
- Clarify cached-data readiness, observation times, access failures and account request pacing in Assistant results.
- Prepare scope-bound detail claims, durable attempt budgets and verified confirmation storage for subsequent task support.

## 2.1.0

- Add an optional native Ninebot LLM API with six local read tools for authorized vehicles, current readings, period statistics, saved trips, local details and history health.
- Require an active administrator and separate account/vehicle consent on every call; preserve user Context and verify ownership again before returning data.
- Return bounded values with units, observation times, coverage and source evidence. Keep precise locations, raw responses and cloud refresh outside the read API.
- Bound per-user call rates, concurrent reads, response size and execution time; release admission on cancellation.
- Document native MCP setup, privacy and troubleshooting in English and Chinese; localize Assistant settings in all shipped languages and provide synthetic evaluation specifications.

## 2.0.4

- Preserve the observed local endpoint and HTTP status in service startup failure logs.
- Identify vehicle-discovery failures while retaining more specific authentication context.
- Clarify native debug logging and diagnostic entity settings in the English and Chinese guides.

## 2.0.3

- Document native dashboard sections for vehicle and period summaries, preserving numeric sensors and their statistics.
- Add a read-only Actions download audit with full release pagination and per-package counts.

- Show control-vehicle selection and historical-sync settings only when their parent feature is enabled on Home Assistant 2026.11+.
- Preserve saved values when conditional fields are omitted, including unlimited request budgets and previously selected vehicles.
- Keep the existing direct form on earlier Home Assistant versions, with unchanged defaults and archive-management access.

## 2.0.2

- Add the native vehicle category and Marketplace installation instructions while retaining HACS installation for earlier Home Assistant versions.
- Read device identifiers through the supported DeviceInfo representation on new and older Core versions.
- Use Home Assistant's contextual entity-name formatter in the history browser and editor, retaining legacy display names on older frontends.
- Add an independent published-Core API check alongside the compatible runtime test boundaries and document default-catalog preparation.

## 2.0.1

- Add native sign-in failure logs with a per-attempt support identifier and reviewed local stage, endpoint and proxy error metadata.
- Keep authentication errors distinct from unclassified service failures, without logging credentials or upstream response text.
- Export basic diagnostics when account setup has failed or its runtime is unloaded, including when the backend package is unavailable.
- Clarify the diagnostic-entity display option and document native debug logging before an account exists.

## 2.0.0

- Complete the 2.0 refactor across 107 betas and four release candidates, with independent accounts, coordinated live data and native Home Assistant representations.
- Provide five adaptive polling profiles, bounded control confirmation and recovery from incomplete vehicle discovery.
- Combine period summaries, semantic events, optional calendars, response Actions and verified long-term statistics imports.
- Preserve ride details and better GPS geometry through incremental acquisition, restart checkpoints, coverage checks and local recovery.
- Store account-owned schema 7 archives with retained history, same-account reconnection and validated scoped export/import.
- Carry forward rc4 runtime behavior, entity identities, archive schema and dependency pins.
- Consolidate bilingual guides and the [2.0 development history](docs/releases/2.0.md); clarify package download counts and third-party attribution.
- Compare stable changes against the previous final version even when an RC was promoted to GitHub Latest.

## 2.0.0rc4

- Include the polling-profile migration and seat-unlock confirmation message fixes from PR #152.
- Drain owned resource work through repeated cancellation before releasing sessions, files or processes.
- Continue independent account-setting cleanup after a store failure and report actionable storage Repairs.
- Confirm rated-parameter writes, retain failed edits for retry and preserve newer changes during an in-flight save.
- Repair today-mileage demand when other daily sensors are disabled; remove its unused duplicate calculation path.
- Read historical progress in one actor snapshot and reuse unaffected vehicles’ summary views and caches.
- Refresh field evidence, translated options, installation guides and candidate-validation reuse.

## 2.0.0rc3

- Drain cancelled import and migration file work before releasing temporary directories, including repeated cancellation.
- Reclaim removed-entry credentials, nominal parameters and event cursors separately from retained account history, with ownership/reference checks and actionable cleanup Repairs.
- Apply consistent bounded Retry-After handling to native history and local REST reads; resume every archive before isolating deferred backup cleanup failures.
- Share daily summary projections across sensor consumers and restore each archived month once during validation.
- Centralize import projection notifications and declare broker-managed platform concurrency, preserving replaceable control confirmations.
- Retry interrupted GitHub metadata reads without replaying release mutations.
- Verify complete candidate validation provenance and matching Git inputs, reuse valid promotion evidence, and select topic changes from the shared ancestor.
- Refresh the English/Chinese guides, upgrade notes and development contracts.


## 2.0.0rc2

- Add five adaptive update-speed profiles with native selectors and translations; retain custom intervals until explicitly changed. Apply polling-only changes without reopening the account or archive.
- Adapt current queries to charging and ACC activity, with finite charge-transition, external-unlock and stop follow-ups. Keep trips settling through bounded current-month checks and preserve lock-confirmation behavior.
- Apply shared local periodic admission, fair deferral and safe activity diagnostics. Avoid routine warning logs for isolated status-query failures.
- Schedule status, battery, travel and discovery independently with bounded asynchronous admission and monotonic deadlines. Keep current readings responsive while another group normalizes or saves data.
- Use separate 60-second status and battery targets by default, retaining legacy custom intervals until a preset is selected. Keep observation validity, query caches and the ten-minute ride-completion window independent of polling speed.
- Keep daily-index repair on its own cadence and expose safe per-group targets, retry waits, queue time and request duration in diagnostics.
- Clean up cancelled or failed history exports after pending filesystem work finishes. Reserve export slots before creating files, and retain completed downloads until their normal expiry or shutdown cleanup.

- Publish rediscovered vehicles immediately and complete native manual refreshes before returning. Reap archive worker threads off-loop before closure finishes.

## 2.0.0rc1

- Prepare the first 2.0 release candidate, carrying forward the account-owned schema 7 archive, validated history transfer, incremental synchronization and connection-recovery fixes from the beta series.
- Expand the English and Chinese installation, history, database and migration guides. Document account removal/reconnection, scoped export/import, capacity management and first-upgrade consolidation.
- Refresh the architecture diagrams and contributor navigation, including the account archive lifecycle and current lock-confirmation timing.
- Add an explicit promoted-candidate publication channel: RC versions from main can be published as a regular Release and Latest.
- Update the full CI boundary to Home Assistant 2026.1.0 and 2026.10.2, verify dependency consistency, retain test/coverage reports and require documentation validation before publication. Refresh legacy test expectations and establish a measured 91% coverage floor.

### Upgrade notes

- Back up the full Home Assistant configuration before upgrading from 1.x or an earlier beta. Legacy history databases are validated and consolidated into schema 7; successfully merged copies are removed. The first upgrade can take a few minutes.
- Existing account settings and entity identities are retained. New accounts keep calendar and background historical acquisition off until enabled in account options.
- The bundled history map and custom cards remain early alpha. Core synchronization, local queries and native entities work independently of that interface.

[2.0 beta-to-RC overview](docs/releases/2.0.md) groups all 107 betas by design stage and delivered capability.

## 2.0.0b106

- Consolidate managed legacy, retired and imported databases into one account archive. Preserve distinct business originals in schema 7, then remove successfully merged source files and temporary rollback copies.
- Merge every selected source in older export packages, including rides present only in their evidence databases. Preserve better tracks and verified discovery coverage.
- Fix archive downloads from account options and use UTC timestamps, account/vehicle counts, scope fingerprints and unique export IDs in filenames and manifests.
- Upgrade supported older SQLite copies before import, retain failed sources for review and keep healthy history available when one source cannot be consolidated.

### Upgrade notes

- Back up Home Assistant before upgrading. Verified legacy database copies are removed after consolidation; failed, foreign or unrecognized sources are retained. Downgrading from schema 7 requires restoring a matching backup.

## 2.0.0b105

- Retain local ride history by default when removing an account, and reconnect the archive when the same account is added again. An account option allows deletion instead.
- Consolidate retained entry archives into one account-owned database with validated ride deduplication, recovery snapshots and preservation of better track geometry.
- Add administrator export and import for whole accounts or selected vehicles. Accept versioned ZIP packages or current-format SQLite files with validation, preview and confirmed merging.
- Resume from verified historical pages and keep ongoing synchronization checkpoints instead of repeating the initial scan.

### Upgrade notes

- Back up Home Assistant before upgrading. Existing entry archives are validated and consolidated when the integration next loads; original files are retained for recovery.
- After migration, reverting to an earlier version requires restoring a matching backup because earlier versions do not read the account-owned archive directory.

## 2.0.0b104

- Preserve known vehicles, native routing and local trip history when cloud discovery returns an empty or incomplete list; retry discovery promptly without renewing uncertain ownership.
- Refresh demanded vehicle status independently of slow history rounds, publish successful readings immediately and reserve queue capacity for real-time queries.
- Use bounded recovery backoff, respect server cooldowns and reduce background acquisition during discovery/connection failures. Expose retry timing and status freshness in sanitized diagnostics.
- Retain entity identities, existing options, precise dependency pins and command confirmation behavior.

## 2.0.0b103

- Refresh demanded trip data at the business-day boundary and after entity setup, retaining request coalescing, account budgets and failure backoff.
- Keep verified same-period daily, monthly and latest-trip values available during short connection failures and offline restart, with original receipt times and explicit cache status.
- Update daily and monthly entities immediately when the local archive changes; preserve entity identities, original precision and strict historical-statistics validation.

## 2.0.0b102

- Enable controls and select all sign-in-verified vehicles for new accounts; retain existing user choices and use a 60-second default status interval.
- Leave rated battery voltage/capacity empty until provided, accept either field independently and support clearing values.
- Repair incomplete current-month ride lists on demand for daily statistics, sharing the account request budget without downloading details or tracks.
- Rename latest distance, average consumption and average speed without changing entity identities.

## 2.0.0b101

- Make the ride calendar and historical acquisition opt-in for new accounts, retaining existing preferences and labeling history settings as Beta.
- Move vehicle controls to the top of account options and use a native multi-select dropdown with clear vehicle identification.
- Replace the hourly history quota slider with an integer input: default 60, or 0 for no hourly quota while retaining serialization and upstream backoff.

- Allow new vehicle/seat unlock commands while an earlier confirmation is pending; newer commands replace the old readback without replaying an earlier command. A seat lock action may cancel an unconfirmed wait but cannot remotely close the compartment.
- Add reported, revised and late-confirmed trip events and concrete power/charging/lock event types, with one default-on Beta switch for both event entities.
- Move latest trip start/end into the existing trip event attributes, retiring the two standalone timestamp sensors. Update automations that reference those sensors.
- Standardize trip/average-consumption names, add today/yesterday average consumption from complete matching records, and display native ride durations in hours with four decimals.
- Clarify the read-only trip history calendar: no active event does not mean disabled.

## 2.0.0b100

- Extend vehicle and seat unlock confirmation to fifteen seconds with immediate target updates and bounded status polling.
- Keep an observed seat unlock visible for at least five seconds while retaining the reported latch state separately. Observe seat status for up to sixty seconds, tapering after fifteen seconds.
- Distinguish latch state from compartment-lid position; existing reports do not provide an independently verified lid-open field.

## 2.0.0b99

- Show compact ride time ranges and durations from original seconds, while retaining numeric sensor identities and native unit preferences.
- Add vehicle state events for observed power, charging and lock transitions, with silent startup/reconnection baselines and localized summaries.
- Clarify monthly trip-list completeness and history progress, and standardize recent-ride names across all supported translations.

## 2.0.0b98

- Consolidate history sync and resume into one diagnostic button; retain pause and the resume Action. Update synchronization icons from cached progress.
- Gate debug-only history status, last-success and raw views without changing their identities or user-disabled preferences. Classify history progress/calendar as diagnostics and use the device name for the location entity by default.
- Share one background-request policy across settings, manual actions and archive writes: default 60, maximum 120 per account/hour, with an adaptive scheduler and existing fairness/backoff.

## 2.0.0b97

- Observe lock commands with up to eight status reads across ten seconds, confirming each fresh target immediately and skipping overdue slots after slow responses.
- Observe seat relocking for ten seconds after confirmation. Keep five seconds of recent-unlock feedback separate from the actual lock state.

## 2.0.0b96

- Simplify sign-in to account and password, then open vehicle feature settings. Keep SMS sign-in unavailable until delivery is verified.
- Hide the opaque region suffix in automatic account titles while preserving custom titles and existing sessions.
- Use one rated-parameter setup entry, keep location settings after sign-in and place debug mode last.

## 2.0.0b95

- Distribute `ninebot.zip` through HACS, with SHA256 checksums and verified runtime contents. Older releases retain source-archive installation.
- Add draft-first automated package publication and cumulative package-download statistics in the English and Chinese documentation.

## 2.0.0b94

- Reuse the validated selected geometry within each local detail read instead of scanning the same full trail twice. Each new read still validates source hashes, identity, full-track quality and offsets; partial corruption fallback and retained higher-quality geometry are unchanged.
- Add a reproducible synthetic archive profiler and same-run baseline comparison. No schema, index, identity, dependency or cloud polling changes.

## 2.0.0b93

- Add permission-checked, cancellable local history subscriptions. Batched archive commits show a local update notice without replacing the selected rides, map view or playback; notifications contain only device versions, never GPS/raw data.
- Share identical in-flight local detail reads per connection/user/parameters; retry a transient local read once. Do not share consumed page cursors or retry cloud operations.
- Refresh stale selected geometry explicitly and preserve comparison state. Reconnect from local first pages, cancel listeners/timers/tasks on disconnect/unload, and fall back to manual reading on unsupported backends.
- Cancel a pending Canvas redraw before a synchronous view redraw loses its handle, so permission changes and map removal leave no queued work on a destroyed renderer.
- No persistent schema, entity identity, dependency or cloud polling changes.

## 2.0.0b92

- Fence descending local history continuations with a connection-local vehicle catalog version. Unrelated vehicles, progress writes and unchanged receipt refreshes no longer discard a valid page; relevant catalog/scalar/membership/saved-detail presence changes still reject mixed reads. Ascending Action cursors retain their account-wide behavior.
- Bind saved track continuations to the selected raw geometry and parser contract rather than unrelated archive/scalar revisions. Legacy responses retain the conservative fingerprint fallback.
- Use transactional TEMP counters/triggers only; no persistent schema migration or archive deletion. Page receipt/coverage metadata is fresh metadata, not an immutable snapshot certificate. Local update subscriptions and request coalescing follow in the next stage.

## 2.0.0b91

- Turn the history card into a map-first workbench with linked list selection, up to five compared rides, selected-record totals and a focused ride summary. Saved detail is read locally; cloud retrieval remains an explicit action.
- Link map route clicks, source-point sliders and sample-curve hover/brush without network requests. Reuse keyed map layers and preserve the viewport; use Show all routes to fit explicitly. Point units, timestamps and CRS remain unverified.
- Add a visual dashboard editor, responsive narrow-card/mobile layout, keyboard selection and reduced-motion playback. Clear private projections on user/connection/config changes and unload.
- No database schema, entity identity, dependency or cloud polling changes. Reload the browser after updating.

## 2.0.0b90

- Add explicit `sort: desc` local history queries with direction-bound keyset continuations. Existing Action calls remain oldest first by default.
- Merge vehicle streams into truly newest-first card pages, retaining unconsumed rows instead of dividing each page equally among vehicles. Local reads are limited to two in flight with bounded buffers.
- Add recent rides (up to five years), last 7/30 days and previous/next month navigation. No cloud requests, archive schema, dependency or entity identity changes.
- Descending continuations are single-use after a successful authorized read; failed requests retain them. Reload the browser after updating the integration.

## 2.0.0b89

- Allow a failed same-month discovery retry to reuse its existing active slot when all 12 month slots are occupied. New distinct months remain bounded by the same limit.
- Preserve superseded attempt evidence, discovered IDs, retry cooldowns and restart continuity; no database schema, dependency or entity identity changes.

## 2.0.0b88

- Automatically re-enumerate unverified baseline months outside the recent incremental window using existing month runs and the shared account budget. Persist fair gap selection and 6-hour-to-7-day retry cooldowns; manual work joins the same scope.
- Retain original failed pages/manifests/root counts. Effective progress separately reports initial, resolved and remaining gaps only from complete managed page chains; recovered run IDs and detail health are included before success.
- Keep stable old months and saved mature details reusable. Broken local evidence is not overwritten by an implicit cloud repair, and server-degraded geometry still shows gaps even when all known details are saved.
- No dependency, database schema or entity identity changes. This is recorded acquisition coverage, not independent raw-byte or whole-cloud certification.

## 2.0.0b87

- Local ride reconstruction now detects applicable scalar provenance/source/presence metadata conflicts even when the numeric values match, and restores precision below the retained detail's proven floor.
- Limit repairs to detail-supported fields. Preserve unrelated presence states, provenance, parser identity and retained higher precision; a later list's missing-field state is not overwritten from an older detail.
- Keep existing identity witnesses, backups, ownership/transaction guards, original raw and geometry selection. No database schema, dependency, entity identity or cloud-request changes; this does not certify all ride metadata.

## 2.0.0b86

- With history preservation enabled, retain one private current raw source per recorded month alongside its normalized projection, including ordinary, fallback, action and native-page receipts. No additional cloud queries.
- Migrate archives to schema 6 with a validated schema-specific recovery copy; retain schema 5 missing-detail startup recovery and prior reconstruction checkpoints. No historical page/detail deletion or entity identity changes.
- Existing local `sync_history` verification actions can replay one month selected by `start_month`, returning `month_source_check` for summary, precision and returned IDs. Missing, stale, unsupported, corrupt and conflicting sources remain distinct; no raw payload is returned.
- Current sources are bounded replaceable snapshots, not a log of every poll. Legacy uncaptured responses cannot be recreated. Raw page/detail receipt certificates retain their original scope.

## 2.0.0b85

- Preserve a history response that explicitly reports a different month as an unverified schema-gap page, instead of rolling back its evidence and retrying the same page indefinitely.
- Do not import its ride IDs or month summary. Continue scanning subsequent months, retaining the gap across restart; local page reuse and reference checks apply the same month constraint.
- No extra cloud requests, database schema, dependency or entity identity changes. A saved anomalous response is not a complete or verified month.

## 2.0.0b84

- Add separate captured-page reference checks to the existing bounded local archive audit: compare verified raw page IDs/counts with page headers, identity indexes and ride/month membership presence.
- Reuse each decoded page, persist progress atomically with the original audit, and report conflicts/unverifiable pages separately from raw-byte integrity. Old raw-only scans remain raw-only.
- Expose scoped results through existing local verification actions; no automatic index repair, cloud requests, schema or entity identity changes. Whole-reference/normalized/cloud certification remains false.

## 2.0.0b83

- Rotate vehicles independently for detail preservation and month discovery, avoiding a fixed vehicle/request-family pairing when both queues stay busy.
- Persist both family cursors across restart, retain legacy cursor fallback and keep the shared account request budget unchanged. No extra cloud requests or entity identity changes.

## 2.0.0b82

- Distinguish current-month recorded pagination evidence from partial single-page observations in local trip responses and the history card.
- Match bounded page headers/ID indexes/membership to the current receipt; newer summaries or inconsistent evidence remain unverified. No cloud requests or entity identity changes.
- Preserve raw-page coverage and unknown coordinate/unit semantics; this metadata indicator is not a raw-payload integrity or whole-cloud-history certificate.

## 2.0.0b81

- Block new history completion when enumerated IDs have missing ride/month links or inconsistent latest-list membership flags.
- Expose affected-ride counts and show verification pending even for a previously completed task with newly detected gaps.
- Keep structural startup/backup validation separate so retained archives can still be backed up and repaired; no automatic selection rewrite or cloud requests.

## 2.0.0b80

- Recover missing ride/month membership links only when bounded original page evidence proves the same identity and start time.
- Use existing local reconstruction backups, ownership guards and atomic checkpoints; preserve current complete/partial-list selection and all raw originals.
- Version the expanded reconstruction contract while accepting old checkpoints; unproven links stay blocked and global reference-completeness claims remain false.

## 2.0.0b79

- Read per-vehicle statistical month facts, the latest ride and their archive revision in one actor operation, preventing mixed versions during background writes.
- Capture historical list detail-saved flags within the same read as its rows, coverage and cursor revision.
- Keep bounded reads, latest-query budget fallback, ownership checks, entity identity and offline browsing behavior unchanged.

## 2.0.0b78

- Preserve the oldest confirmed ride ends first within the existing 150–180 day local risk band, instead of selecting younger trips first.
- Keep newest-first ordering outside that band and use deterministic ride-ID ties; unknown end times do not receive an inferred deadline.
- Preserve per-account budgets, vehicle rotation, stable detail reuse and persisted retries without changing historical range or retention.

## 2.0.0b77

- Show an explicit history-sync reason when an accepted account vehicle list no longer includes a retained vehicle, instead of only an unavailable status.
- Keep history reads, network requests and controls blocked for absent vehicles; retain the original baseline and resume it when the vehicle is positively rediscovered.
- Include only safe vehicle-list freshness metadata in the absence state, with translations for every supported locale.

## 2.0.0b76

- Reuse complete, verified independent old-month page evidence during first history discovery, without consuming another cloud request.
- Validate bounded raw pages, hashes, timestamps, totals and indexed ride membership before atomic promotion; keep original receipts and separate local acceptance provenance.
- Fall back to normal discovery for recent, incomplete, stale or oversized evidence; preserve shared budgets, detail completeness and entity identity.

## 2.0.0b75

- Use the current decision time for detail claims so timer jitter cannot favor later month claims at the budget boundary.
- Publish active history phases, next local request/retry timestamps and successful page/detail commits separately from full-task completion.
- Expose recorded multi-page month counts instead of a hardcoded false real-world verification claim; keep rate limits and entity identity unchanged.


## 2.0.0b74

- Continue vehicle-scoped manual incremental work when automatic synchronization is disabled.
- Skip months waiting for retry so another due month can use the shared history budget.
- Join an existing current-month page run on repeated default sync requests instead of fetching another serve window.


## 2.0.0b73

- Follow up recently saved ride details instead of treating an early response as final.
- Count unchanged scalar and saved detail content as stable observations; growing geometry resets the follow-up count, and retries survive restart.
- Keep mature unchanged details cached, preserve the existing task checkpoint shape and shared request budget.


## 2.0.0b72

- Recover narrowly scoped missing detail originals at startup only when verified receipts and matching account-local sources prove identity and provenance.
- Validate a temporary database before publication and preserve the damaged original file bytes; unsupported or incomplete recovery leaves the original untouched.


## 2.0.0b71

- Persist per-role recovery-source search cursors instead of repeatedly inspecting only the newest eight copies. Inspect at most eight source copies per ride batch; continue through a captured managed-name interval across restart, pause and ordinary background ticks.
- Keep a ride pending while local source search has more work. Report source-copy checks and pending recovered roles without incrementing completed/failed ride counts early. Retain and publish partial recovery while waiting for the other role, then account for that ride once.
- Preserve old checkpoints through explicit additive defaults, use no arbitrary paths or cloud requests, and do not claim an immutable filesystem snapshot or recovery of future copies. Payload digest/owner/metadata verification and forensic preservation remain unchanged.

## 2.0.0b70

- Recover byte-corrupt referenced detail objects from bounded managed account-local recovery copies, only when owner, vehicle/ride, exact existing digest and all source metadata match. Validate decompression, identity and current redaction rules before copying; never change reference hashes, selected geometry or receipt timestamps.
- Preserve and verify bounded damaged bytes in quarantine before replacement, update matching integrity receipts and raw-inventory fences, and commit recovery with the existing per-ride checkpoint. A readable recovered role can be retained even if another role remains unavailable; report partial repair and gaps rather than full success.
- Keep foreign, unreadable, locked, absent and oversized sources isolated. No arbitrary backup path, implicit cloud repair, source deletion, entity identity or Recorder change. The newest-eight-copy search is bounded; a missing candidate is not proof every historical copy was exhausted.

## 2.0.0b69

- Verify explicit ride/detail identities when reading retained latest and selected-geometry originals. Refuse contradictory originals per role, preserve their bytes and keep a readable surviving role through the existing partial-view contract.
- Extend local reconstruction to recompute and restore derived track-quality indexes from independently decoded role originals. Quality-only repairs do not replace newer scalar observations, change geometry selection or invent coordinates, timestamps or units; reuse bounded role-quality parsing.
- Version the reconstruction checker and preserve older job cursors. A partially processed older scan finishes with a declared gap rather than claiming new checks covered earlier records. Refresh cached history progress after repair without clearing unresolved Repairs.

## 2.0.0b68

- Add explicit local reconstruction operations to `sync_history`: start, continue, status, pause and cancel. Rebuild only scalar/time-index facts supported by trusted saved originals; require recorded identity evidence for ID-less details and refuse stale source data.
- Persist bounded per-vehicle jobs and resume requested work on the existing low-priority tick, with one ride per batch, restart-safe fairness and one checked private recovery point per job. Commit repaired indexes and checkpoints together; preserve raw bytes and receipt times. Ordinary startup and backup checks remain strict.
- Refresh local projections after successful repairs and expose safe cached recovery counts on existing sync entities. Preserve unresolved Repairs, explicitly report changing scopes and unverified fields; this does not prove all references or complete cloud history. No cloud requests, vehicle commands, new entity identities or Recorder migration.

## 2.0.0b67

- Upgrade archives explicitly to schema5 with a validated source-schema recovery copy and atomic rollback. Preserve business payloads/checkpoints, expire pre-upgrade scan certificates and require the matching backup for older-version rollback.
- Bind reusable object-check receipts to account/vehicle, logical identity, digest, source metadata and checker contract. Between daily deep scans, verify only unmatched receipts; per-vehicle mutation fences avoid unrelated-car rescans. Report receipt scope separately from cloud/reference/normalized completeness.
- Preserve bounded corrupt bytes and their compressed hashes in a private deduplicated quarantine, without deleting originals. Oversized objects remain pinned in place; missing bytes are recorded explicitly. All blob reads remain bounded before materialization, and an oversized object no longer blocks healthy reads on reopen.
- Expose only safe receipt counts/scope through verification Actions and cached audit scope on existing progress entities. Trusted index reconstruction and complete projection/reference recovery remain subsequent M5 work.

## 2.0.0b66

- Recover read-only local detail views from independently validated latest or selected-geometry payloads. Preserve normalized scalar snapshots, explicit unavailable-role/evidence provenance and real receipt times; refuse when neither object survives.
- Keep archive writers and quality backfill strict, preserve corrupt bytes and Repairs, and flag missing payload objects without weakening database/schema/account checks. Bound local blob reads before opening oversized bodies.
- Show localized partial-data notices in the history card and include evidence-role changes in track chunk fences to prevent mixed routes. No implicit cloud repair, entity identity or Recorder changes; full trusted reconstruction and incremental audit receipts remain follow-up work.

## 2.0.0b65

- Advance local history payload audits in low-priority bounded batches after normal preservation work. Share manual checkpoints, persist vehicle fairness and cool completed scans for a day instead of restarting for every arriving page. Respect automatic-sync opt-out, pause, backup, shutdown and storage/ownership guards; use no cloud request budget.
- Reserve compressed and decoded byte budgets before opening bodies, load one object at a time, flag oversized objects from metadata and yield between objects after a cooperative time budget. A single bounded decode is not preemptible.
- Expose cached captured-audit phase/counts/time on existing history progress entities. These are not cloud coverage or current integrity certificates; full incremental audit receipts, reference/index checks and trusted recovery remain subsequent work.

## 2.0.0b64

- Isolate corrupt saved payloads from healthy archive writes and other vehicles. Preserve damaged bytes, report a separate translated Repair and retain strict database, schema and ownership protections.
- Add explicit local verify, verify_continue and verify_status history operations with persisted checkpoints and at most eight objects per batch. They use no cloud requests and do not imply complete cloud coverage or normalized-index verification.
- Fence audit validity against both projection revisions and transactional raw-inventory changes, including raw-only page receipts. Preserve earlier scan evidence, expire current proofs after later writes and treat older unfenced checkpoints as unverified.
- Document the bounded manual verification workflow. Automatic deep audit, proven recovery and map/calendar/statistics consistency remain subsequent M5 work; real cloud pagination is still unverified.

## 2.0.0b63

- Add four enabled local history sensors: sync status, verified month scan progress, saved discovered-detail progress and last successful synchronization. Keep unknown denominators and distinct completion stages; properties never query the archive or cloud.
- Add history sync/pause/resume buttons through scoped Actions, preserve user context and keep historical work independent of physical controls. Update cached views immediately after operations and for newly discovered vehicles.
- Expose automatic history sync and per-account archive quota (32–2048 MiB, default 100). Preserve unedited options, never delete data on quota decrease, and recheck capacity before resuming writes.
- Add names/states/icons in 21 locales; diagnostics now obtains the actual installed integration version from the HA loader. Real cloud pagination remains unverified; resumable deep archive verification is M5 follow-up work.

## 2.0.0b62

- Separate the fixed first-history baseline from coalesced single-month incremental scans. Reconcile recent observations locally before requesting extra pages; rotate baseline, incremental and legacy tasks under shared budgets.
- Add synchronize, pause, resume and local sync_status history operations. Explicit months all enter durable work; manual requests continue across restarts even when automatic seeding is off. Preservation and per-vehicle pause still govern execution.
- Deduplicate page bodies by content while retaining independent receipts and legacy inline evidence. Schema 3 upgrades save a validated recovery copy before schema 4 changes.
- Keep transient runtime fences from disabling healthy archive writes. Progress entities and user capacity options are separate follow-up milestones; real cloud pagination remains unverified.

## 2.0.0b61

- New accounts enable background full-history discovery for fresh owned vehicles, with lazy month/page checkpoints and the existing shared request budget. Existing explicitly disabled preservation stays disabled.
- Commit normalized ride memberships with private page evidence; keep live monthly raw data and legacy selected-range jobs separate. Reuse saved details and build quality indexes locally without downloading them again.
- Complete the baseline only after discovery and detail evidence are resolved; expose internal gap outcomes for simplified, missing or invalid tracks while retaining the best saved geometry. Progress entities and manual synchronization controls follow in later phases.
- Preserve custom account titles during reauthentication and setup; continue updating automatically generated account titles.

## 2.0.0b60

- Persist independent full-history roots, page evidence and monthly scan manifests. Commit evidence and checkpoints atomically; repeated/empty pages, changed totals and schema gaps cannot appear as full coverage.
- Share the existing durable history request budget; preserve in-flight claim leases and retry checkpoints across restarts. Retain unknown safe business fields while redacting credentials.
- Migrate schema 1/2 with a validated recovery backup and disk-space preflight. Preserve old data when capacity is lowered; support a bounded capacity recheck through the archive API. Default remains 100 MiB.
- This is the M1 storage foundation, not automatic full-history synchronization or progress entities. Downgrading after schema 3 migration requires restoring the pre-migration archive backup.

## 2.0.0b59

- Add a history-only encrypted page transport using the pinned ninecli session and shared client lock. Existing telemetry, controls and trip details continue through authenticated loopback serve.
- Only ninecli can refresh/write the session; account/file-revision fences reject foreign or rotated responses. History transport fixes the upstream host, verifies TLS, refuses redirects and bounds streamed/gzip responses.
- This is the M0 protocol foundation. Automatic full-history jobs, progress entities and cloud pagination completeness are not delivered in this version; no production cloud tests were performed.

## 2.0.0b58

- Fix fetching old recorded trip details when the latest monthly response contains only newer rides. Resolve verified vehicle/month memberships directly without rereading the month.
- Show saved-detail availability in the trip card; missing routes display guidance instead of sending a predictably failing local request. An explicit detail fetch enables the saved route when persistence succeeds.
- Keep partial history, account/vehicle guards, conflict and complete-list withdrawal handling, entity identities and archive schema unchanged.

## 2.0.0b57

- Extend the optional history card with up to five selected vehicles and saved-route overlays, bounded local pages and per-vehicle continuations. Keep existing single-vehicle configuration compatible.
- Add strict archive-only detail reads, version-fenced source chunks, gap-aware raw curves, local source-point playback and bounded display thinning for long routes; originals remain intact. Clear private projections on user, connection, date, selection or access changes.
- Bundle pinned Leaflet 1.9.4 and its license; tiles are off by default, with explicit optional OpenStreetMap privacy disclosure. Simplified historical points are previews, and coordinates/point units remain unverified.
- Provide standard native calendar/statistics card configurations without automatic Recorder writes or private frontend APIs. No new entities, identity migration, cloud capture or vehicle control.

## 2.0.0b56

- Add durable per-vehicle sparse month repair through sync_history repair/repair_continue/repair_status/repair_cancel. Select up to 12 months without rereading the intervening history; shared account budget and background fairness survive restart.
- When preservation is enabled, reconcile the previous month at most daily during the first seven days of the new month. Keep partial coverage explicit; one successful partial read ends a repair instead of repeatedly polling an unsupported cloud page.
- Bound queue metadata to 128 tasks, preserve all ride/track evidence when recycling finished task slots, drain cancelled/unloaded queries and retain backup/checkpoint fences. Jittered retries respect Retry-After; eight consecutive sparse failures suspend the task until an explicit new request.
- Keep ninecli serve, authentication, IDs and raw unit/coordinate boundaries. History maps remain the next H5 phase.

## 2.0.0b55

- Resume explicitly selected missing-month ranges in opt-in background preservation, one missing month per tick with durable checkpoints and the shared account detail/month request budget. Local known partial months remain explicitly partial rather than being repeatedly fetched as unverified pagination.
- Persist vehicle fairness and alternate pending range/list work with detail preservation across restarts; keep existing foreground sync batches when background preservation is disabled. No new automatic full-history range, entity identities or cloud endpoint assumptions.
- Previous-month reconciliation and explicit sparse month repair remain subsequent H4 work; H5 map rendering is not yet delivered.

## 2.0.0b54

- Add opt-in background preservation for known ride IDs, independent of enabled calendars/entities. Persist claims, retry times and account budget in the existing archive; restart does not reset the budget.
- Reuse stored stable details, detect scalar fingerprint changes, use finite recent-ride rechecks, round-robin vehicles and background Broker priority. Defaults to 30 logical detail requests/account/hour; no full-history scan or unverified cloud paging.
- Preserve existing backup/cancellation/owner fences, safe diagnostic status and no repeated ordinary failure logs. Sparse month-gap scheduling remains a subsequent H4 step; map rendering remains H5.

## 2.0.0b53

- Prefer account-scoped persisted ride details and month observations in historical queries; repeated saved-detail reads issue no cloud request and remain usable during authentication/freshness failures while local ownership remains valid. Explicit refresh requires live access and bypasses the response cache.
- Add bounded source-sequence point_offset chunks, preserving full-response quality counts and unknown point units/coordinates. Include archive/scalar revision and geometry receipt context without exposing raw payloads.
- Keep coordinate opt-in, permission/revocation fences and existing response keys; automatic incremental preservation and map rendering follow separately.

## 2.0.0b52

- Preserve requested ride details, full original trail and speed samples in the account-scoped private SQLite archive; sanitize credentials/profile data and retain unknown business fields. Payloads are compressed and content-deduplicated without card/Action point truncation.
- Store the latest response and independently selected geometry; valid scalar corrections still update while degraded geometry cannot erase an older detailed route. Bound revisions to two selected payloads per ride, with no automatic expiry or extra cloud polling. Capacity stops writes rather than deleting history.
- Migrate v1 scalar archives transactionally with a consistent local v1 recovery copy. Existing backup hooks cover private details. Local-first Action retrieval follows in H3; this stage does not yet change query routing.

## 2.0.0b51

- Validate the entire bounded trail response independently of the displayed point limit; report valid/invalid/duplicate counts and strict upstream simplification metadata in historical Action responses. Preserve original point indexes and unverified units/coordinates.
- Keep previous usable geometry when a new detail is empty, simplified, malformed or an unverified reduction, while still applying valid distance/duration/energy corrections. This prevents geometry protection from freezing scalar updates.
- This stage adds quality contracts only: full private detail persistence and cache-first queries follow separately. No extra cloud polling, production HA changes or entity identity migration.

## 2.0.0b50

- Restore today/yesterday ride counts, duration and energy when retained local rides reconcile with the latest monthly count and distance, even if one response returns only a partial list. Check energy and duration independently against monthly reports.
- Keep upstream list coverage, existing entity IDs, source seconds, precision, freshness, account isolation and complete-response omission rules unchanged. No extra polling or automatic historical scan.
- Add focused cloud regression for accumulated lists, restart, field conflicts, scope, query budgets and existing daily/action/export/calendar boundaries; no production HA changes or live vehicle requests.

## 2.0.0b49

- Remove the deprecated tracker `battery_level` property and use the main-battery SOC sensor for device battery information.
- Keep the emergency communication battery independent of the main battery.

### Upgrade notes

- Change automations that read the tracker's `battery_level` attribute to use the main-battery SOC sensor.

## 2.0.0b48

- Separate precise range (`precise_estimate_mileage`), estimated range (`estimate_mileage`), and AI range (`ai_estimate_mileage`).
- Display ranges in km with one decimal place and place AI range in diagnostics.
- Preserve existing entity identities and user display choices.

## 2.0.0b47

- Display all ride durations in hours with two decimal places, including zero; retain native seconds and HA unit conversion.
- Migrate existing owned ride duration entity unit/precision once to h/2 through public registry APIs; preserve IDs and subsequent user choices. Align calendar and optional detail card formatting.
- No functional tests, compatibility dispatch, cloud queries or production changes, per maintainer instruction. Automatic style/distribution checks only.

## 2.0.0b46

- Set integration_type to service as requested; the standard HA entry section now uses the Services heading. No custom account-heading patch.
- Change all ride duration sensors to suggested hours with native seconds retained. Migrate existing owned ride duration registry units once through HA public APIs, preserving IDs and subsequent manual unit changes.
- Use HA DurationConverter for calendar/hour response presentation; keep backward-compatible duration_s and add duration_h. Align the optional history card to hours. Retain integer presentation from b45: short rides may round to 0 h; exact seconds remain available.
- Per maintainer instruction, no functional tests, compatibility dispatch, live queries or production operations. Automatic style and distribution checks only.

## 2.0.0b45

- Reserve the vehicle battery device class for propulsion SOC; retain emergency communication SOC as a separate percentage sensor and explicitly supply main SOC to the GPS tracker.
- Suggest one decimal for Wh/km and integer minute display for ride duration through HA native seconds-to-minutes conversion. Keep unrounded seconds in domain/archive and duration_seconds. Month list coverage suggests integer percentages.
- Add an account option to enable/disable local ride calendars without deleting history or entity identity. Align calendar distance, duration, speed and energy formatting; add start/end and energy intensity to descriptions.
- Keep an observed ride event available through temporary cloud staleness while ownership/storage remain valid. Explain waiting-for-new-ride and expose the last reported ride end, without triggering historical events. Include energy in new completion events.
- Add bounded coordinate-free point-distance samples and track counts to historical responses and the optional card, alongside existing raw speed curves. Point units and CRS remain unverified; do not plot a supposedly accurate GPS map or fabricate km/h sample values.
- HA still controls the Hub heading; there is no supported per-integration Account section override. No functional tests, cloud queries or production operations were performed, per maintainer instruction.

## 2.0.0b44

- Force a one-time canonical rename of owned existing entity IDs, including pre-upgrade custom IDs, preserving unique IDs and old/new migration evidence. Keep collision/ownership guards and subsequent user renames; include inactive parameter entities and converted locks. Update external references from the migration mapping.
- Normalize account titles to the reported username/account/optional region, with one missing-name enrichment at successful setup and no ongoing whoami polling. Retain independent multi-account entries. HA owns the search-section heading; no global frontend patch or unsupported Account heading is introduced.
- Suggest minute duration display with retained native seconds, one-decimal distances, integer consumption/max speed and zero without fractional padding. Keep unrounded raw/domain/archive values and explicit user presentation choices. The optional card displays minutes/integer seconds.
- Standardize main-battery labels/localized statuses, shorten Chinese battery type names, display score/service-remaining zero and explicitly unsupported cycles as Not supported, and missing odometer as Not reported. Move vehicle image to diagnostics; retain device-linked GPS tracking and coordinate consent.
- Per maintainer request, no functional tests or live vehicle/production operations are performed for this release; JS tests join the existing manually dispatched major compatibility workflow rather than running on every beta. Routine distribution/style validation remains automatic.

## 2.0.0b43

- Package an optional ride-history dashboard card: local date-range pages, scalar ride details, source precision and coverage, with explicitly requested single-ride cloud details. Opening or paginating the card never queries the cloud; no GPS tracks, controls, background history scans or browser persistence. Raw speed samples remain explicitly unit-unverified.
- Use the authenticated Home Assistant service-response API, an integration-contained async static route and 21 locale dictionaries. Bound memory to one page and five details, discard stale responses after user/device/date/connection changes, and keep sources in an optional disclosure.
- Apply the same vehicle-scoped Home Assistant permissions to legacy history/statistics/migration Actions; synchronization and Recorder imports require control permission. Preserve vehicle identities, archive facts and b40 remote start/stop polling without a local motion/P prohibition. Correct the current-use field inventory without changing recorded payloads or frozen evidence.

## 2.0.0b42

- Add response-only `get_recorded_trips` for bounded date-range browsing of the local archive, including offline reads. Opening a page never refreshes a month, downloads details or controls the vehicle. Keep received timestamps, source precision and explicit missing/partial/unknown coverage.
- Use revision-fenced keyset pagination, at most 100 rides per page, five-year date ranges, and eight 15-minute runtime continuations per account. Archive changes require a fresh page; incomplete lists retain prior observations and complete corrections preserve evidence outside the current view.
- Enforce Home Assistant read permissions for local browsing and trip/detail queries. Restricted readers need the selected vehicle’s ride calendar, plus its tracker when requesting GPS. Recheck scope and permissions before returning; keep tracks out of the local Action, state and Recorder. Preserve b40/b41 remote command behavior and all entity identities.

## 2.0.0b41

- Add one read-only local ride calendar per vehicle, with native month/day/list navigation and small scalar ride details. Browsing is bounded to five years, 5,000 scanned records and 8 MiB, never triggers cloud backfill and never exports GPS tracks. Preserve complete/partial list correction semantics and archived evidence.
- Restore existing last-ride sensors from a memory projection across older archive months during cloud/authentication failure. Preserve entity IDs, source precision, actual observation receipts and live freshness; historical display never emits completion events or grants control permission.
- Notify new Core calendar subscriptions on archive content changes, without repeated reads for unrelated status/BMS updates. Retain 2026.1 date-read compatibility, 21 locale names/messages, exact ninecli pin and b40 command/readback behavior. Native calendar/trend UI was checked in a synthetic isolated HA, without vehicle/cloud access or production writes.

## 2.0.0b40

- Allow remote stop/vehicle locking without local motion or P telemetry. Keep account consent, allowlist, ownership and known cloud-denial checks; vehicle/cloud conditions decide execution. Retain both remote buttons and the seat-unlock button, with no remote seat locking.
- Send each explicit request once, confirm state at 0/2/5 seconds, then briefly read status at 10/20/25 seconds to observe automatic relocking. Replace follow-up on a new same-vehicle command, stop on errors/unload, and never retry the command or optimistically change lock state.
- Simplify consistent lock feedback in all 21 locales. Keep entity identities, migration history, the exact ninecli pin and minimum HA unchanged. No physical vehicle control was tested.

## 2.0.0b39

- Persist normalized monthly facts, scalar ride details, field provenance and precision in an account-scoped SQLite archive. Import the validated v1 statistics source once without modifying it; retain history beyond its old 500-ride cap. Current/adjacent-month memory projections and bounded range reads use the same archive.
- Add response-only `sync_history`: at most three missing-month queries per explicit batch, one durable job per account, atomic facts/checkpoints, restart continuation, cancellation and bounded failure cooldown. Reuse known months including partial lists, without pretending to have upstream pagination or complete history. No background full-history polling, detail downloads or controls.
- Restore minimal known vehicle profiles and historical queries when the first cloud refresh fails. Preserve authentication, ownership, live freshness and control restrictions; cached profiles do not grant live permission. Closed-month queries prefer local facts, and offline current observations expose their actual age.
- Add official local backup hooks that drain and freeze archive writes, including setup-in-progress actors, and thaw on completion/failure. Close the actor on account removal and clean only its known database/journal files after backup; unexpected files/links remain with a Repair. Distinguish capacity, I/O and incompatible-storage Repairs.
- Keep a 100 MiB per-account write budget without silently evicting old history. Full storage retains readable facts. Raw JSON, GPS tracks and speed samples stay in bounded runtime caches, outside SQLite, entity state and Recorder. Preserve meaningful entity identities and the exact ninecli/HA dependency boundaries.

## 2.0.0b38

- Add native vehicle and seat Lock entities while retaining the original buttons. Share strict status interpretation, explicit controls/allowlist/ownership policy and a same-physical-vehicle lease across accounts. Vehicle stop requires reviewed fresh stopped-and-P evidence; current ninecli data has none, so remote locking is refused. Seat locking is manual only.
- Send each lock command at most once; compare its target against up to three new single-attempt status reads within a ten-second absolute deadline. Keep accepted, confirmed, unobserved and uncertain outcomes distinct, show pending without optimistic state, respect cooldown and reclaim on cancel/unload. Broker admission, safety and cooldown rejection before the wire reports not sent without extra reads. Bell retains ordinary one-read reconciliation.
- Journal cross-domain conversion before replacing exact owned old lock binary/sensor rows. Retain UID strings and user choices, preserve old Recorder data and expose the old/new mapping; new Lock history starts separately. Preserve conflicts rather than guessing. Back up matching storage before upgrade/rollback and update automation IDs and on/off conditions.
- Add Lock names, action errors and safety status in all 21 shipped languages, plus icons. Keep the existing authenticated loopback, dependency pin, entity naming seeds and telemetry budgets. No real controls or production deployment.

## 2.0.0b37

- Schedule shared reads through a bounded account broker: one wire request per account, two across accounts, priority with vehicle fairness, independent read/control budgets and cancellation-safe single-flight. Preserve the authentication/native routing transaction lock; commands are never coalesced or replayed.
- Preserve receipt timestamps and revisions through executor parsing and cached normalization. Reject stale ownership/generation results before telemetry, ledger and lifecycle commits; merge groups independently. Serialize ledger candidates so concurrent vehicles/months cannot overwrite each other's records.
- Retry transient read failures at most once within the same request deadline. Honor bounded transport Retry-After metadata and a shared-transport recovery cooldown without extending it on rejected requests; maintain existing per-group backoff and last-known data. No extra request logging or raw/identity diagnostics.
- Keep retained historical statistics and Yesterday sensors readable when live cloud freshness/authentication fails. Explicit cloud refresh still requires valid ownership/authentication; removed vehicles and unloaded accounts cannot access local history. Cold-start offline recovery remains a later archive improvement.
- Create a new status request barrier after every command attempt. This prevents a pre-command request from substituting for reconciliation; target lock-state confirmation and stopped/P safety remain a separate phase. Existing entity identities, options and the exact ninecli pin are unchanged.

## 2.0.0b36

- Freeze canonical account/model/serial entity ID seeds in a private, versioned store. New accounts use business-identity-scoped unique IDs and devices, including the same vehicle visible to multiple accounts; existing meaningful unique IDs remain unchanged. Names and model changes do not rename entities.
- Rename only recognizable generated IDs through the public entity registry API, preserving registry identity, user settings and same-domain Recorder metadata. Preflight occupied targets; preserve custom or unverifiable IDs and ambiguous devices. Journal intent before mutation, stop on storage failure and recover interrupted migrations.
- Add local response-only get_entity_migration for per-vehicle old/new IDs and outcomes. Review YAML, templates and external dashboard references after upgrading; they are not automatically rewritten. Back up matching HA storage before upgrade/rollback. Lock platform changes remain a separate phase.

## 2.0.0b35

- Add account entry labels and reviewed username/region titles after explicit login. Preserve custom titles, isolated password/SMS sessions and offline migrations; optional display metadata failures do not prevent a validated login.
- Add emergency communication battery SOC (integer %) and main battery type (1 lithium / 2 lead acid) from maintainer-confirmed fields. Interpret ACC, seat lock, battery presence and service expiry on their existing sensor identities; unknown codes remain unrecognized. Clarify Apple Find My and cycle-support states.
- Move vehicle location and returned battery pack count into ordinary entity categories. Location display defaults on; preserve existing explicit off choices. This reuses status data, adds no location query and does not convert the unverified coordinate system.
- Preserve reported decimal scale for measured/ride values and distinguish derived precision. Retain existing entity identities and control behavior; cross-platform lock integration and safety/readback improvements follow separately.

## 2.0.0b34

- Add explicit import_statistics response Action for native Recorder day/month trends from the existing ledger. No cloud queries or automatic production imports. Import only closed, verified periods; preserve real zeros and gaps without distributing monthly totals or inventing hourly values.
- Use separate account/vehicle/grain/metric statistic IDs, bounded serialized imports and strict metadata checks. Merge existing period values and rebuild cumulative suffixes for corrections and repeat-safe imports; retain previous verified points when newer data is missing.
- Return copyable native statistics-graph configurations and source/skip/queue counts. Initially require HA time zone Asia/Shanghai for accurate business-day grouping; period queries remain available elsewhere. Update English/Chinese Action text and all shipped Action names; preserve curated translations during regeneration.

## 2.0.0b33

- Add device-scoped get_statistics response data for one to six months, with separate monthly server aggregates and daily projections. Include real source timestamps, revisions, coverage, field availability, period-end observation and scope-matched Wh/km. Missing days remain null; future chart padding is omitted.
- Read the persisted ledger without cloud requests by default. Explicit refresh shares the existing cache/queue and updates only the ledger, not current-month telemetry or ride events. Recheck account ownership after processing; no tracks or per-ride entities are introduced.
- Expose adjacent-month provenance and an explicit missing-adjacent-month reason for first-day ride attribution. Add localized Action names and a script response-variable example, validated in isolated HA. Recorder trend imports remain a separate H4 increment.

## 2.0.0b32

- Add visible Yesterday distance and Today/Yesterday ride count, duration and energy sensors from the bounded statistics ledger. Preserve real source timestamps, field availability and window completeness; missing reports are gaps, never fabricated zeros. Server daily distance remains separate from end-date ride attribution.
- Add native Wh/km sensors for this month and the last reported ride using matching distance/energy scopes. Retain meaningful existing IDs, user names, disabled choices and Recorder history; last-ride attributes distinguish reported/stabilizing/revised/local-policy completion.
- Retire five runtime-only manual-history placeholders. Query progress and historical scope remain in Action responses. Registry cleanup is limited to exact reviewed identities on this account's unambiguously owned vehicle; Recorder history is not deleted.
- Fetch the adjacent month only when daily consumers need the rollover window (the first two business days), with existing cache/rate budgets. A slower adjacent query cannot renew the current month's received timestamp. Update names/icons in all shipped languages.

## 2.0.0b31

- Persist bounded, versioned normalized travel statistics separately from raw data, Action continuations and event cursors. Current and explicitly queried historical months share replace/upsert records with actual source timestamps, revisions, backend version and list coverage.
- Retain known fields through partial same-ID corrections while recording which fields were actually present in the new report. Restore does not refresh telemetry or replay events; metadata eviction cannot imply complete rides.
- Limit each account ledger to 360 month records, 500 ride metadata records and 2 MiB. Never store raw responses, GPS trails, tokens or account names; malformed/future storage is preserved and pauses only this optional ledger with a Repair. Flush on unload and remove the ledger when its account entry is explicitly removed.
- Correct diagnostics integration version to match the release. Existing entities and history Action contracts remain unchanged; additional day statistics and visualization follow in the next phase.

## 2.0.0b30

- Require distinct successful travel samples with unchanged ride metrics over a ten-minute quiet window before emitting a completed event. Growing end reports and cache rereads cannot establish completion; this is a conservative local policy.
- Keep stable identity separate from mutable metrics: later corrections never replay a completed event. Conflicting duplicate IDs and non-finite metrics fail closed; observations remain bounded and are cleared on unload or ownership loss.
- Restore the original event display timestamp after an unavailable state using Home Assistant restore data, without triggering an event or synthesizing a timestamp for older stored data. Existing entity IDs and cursor storage remain compatible.

## 2.0.0b29

- Fix the rated battery parameter form failing with HTTP 500 after selecting a valid vehicle: use serializable native number selectors with V/Ah units, retaining strict finite/range validation.
- Verify the actual HTTP options flow, including renamed/same-name vehicles, foreign-account rejection and invalid parameters. Existing device selector IDs, parameter storage and entity IDs remain unchanged.

## 2.0.0b28

- Add a visible-by-default Today distance sensor from the validated monthly daily chart. It requires the current Asia/Shanghai business date and a fresh successful travel sample from that day; missing, inconsistent or yesterday-only data remains unknown.
- Notify local midnight changes without a cloud call. Today distance requests only the month group, not last-ride fallback/detail/history polling.
- Add a native distance unit/class, icon and names in all 21 shipped languages. Existing entity IDs and user-disabled choices remain unchanged; no cumulative statistics class is assumed.


## 2.0.0b27

- Add scope-matched Wh/km to ride, month and cross-month history Action responses. Server summary and indexed/returned ride statistics are separate, with explicit basis and coverage.
- Deduplicate identical returned ride IDs; conflicting or missing identity prevents misleading subset totals. Missing energy/distance and zero-distance intensity remain unknown.
- Preserve accumulated indexed statistics across history cursors; calculate weighted aggregate intensity from sums rather than averaging ride ratios. No new entities or cloud requests.


## 2.0.0b26

- Preserve known ride metrics, averages and tracks when a partial detail response omits, nulls or invalidates fields. Verified empty trail is distinguished from missing data.
- Add a scoped RideDetail domain result and per-field presence/source metadata to existing history Actions without changing schema 2 keys or entity identity.
- Reject cross-month/ID detail merges and revalidate combined timestamps/duration. Maximum speed remains separate from distance/duration average; unknown track units and coordinates remain unchanged.


## 2.0.0b25

- Preserve the measured installed ninecli version and trusted endpoint metadata through backend results into raw records; unknown metadata stays unknown.
- Add bounded, value-free schema-change diagnostics, entry-local anonymous unknown-field structure comparisons, and fixed raw rejection reasons.
- Add opaque raw references that expire on replacement, eviction, detail TTL, ownership removal and unload; keep existing byte/count budgets and entity identities.
- Separate local development material from the product repository; retain standalone public test inputs and user-facing documentation.
- Validation: 83 targeted offline tests, Ruff/format and mypy. No vehicle/cloud/control/production tests; full compatibility testing is deferred to the P1–P2 foundation milestone.

## 2.0.0b24

- Remove SOC-derived sample/daily/monthly/total energy and quality entities; retain optional rated specifications with one stable nominal-energy ID.
- Merge range display and remove redundant protocol/battery/lock metadata entities; preserve safe debug observations and meaningful IDs.
- Replace the model vehicle enum with an HA device selector and account/freshness validation.
- Read legacy V/Ah only; invalid optional parameter storage does not block telemetry or overwrite its file.
- Cache entity topology, remove model-driven polling/midnight writes, and provide 21-language entity/settings/action labels.
- Simplified Chinese and English are complete baselines; other locales use English fallback for some long help/errors.
- Upgrade removes reviewed obsolete identities; automations using retired entities require adjustment. Recorder data is not rewritten.

## 2.0.0b19–b23

- Completed current-field adaptation, month chart/coverage, model options/debug, SMS login and bounded cross-month history. See the [release-specific record](https://github.com/Wuty-zju/ha_ninebot/blob/9ba20bcadea1ea0500d9c080e60a48adc35e2387/docs/v2x-实施与验收记录.md).

## 2.0.0b18

- Validate vehicle identity before accepting the native routing-cache update; malformed profiles restore the previous cache.
- Use targeted regressions for small prereleases; keep routine lint/Hassfest/HACS and run the full pinned compatibility matrix manually for major updates.
- 20 targeted offline tests and type checks passed; no new cloud requests, vehicle actions or production changes.

## 2.0.0b17

- Distinguish partial native vehicle discovery from complete account lists; exit 0 alone cannot confirm vehicle removal.
- Preserve known native routing cache on failure, merge only verified native rows on partial success, and retain refreshed tokens.
- Track profile freshness per vehicle so another vehicle's success cannot renew missing ownership or enable its controls.
- Bound both CLI output pipes, finish cache I/O before releasing the operation, and add safe profile diagnostics without new entities or polling demand.

## 2.0.0b16

- Report failed state confirmation when a vehicle disappears after a command. A completed pre-command manual query cannot substitute for the new readback, and old task cleanup cannot replace a newer task.
- Reconcile status at most once after a non-authentication control error, preserving the uncertain command result without resending. Authentication failure, cancellation and unload stop additional I/O.
- Add a bounded, memory-only control-result diagnostic with up to 64 entries. Distinguish acceptance, errors and readback without retaining response bodies, identities, locations or exception text; no new entities.
- Align English and Chinese readback errors. Verification used offline tests.

## 2.0.0b15

- Separate local dispatch conditions from cloud permission decisions. Keep control enablement, vehicle allowlists, authentication, freshness, error and command-support checks; let the cloud authorize unknown permissions while rejecting explicit denials and ambiguity.
- Keep the four control buttons available when permission evidence is absent. Describe readiness as permission to send, without claiming cloud authorization or physical completion. Failed commands are not retried; status is still reconciled.
- Try each of the four commands once on one authorized vehicle. All returned HTTP 200, ok=true and empty data; readback succeeded without a change to the selected states, leaving physical effects unverified. Temporary sessions and processes were cleaned up.
- Add selected empty-success fixtures and classify 12 command-proxy fields separately from the 136 business paths. Remove fake-allowance test dependencies while retaining denial, queue-change and user-disable regressions.

## 2.0.0b14

- Require an explicitly returned status SN to match the requested vehicle. Invalid or mismatched identities cannot replace raw data, telemetry or success times; missing/null identity retains partial-failure and TTL behavior.
- Add full encrypted-control simulation with an instrumented temporary binary: four accepted commands and one refusal, leaving the original binary unchanged.
- Document the boundaries between the recon reference key/DeriveKey, opaque commands, native success and physical outcomes; add MIT test attribution and field usage.
- Pass 376 tests with 97.87% branch coverage, plus Ruff, formatting and mypy. Unknown-permission gating is unchanged in this version.

## 2.0.0b13

- Add an optional raw-data summary diagnostic with bounded cache counts and four integer metrics per vehicle. Exclude raw values, arbitrary field names and location; no extra cloud polling.
- Inventory 136 observed paths and 122 non-container fields across five business endpoints, recording usage, units, classification, sources and limitations.
- Document the unvalidated status SN, model-language fallback, CLI business-line cache and entity defaults against the implementation.
- Add recorded-field coverage, privacy, vehicle-isolation, TTL and native HA-state verification. Pass 369 tests with 97.81% branch coverage and static checks.

## 2.0.0b12

- Add remote start/stop buttons while retaining bell and seat-unlock identities; do not reintroduce a Lock platform in this version.
- Enable integration-disabled buttons only after explicit control and vehicle selection. Preserve user-disabled choices and existing authorization checks.
- Add a default-visible control-status diagnostic enum with four compact action-state attributes, complete English/Chinese translations and no extra cloud queries.
- Verify four REST control routes offline against the pinned native binary; distinguish REST control cache requirements from CLI/BMS routing.
- Pass 366 tests with 97.80% branch coverage, plus Ruff, formatting and mypy.

## 2.0.0b11

- Fix BMS no_cache failures caused by REST vehicle listing not creating the routing cache. Discover vehicles through native JSON, build the business-line cache, then start authenticated REST as needed.
- Share the serial lock, eight-item queue, 30-second timeout, 1 MiB output bound and child-process cleanup. Use explicit REST authentication evidence for unknown CLI failures without exposing stderr.
- Update cache-source diagnostics, bilingual documentation and native-routing regression coverage.
- Pass 353 tests with 97.77% branch coverage, plus static checks. Read-only BMS queries succeeded for two vehicles using isolated copies of existing sessions.

## 2.0.0b10

- Show standard/AI range, last-trip distance, duration, start/end, speeds and model images by default.
- After a successful first refresh, enable exact legacy identities previously disabled by the integration. Preserve user-disabled choices, names and history; GPS, controls, events, estimation and raw diagnostics remain separately configured.
- Include the newly visible entities in demand-based travel scheduling without detail polling. Diagnostics report only migration counts.
- Pass 339 offline tests with 97.84% branch coverage.

## 2.0.0b9 — 2026-10-04

- Remove reviewed obsolete registry identities after successful first refresh;
  stop recreating legacy unavailable sensor placeholders, the nonfunctional Lock
  platform and unused full-range model input. Keep real lock binary state and
  valid current/estimated sensor identities. This supersedes placeholder retention.
- Scope removal to exact known keys on exclusively owned vehicle devices; keep
  unrelated/shared/ambiguous/unknown identities and preserve data on setup failure.
- Remove experimental UI names, synchronize English/Chinese translations and add
  function-specific button, range, trip, diagnostic and model-input icons.
- Export only a cleanup count in diagnostics; no SQL edits or production changes.
  Hardware dispatch remains unchanged pending the next control stage.

## 2.0.0b8 — 2026-10-04

- Keep HA image cache and timestamp until the normalized model-image URL changes.
  Review the public HTTPS origin, remove the observed opaque signature, verify TLS,
  reject redirects and avoid URL/exception-text logs. Unknown origins are unavailable.
- Use native GPS tracker exports and verify Zones plus coordinate opt-out through
  actual HA entity tests; preserve IDs and do not transform unverified coordinates.
- Poll groups from typed per-vehicle entity contexts and internal estimator/event
  dependencies. Preserve bootstrap, bounded BMS discovery, group backoff/freshness,
  profile discovery, manual refresh and on-demand historical actions.
- Document the isolated vehicles query and one anonymous unsigned image HEAD;
  preserve only a selected synthetic image fixture and non-sensitive source evidence.
- Resolve HA's documented validation-engine alias centrally, preserving old HA
  and modern Probatio schema behavior without a new dependency.
- Add the pinned HA 2026.10.0b0 beta to minimum/stable CI. No dependency/minimum-HA,
  entity ID, translation key or storage schema change; no production HA writes or
  real vehicle controls. Battery physical identity/permissions/CRS remain unverified.

## 2.0.0b7 — 2026-10-04

- Share one control policy between availability, pre/post-queue execution checks
  and privacy-safe diagnostics. Require explicit consent and verified evidence.
- Report support/permission separately, fixed blocking reasons, and backend
  endpoint support without exposing identifiers or free-form evidence labels.
- Reject duplicate capabilities, unknown actions, missing/blank evidence and
  unsupported backend controls. Current raw permissions remain unverified and
  fail closed; engine commands still do not implement lock/unlock.
- Clarify English/Chinese options and document the permission evidence contract.
  No real control tests, new cloud queries, entity identity or storage changes.

## 2.0.0b6 — 2026-10-04

- Keep legacy vehicle battery measurements unknown with multiple reported packs;
  retain their IDs and current sole-pack semantics after replacement.
- Match pack measurements only to explicitly identified rows, independent of
  ordering; separate real serials from anonymous slot placeholders and reject
  conflicting aliases instead of silently attaching another pack history.
- Use a typed, order-independent SOC observation signature. Upgrade matching old
  signatures with a fresh baseline, preserving model generation and totals.
- Add privacy-safe battery grouping diagnostics and centralized Child Device
  registry capability detection. Physical identity/composition remain unverified;
  no battery device migration, dependency upgrade or additional cloud requests.
- Document all observed BMS fields and the evidence required before child/physical
  device registration. Test transitions, registry continuity and compatibility.

## 2.0.0b5 — 2026-10-04

- Add a disabled-by-default Ride EventEntity for verified cloud travel end
  reports, with small translated attributes and no GPS/track/sample/raw data.
- Require confirmed travel ID provenance, past start/end and consistent positive
  duration. Startup/re-enable establish a baseline without historical replay.
- Persist bounded, per-entry hashed vehicle/ride cursors. Compare sets across
  reordering/month changes, suppress duplicates and old/ambiguous reports.
- Preflight the actual cursor envelope and verify on-disk acknowledgement after
  HA Store writes, before emission. Suspend events with a translated Repair on
  unsupported/corrupt storage or failed acknowledgement; other queries remain.
- Add isolated tests using the real atomic writer in disposable HA directories,
  including cancellation, silent write failure and native EventEntity restore.

Best-effort polling does not guarantee all rides. The 30-minute late window and
24-hour gap threshold are local policies, not measured vendor guarantees.
Crash/cancellation between persistence and emission can lose a notification.
No production HA writes, new cloud queries, real controls or identity changes.
HA minimum and ninecli pin remain unchanged.

## 2.0.0b4 — 2026-10-04

- Add device-scoped `get_trips` and `get_trip_detail` response-only actions,
  registered independently of loaded entries. No entity or control is required.
- Share bounded month/detail memory caches with polling; reuse newer action
  results without extending their actual success timestamps. Queries do not
  directly update current-month state or ride-event baselines.
- Validate account/device ownership, fresh vehicle presence and unique
  ride-to-detail association. Reject child components and ambiguous devices.
  Registry capability detection is centralized for old and new HA APIs.
- Limit detail fanout to five, page size to 100 and track points to 2000.
  Default responses omit GPS; explicit tracks require coordinates opt-in.
  Return normalized data only, with unknown cloud completeness and raw units.
- Add service selectors, English/Chinese descriptions, icons and automation
  examples. Reject control characters in ride IDs before normalization.

No production HA changes, new cloud requests or real controls in this phase.
Minimum HA 2026.1.0 and ninecli==0.1.7 remain unchanged. Location responses may
persist in automation traces; response data is not a privacy-free storage path.

## 2.0.0b3 — 2026-10-04

- Add five disabled-by-default last-ride sensors: duration (seconds), UTC start/end
  timestamps, server maximum speed and distance/duration average speed (km/h).
- Require known end-time ordering for new values; ambiguous/future end times stay
  unknown. Average speed is unknown if the reported duration conflicts with the
  observed time span. Legacy last-distance/raw-energy identities are unchanged.
- Add English/Chinese entity translations and icon translations. No cumulative
  statistics classes, track/state attributes, detail polling or control expansion.

Speed/distance use ninecli 0.1.7 display contracts; direct App UI cross-check is
pending. All five sensors are optional and retain independent new identities.
Minimum HA and exact dependency pin remain unchanged; no production HA changes.

## 2.0.0b2 — 2026-10-04

- Introduce a typed NinebotBackend contract and production NinecliBackend around
  the existing authenticated client; add the read-only travel-detail route.
- Add immutable Ride/SpeedSample/RideTrackPoint models and explicit ninecli 0.1.7
  parsing contracts. Overall average remains distance/duration; server maximum
  speed is not replaced by a sample mean/max or the unverified avg_speed field.
- Select timestamped last rides by time rather than server row order. Preserve
  the legacy last-returned snapshot if older payloads have no valid timestamps.
- Parse semicolon-separated trail rows on demand with bounds, truncation and
  invalid-point reporting. Preserve lon, lat and the third/fourth raw values;
  the fourth value is not a verified point-to-point distance. Point sample units
  and coordinate reference remain unknown, without conversion or invented times.
- Add sanitized nonempty-month and detail recorded fixtures. Real IDs, schedules
  and GPS were substituted; real duration/time relationships were checked before
  sanitizing. The cloud returned 20 rows while times reported 128: month
  completeness is not assumed and no hidden history scan was added.

No new entities/actions yet: these models support subsequent phases. No real
controls or production HA changes. Dependency and minimum HA are unchanged.

## 2.0.0b1 — 2026-10-04

- Add seven replayable sanitized historical business payloads with explicit
  provenance and synthetic location/identity substitutions. Nonempty trips and
  trip-detail fixtures remain unverified.
- Preserve decrypted business responses in a private memory-only RawStore with
  an 8 MiB retained-data budget, 128-record cap, eight-detail LRU/15-minute TTL,
  structural limits and unload cleanup. Secrets/personal profile fields are removed.
- Diagnostics include approved schema paths/types/counts, runtime versions and
  control gate outcomes; arbitrary field names, values and coordinates are excluded.
- Controls now require opt-in, allowlist, fresh successful observations and proven
  support/permission/semantics. Current opaque/null permission data fails closed.
- Preserve the existing Lock identity and observed state; lock/unlock requests
  return a translated error rather than assuming engine start/stop equivalence.

Behavior change: current production permission contracts are unverified, so bell,
seat-trunk and engine controls are unavailable even when options are enabled.
Read-only refresh is unaffected. No production HA changes or real controls were
performed. Dependency remains ninecli==0.1.7 and minimum HA remains 2026.1.0.

## 2.0.0b0 — 2026-10-03

Beta release: replaces the old OpenClaw query backend with pinned ninecli 0.1.7
through a managed, authenticated loopback child. Passwords are sent in request
bodies and are not retained in ConfigEntry or command-line arguments.

- Vehicle SOC, precise range, charging/power/lock state, BMS voltage/temperature,
  current-month distance, optional cloud ranges, location, image and diagnostics.
- Per-vehicle/group freshness, bounded serial requests, forced vehicle refresh,
  partial-failure isolation, local expiry/month notifications and process cleanup.
- Isolated session validation, same-account reauth/reconfigure, recoverable
  commits, rollback protection and Repairs for identity/storage/recovery issues.
- Conservative migration of both v1 layouts, preserving existing entity identities,
  names, disabled settings and history; no recorder SQL changes.
- Optional versioned SOC energy estimates with explicit nominal parameters and
  new entity identities. Old estimated counters are not reused as new measurements.

Breaking changes and limits: missing GSM/address/report-time and old estimate
sources remain legacy values; raw lock diagnostics keep 0=locked/1=unlocked.
Unsupported BMS cycles are unknown. `ec`/`charging_power` have unverified units
and remain optional unitless diagnostics. Coordinates and ride ordering/pagination
are unverified. Experimental controls are off by default, individually opt-in and
only mock-tested; they never retry automatically.

Requires HA 2026.1.0+ and a supported 64-bit ninecli wheel; ARMv7 is unsupported.
HA 2026.1.0/Python 3.13 and HA 2026.9.4/Python 3.14 are the test matrix.
Existing-session queries were verified; real new-password login/refresh recovery,
all hardware controls and other published platforms remain unverified.
Complete Go source/build modifications/reproducible builds are unavailable.

Before upgrading, back up HA configuration/storage/database and the old integration.
Code-only rollback cannot reverse a ConfigEntry schema upgrade: restore the matching
pre-upgrade HA backup and integration version. See the bilingual README,
[entity matrix](https://github.com/Wuty-zju/ha_ninebot/blob/9ba20bcadea1ea0500d9c080e60a48adc35e2387/docs/2.0-实体迁移矩阵.md) and [audit](https://github.com/Wuty-zju/ha_ninebot/blob/9ba20bcadea1ea0500d9c080e60a48adc35e2387/docs/2.0-预发布验收.md).

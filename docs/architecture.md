# Architecture and data contracts

[Documentation](README.md) · [Development](development.md) · [History behavior](history.md)

This guide covers the 2.6 series. For the previous stable release, see the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/architecture.md).

The runtime lives in `custom_components/ninebot`. Trace a reported value from the account's cloud session through normalization to a current entity or the private archive. Trace a query in the opposite direction, starting with the HA user's context and selected vehicle.

| If you are investigating | Start here |
|---|---|
| Sign-in, discovery, group polling or a command | [Accounts and lifecycle](#accounts-and-lifecycle) · [Realtime scheduling](#realtime-scheduling-and-controls) |
| Source fields, missing values or physical units | [Normalized models](#raw-evidence-and-normalized-models) |
| Missing months, damaged records or a transfer | [Historical acquisition](#historical-acquisition) · [Archive lifecycle](#account-archive-lifecycle-and-portability) |
| Archive playback, authorization or model evidence | [Local queries and frontend](#local-query-and-frontend-contracts) · [Assistant boundary](#optional-assistant-boundary) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/overview-en-dark.svg">
  <img src="assets/architecture/overview-en.svg" alt="Account-isolated realtime and historical data flow" width="960">
</picture>

The diagram follows polled vehicle data and local archive updates. The frontend subscription carries archive-change metadata. See [user options](guide.md#options) for intervals and budgets.

## Accounts and lifecycle

`config_flow.py` and `session.py` isolate candidate sessions, validate identity and only then commit the account. Public setup uses a password; the SMS implementation remains dormant pending delivery verification. Current HA chains into account options after creation; older HA selects features after authentication and before the candidate is committed. Reauth/reconfigure keep the established business identity. Each ConfigEntry owns a coordinator, private token/config directory, archive actor and unload lifecycle. Different accounts do not share credentials or historical ownership.

`client.py` manages a local loopback child with a random Bearer token. Passwords go in the local HTTP request body, not process arguments or ConfigEntry. Arbitrary upstream host overrides are not exposed. Tokens/config files remain local secrets; same-user and privileged host processes are inside the trust boundary. Unload cancels tasks/subscriptions/readback and drains/closes the account resources. Client closure interrupts the current child, then waits for the serialized operation and reaps any child whose creation completed during shutdown. Concurrent close callers share that cleanup; cancellation does not release session resources early. Late startup, decoded-response and discovery results are rejected after closure.

### Session renewal

`passport.py` schedules renewal from the absolute expiry. A normal account request checks the selected lead time of 10 days, 8 days (default) or 7 days plus one minute. The shortest lead keeps reads clear of the pinned client's seven-day refresh window. For short grants with a known save time, at least half the usable interval before that boundary passes before another scheduled renewal. No periodic worker is needed.

The account options listener acts on an increase in the saved request revision. An unchanged form can request a single renewal. Setup treats the stored revision as its baseline. Cancelling setup, restarting or reloading alone cannot replay a request. A settings change that needs a reload uses the replacement client after checking account and session ownership. Manual requests share the account lock and retry delay and reuse a successful rotation for one minute.

Renewal stops the managed child under the client lock. The adapter follows the [Passport field correction](https://github.com/kxn/ninebot-recon/commit/d0c481901c501ff26a7e70697e3f51fa81647860) for the fixed Beijing endpoint. Explicitly different regions retain their existing routing. Login candidates never rotate an established session.

The client checks the owner, returned identity fields and expiry, then replaces the private token file only if the original session is still current. A cancelled caller waits for any started rotation to finish. A native history 401 or explicit proxy token expiry can recover one eligible read. Commands never replay.

`renewal_history.py` keeps two records per config entry in a private, atomically written Home Assistant Store. The account lock covers the credential replacement and the outcome record. Each source keeps its last attempt, result, last success and expiry before and after a successful rotation. A storage failure leaves the session usable. Removing the account clears this metadata independently of ride retention.

Options and [downloadable diagnostics](https://developers.home-assistant.io/docs/core/integration/diagnostics/) share the same local snapshot. The live schedule uses the observed expiry, short-grant guard, deferred checks and retry delay. An unloaded entry can report past attempts only. A new login, a reused success and a blocked retry do not count as rotations. The snapshot excludes credential values, account identifiers, response bodies and free-form errors.

Temporary failures share an account retry delay. Before the seven-day guard, ordinary reads can continue on a still-valid session after a timeout or service failure. Rate limits, rejected credentials and commands never use that fallback. An early 90002 defers automatic renewal by up to one day within the safety boundary. The active client keeps this lower bound across profile changes. A replacement grant clears it. The separate server retry delay applies to manual requests too. A direct Passport 401, code 90016, missing renewal credential or two consecutive direct 90002 responses when renewal is required trigger Home Assistant reauthentication. A proxy 502 alone does not. [User steps](guide.md#session-renewal)

### Protocol adapter

`backend.py` defines `NinebotBackend` and `BackendResult` with endpoint, source version, request/receipt timing and revision. `NinecliBackend` uses the precisely pinned managed serve client for ongoing live queries. Vehicle business-route initialization has a controlled native CLI exception. Explicit historical month/page reads use the reviewed encrypted `native_history.py` adapter with the existing account session. The same client serializes native token/cache writes. SOC, ACC and vehicle position share one status response. Pack voltage, temperature and measured charging power share one battery response. Dashboards and Assist can read those observations from the coordinator. [Published command and endpoint list](https://pypi.org/project/ninecli/0.1.7/)

For a vehicle with an unambiguous `motor` discovery-cache entry, monthly trip reads use page one of the encrypted adapter with the motor business header. The read is bound to the ConfigEntry's expected business UID and has its own source version. The serve path handles ebike and unclassified monthly reads. From the 2.3.1 preview, an individual detail for a confirmed motor vehicle on the pinned 0.1.7 backend also uses the account-bound native route, for both an explicit request and a background save. Other details use serve. Long-running archive page chains retain their original request contract. [Version and change](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.1)

The pinned 0.1.7 REST proxy sends controls to the ebike gateway even for a cached motor vehicle; the native CLI honors that cache entry. From 2.1.26, an unambiguous `motor` entry selects one managed native control command before dispatch. It shares the existing lock, session directory, deadline, output bounds and child cleanup; the REST child is stopped before the native writer and restarts on the next live query. Other controls retain the existing REST route. This narrow control exception neither changes telemetry transport nor retries a failed command through a second route. No upstream host is configurable by the user.

## Realtime scheduling and controls

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/controls-en-dark.svg">
  <img src="assets/architecture/controls-en.svg" width="960" alt="One command followed by bounded per-vehicle status readback">
</picture>

`coordinator.py`, `demand.py` and `query_broker.py` track per-vehicle/per-group demand, freshness, partial failures and backoff. Identical in-flight reads share their result/error without renewing source receipt times. A discovery result retains the completeness flag captured with its own payload, including during metadata lookup. A closed broker rejects a receipt that is still waiting for final consumer authorization. Status has bounded priority; background work and other vehicles receive turns. An account has one wire transaction; the shared gate allows two across accounts. Admission is bounded (12 reads + 4 commands, 64 readers overall, 32 on one shared read).

Transient GET transport failures can retry once within the same deadline. Authentication/schema errors and controls do not replay. Actual Retry-After metadata and existing group backoff apply. One cancelled reader does not cancel other consumers; abandoned work is reclaimed. Ownership/generation/request barriers prevent late/pre-command responses overwriting current state or confirming a command.

After repeated connection failures on one vehicle with an unknown cause, the broker can spend one due status read on another vehicle. The probe makes a single attempt under the existing account lock. A success restores that vehicle’s regular status cadence during the original cooldown. A failed or cancelled probe consumes the opportunity. Rate limits, explicit local service failures and failures across vehicles apply to the whole account. An in-flight history read releases its slot on completion or timeout.

Controls require enablement, a vehicle allowlist and fresh ownership/status. New accounts enable controls for their sign-in-verified vehicles; existing choices and later vehicle additions are not overwritten. Known denials/ambiguity block dispatch; unknown permission remains unknown and cloud authorization decides. Vehicle/cloud enforces motion/P policy; HA does not infer it from ACC/power. Locks/buttons serialize command transmission for the same physical vehicle across accounts; newer commands can replace older confirmation observers. Accepted command, observed cloud target and physical success remain distinct. See [confirmation behavior](guide.md#controls-and-confirmation). The seat Lock presentation holds a verified unlock for five seconds; raw latch observations, confirmation and status events remain independent. Lid position is not inferred from the latch.

`daily_sync.py` repairs only incomplete current-month normalized ride indexes for enabled daily consumers when the detail-preservation worker is off. It shares the durable hourly budget and existing read broker, processes one page per update and does not fetch details or persist raw GPS. Complete indexes are reused and metric reconciliation remains separate from upstream coverage claims.

Shanghai day changes invalidate only a successful previous-day travel scheduling interval, never failure backoff or Retry-After. The midnight callback and post-platform setup use the normal coordinator request debouncer. The archive exposes an atomic memory-only current/previous-month projection and notifies daily/monthly/latest entities after writes. Entity presentation can use verified same-period cached facts with original receipts; `get_statistics` and Recorder export retain stricter closing-observation requirements. Cache continuity cannot create a new-day zero, transfer another period's totals or renew live freshness.

## Raw evidence and normalized models

`raw.py` retains bounded source records; adapters normalize reviewed fields into `models.py` and `ride_models.py`. Unknown safe business fields can remain in private evidence for future parsing. Missing/null/invalid/zero are distinct, and list/detail observations preserve provenance. Re-reading a cached record never advances its receipt age.

| Value | Established contract |
|---|---|
| precise / estimated / AI range | Separate raw fields; no cross-field fallback. |
| `ec` | Wh, maintainer-confirmed; not wall charging consumption. |
| `charging_power` | W, maintainer-confirmed. |
| health score | Score, not SOH; presentation of 0 as unsupported is a maintainer rule. |
| `battery_main.electricity` | Emergency communication battery SOC; main propulsion SOC stays separate. |
| ride maximum speed | Reviewed server maximum, separate from overall distance/duration average. |
| `used_electricity` | Raw usage with unverified unit; do not silently assign Wh or %. |
| point speed/delta/CRS/timestamps | Unverified unless that specific shape is evidenced; no automatic scaling, time inference or coordinate conversion. |

The [field disposition matrix](../tests/fixtures/field_inventory/current-field-usage.json) records its source commit and development channel. It maps observed paths to current models and HA representations; historical source snapshots remain unchanged. Reconcile this matrix when changing field units, entity presentation or control observation timing.

Read [fixture provenance](../tests/fixtures/ninecli/0.1.7/metadata.json) before promoting a candidate alias or unit. Recorded/synthetic/maintainer-confirmed evidence are different. Reference parsers without a clear license are behavior/schema leads, not copyable implementation.

## Historical acquisition

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/history-en-dark.svg">
  <img src="assets/architecture/history-en.svg" alt="Month discovery, incremental details, transactional storage and local consumption" width="960">
</picture>

First discovery, current-month reads, repair, preservation and local auditing share a resumable scheduler. `bootstrap.py`, `history_plan.py`, `incremental_runs.py`, `gap_recovery.py`, `preservation.py` and `history_store.py` persist checkpoints, page membership, budgets and retry state. Receipts preserve the original observation time even when a later run reuses the page.

| Observation | Acquisition decision |
|---|---|
| Repeated page, unexpected empty page, invalid schema or conflicting totals | Keep the discovered rows and mark the list incomplete. A verified empty result requires evidence of zero rides. |
| An older month with complete matching page evidence | Check account, vehicle, contract, age and page membership before advancing discovery locally. The first-discovery shortcut excludes the current and previous month. |
| A completed month needs reconciliation | Reuse a matching verified page within the accepted day. Regular polling can reuse a verified empty previous month observed after the first week of the new month. Keep polling the current month. |
| A detail arrives after an interruption | Commit the detail and its checkpoint together. Keep the richer geometry separately when a newer receipt contains only endpoints. |
| A list changes | A partial result preserves earlier rows. A complete replacement may remove a ride from the current selection while retaining the evidence. |

Current sample freshness, per-metric statistical completeness, page enumeration, root discovery, saved-detail coverage and payload/reference integrity have separate meanings. `last_success` is accepted progress; `last_completed` is task completion. Neither is a universal cloud snapshot certificate.

## Storage and integrity

Daily sensors share a bounded immutable projection per vehicle and date. A vehicle update invalidates only that vehicle’s cached views; business-day rollover and receipt/freshness boundaries also invalidate the relevant view; distance, energy, duration, completeness and source metadata use the same calculation. Archive validation restores each month once while retaining all ownership, schema and payload checks.

`RideArchive` is a per-account SQLite actor with serialized off-loop work, parameterized bounded reads and transactional updates. It holds normalized month/ride facts, membership, compressed/redacted business originals, task state, evidence receipts and private quarantine. Full track arrays stay in the archive. An explicit native aggregate import writes selected day/month totals to Recorder statistics. Ordinary scalar entity states follow HA Recorder configuration.

The quota defaults to 100 MiB (options 32–2048 MiB/account); it is a write budget, not an automatic expiry policy. Capacity errors retain data and suspend writes. Unreadable/unsupported structural state is preserved with Repair. Supported reads can tolerate independently damaged detail roles without granting a write or deleting evidence. Backup hooks pause/drain writes and fence new setup writers; account removal retains history by default; explicit opt-out cleans recognized owned files, deferring when backup is active.

Schema migrations validate old structure/ownership, make an exclusive recovery copy and commit atomically. Scope/checker changes invalidate outdated certificates rather than rewriting their historical meaning. The current schema includes object receipts/quarantine; their presence is not a claim that every reference or normalized metric is correct.

Verification uses bounded compressed/decoded-byte admission, per-object work and cooperative yields. Matching identity/hash/source/checker receipts avoid unnecessary decoding; periodic deep work still checks stable objects. External file edits or future corruption cannot be detected without reading. Oversized payloads are metadata-visible but not blindly decoded; missing bytes are not reported as a copied quarantine snapshot.

Local reconstruction has durable jobs/recovery points, captured search bounds and exact source/digest checks. It can fix supported scalar/quality/reference defects or restore exact bytes from managed copies, preserving newer trustworthy scalars and independent geometry roles. It cannot infer missing data, bypass identity conflicts, certify all cloud history or treat a recovery copy as automatically valid. Pending/partially repaired/with-gaps/blocked results and unresolved Repairs remain explicit. The [history guide](history.md#verification-and-recovery) lists operations and rollback cautions.

## Local query and frontend contracts

Timeline, calendar, recorded pages and the latest local ride share a membership query. Current memberships are eligible immediately. The archive reads the completeness flag only for months with an older membership, using the same JSON decoder as the import path. An incomplete list can retain a ride that dropped off its latest page. A complete replacement can retire it. The existing account and month indexes serve both reads.

| Boundary | Owner and contract |
|---|---|
| Local list and detail | `recorded_actions.py` and `archive_browse.py` serve bounded, authorized pages and track chunks. Existing ascending callers keep the account revision fence. Descending cursors are vehicle-catalog scoped and single-use after a successful read. `geometry_version` binds the selected source, parser shape and integrity roles. These versions fence managed updates across reads. |
| [Track review](history.md#saved-track-review) | `ninebot.review_track_window` checks one vehicle’s local archive across pages. It returns the first page and a separate summary. One restart is allowed on a changed snapshot. If the review cannot finish, an invalidated cursor is withheld and the missing total stays unknown. Only a complete review reports the missing total or updates optional reminders. Assistant queries share the read path and cannot send notifications. |
| [Charging session](guide.md#charge-session) | `ninebot.get_charge_report` uses the latest start and stop observed under continuous vehicle ownership since setup. When the user confirms a dedicated plug, the action reads one cumulative sensor through Recorder and rechecks access, ownership and session identity before returning. The dashboard card reads the template sensor, so opening it never repeats the history query. |
| [Data diagnosis](assistant.md#data-diagnosis) | The Assistant checks successful observations separately for vehicle status, battery and profile. A later attempt leaves the last successful observation intact. A statistic uses its own business period and coverage. Sync timing comes from a separate read grant and describes the local scheduler. |
| Household reports | `household_month.py` resolves a closed Shanghai month. Energy and distance need a common basis for weighted Wh/km. Report the contributing vehicles when a total is incomplete. |
| Offline ride copies | `history_websocket.py` rechecks access to all selected vehicles before returning local data. `portable_rides.py` bounds route samples. `ride-selection-export.js` consumes precise-track consent on submission and discards results from an obsolete selection. |
| Change notification | `history_websocket.py` sends metadata for one to five device IDs after checking read permission and ownership. It allows eight subscriptions per connection and 64 active or pending total. Commit bursts coalesce. Route geometry stays in Action responses. |
| Client state | The card owns selection, focus and the sample index. Numbered markers and list controls share that state. In-flight detail reads can share one promise. Session or permission loss clears GPS and invalidates late results. |
| Renderer | On newer HA frontends, one native map stays mounted while `ha-map.paths` changes and the location interface moves the replay cursor. Older frontends use the bundled Leaflet display without tiles. Check the Canvas redraw hook in `route-renderer.js` when upgrading Leaflet. |

The card and sidebar share HA’s map component. Saved route chunks provide geometry and relative sample colors. The map’s clock reads actual tracker updates from Recorder for each authorized vehicle. It distinguishes an observed moment, a cursor between repeated reports of the same location, a recent earlier observation and a gap. Dragging the clock uses the already loaded window.

`ride_selection.async_read_selection` groups one to five ordered ride references by account. Each archive worker opens one read transaction, checks month membership and returns summaries to their original slots. A correction cannot split that account’s total across two revisions. Different accounts have independent snapshots. Callers recheck ownership and access before returning a result. Exact routes have a separate permission and read path.

Both the focused ride and the selected total use the selected summaries. Keep distance, recorded duration and Wh separate, compute weighted ratios from matching sums and preserve valid zero inputs. Incomplete inputs carry per-metric coverage and no aggregate value. **Keep current ride** drops other selections while keeping the current sample position, playback and map view. [Replay and comparison behavior](history.md#replay-saved-routes)

The [archive panel](history.md#local-archive-replay) obtains authorized HA device IDs from `ninebot/history/vehicles`. A track-authorized subscription guards the displayed account while existing recorded-list and local-detail Actions supply archive pages and geometry. Both the card and panel share selection, playback and whole-ride statistics.

## Diagnostics and Repairs

Diagnostics export allowlisted version/platform, schema shape/availability, fixed error kinds, freshness and progress metadata. No password/token/account/serial/precise location/trail or arbitrary unknown key/value is exported. Debug projections are bounded runtime views, not permission to publish raw evidence.

Repairs cover actionable identity/migration/storage/schema conditions. A temporary network timeout is a retry/backoff concern, not a reason to generate repetitive Repair issues. Successful reading of one healthy role does not erase an unresolved corruption report. Preserve evidence instead of silently deleting/reinitializing it.

## Dependencies and attribution

- Runtime protocol client: **`ninecli==0.1.7`**, fixed in [manifest.json](../custom_components/ninebot/manifest.json). HA installs the declared dependency; users do not manually install an unrelated daemon. Never change this to an unreviewed `>=`/latest range.
- Its [PyPI metadata](https://pypi.org/project/ninecli/0.1.7/) declares MIT. The audited wheel did not include standalone license text or complete Go source; source availability, reproducible builds and transitive Go licensing remain audit limitations. The integration's MIT license does not relicense the dependency/vendor APIs.
- Reviewed native history crypto/API behavior derives from MIT [kxn/ninebot-recon](https://github.com/kxn/ninebot-recon). Runtime attribution/source pins are packaged in [licenses/SOURCES.json](../custom_components/ninebot/licenses/SOURCES.json) and [MIT notice](../custom_components/ninebot/licenses/ninebot-recon-MIT.txt). Test conformance attribution is in [tests/ninebot_recon_license.txt](../tests/ninebot_recon_license.txt).
- Leaflet 1.9.4 is bundled under its [BSD-2-Clause license](../custom_components/ninebot/frontend/vendor/leaflet/LICENSE). The native basemap uses [Home Assistant Map Tiles](https://www.home-assistant.io/integrations/map_tiles/).
- Ninebot/Segway trademarks and vehicle images belong to their owners. This independent project is not affiliated with or supported by them. See [NOTICE](../NOTICE) and [LICENSE](../LICENSE).

Future backends should preserve these field, ownership, scheduling and lifecycle contracts. Reference applications supply protocol evidence, with attribution and license review before reuse.

实时状态、历史采集、本地档案和 HA 展示分层维护。各账号独立管理权限、预算和数据生命周期。字段解释、覆盖范围与完整性均以各自来源为准。底图使用 HA 地图服务，旧版前端由本地组件绘制轨迹。


## Connection recovery and retained availability

An empty or smaller vehicle list is uncertain discovery, not conclusive proof that a known vehicle was unbound. Keep the last verified native routing entries and account-local archive; missing vehicles retain their original profile receipt and controls remain blocked until positively verified again. Previously verified read-only status polling is bounded by the existing profile validity window. Repeated omissions do not renew that window or prove revocation. Authentication invalidation and explicit lifecycle/ownership fences remain authoritative.

Discovery errors use short, bounded backoff instead of the normal one-hour discovery interval. A single bounded dispatcher wakes status, battery, travel and discovery independently. In-progress groups share work; slow normalization or archive writes do not hold the timer. Monotonic deadlines and retry waits are separate from UTC receipts, observation validity, query-cache ages and the ten-minute ride-completion window. It shares existing in-flight work, the account transaction lock and the global broker: no second service, credential owner or unlimited parallel requests. Successful status commits notify entities immediately. Polls use request-start-based targets; missed periods are coalesced rather than replayed.

`polling_policy.py` owns the five immutable profiles, Balanced initialization and separate validity/cache/quiet-window rules. `RuntimeData` snapshots applied options/data; identical saves do no work, polling-only saves retarget the existing coordinator, and authentication or feature changes keep their reload boundary. Native explicit refreshes finish due observations; periodic rounds use bounded admission.

`polling_activity.py` derives finite windows from newer committed status receipts. Charging and ACC signals affect only the vehicle that reported them; repeated/cached receipts cannot extend leases. Stops schedule a bounded current-month reconciliation, preserving the ten-minute completion rule. A periodic token budget provides local account/global admission; the running coordinator delegates due work to the same dispatcher. Bootstrap, explicit queries and control reconciliation retain their separate guarded paths.

The broker reserves admission for real-time reads, honors Retry-After and bounds connection-recovery cooldown. Background history pauses for uncertain vehicles or a shared transport cooldown; positively verified vehicles in a partial result can continue from existing checkpoints. Active native authentication/cache writes are never preempted to meet a polling deadline. Local process recovery and bounded GET retries remain in the authenticated loopback client; control POSTs are never replayed.

Diagnostics include uncertain-discovery counts, next retry, configured status interval, observed request intervals, missed deadlines and response age. Receipt time is not a verified vehicle report timestamp. A configured interval is a scheduling target, not a cloud availability guarantee: upstream outage, rate limits, fleet size and an already active slow request can delay fresh responses. Same-period verified history remains usable; expired instantaneous lock, location or battery readings do not become fresh through cache restoration.

简体中文：空／缺车发现进入待复核，保留路由和本地历史，不刷新缺失车辆的归属有效期；控制待再次核验。独立有界状态定时器共享现有Broker与认证锁，成功立即更新；历史任务在发现／连接异常时让路并按断点恢复。服务端限流与在途事务仍受保护，轮询周期是目标而非云端成功保证；诊断显示实际间隔、响应年龄与下次重试。

## Account archive lifecycle and portability

`account_archive.py` binds `.storage/ninebot/accounts/<SHA256 business UID>/rides.sqlite3` to a verified account, independently of ConfigEntry lifetime. Setup validates the authenticated UID first, then merges matching legacy entry archives on isolated copies and removes their managed files after validated consolidation. A failed migration retains its inputs; it never initializes over an unreadable archive. Entity IDs and Recorder storage are separate from this lifecycle.

When the ride calendar is enabled, `calendar.py` resolves the original entry ID once on the account’s SQLite worker. A writable archive without a binding records the active entry so existing event UIDs stay valid. A stored binding takes precedence on subsequent setups, including read-only access. The event digest still includes the vehicle and ride ID. Browsing performs no identity writes. Local recovery copies preserve the binding, portable exports omit it, and merges keep the destination’s identity. Recorder series cannot establish which calendar a user subscribed to.

`archive_transfer.py` uses SQLite’s backup API on the existing SQL actor. Versioned ZIP manifests identify each account snapshot and its immutable historical evidence by SHA256. Vehicle exports filter every scoped table and remove unselected payloads/job metadata, then VACUUM the private snapshot. Uploads reject extra/duplicate members, traversal, symlinks, oversized content, executable SQLite objects, foreign owners, invalid references and corrupt raw payloads. Schema SQL from an upload is never executed in the destination.

Read-only source setup owns its SQLite connection until validation succeeds. Setup failures close it before propagating the error; successful callers close the returned connection after use.

Imports replay reviewed vehicle/month/ride/membership/detail facts in a single account transaction. Newer month receipts win, historical membership is retained, and latest raw detail versus best geometry are selected independently. Imported profiles do not grant live ownership. Distinct page/month/detail originals are content-deduplicated in `archive_evidence` inside the canonical account database and included in subset exports; existing account checkpoints survive, and audit receipts, connection sessions and hourly budgets are not copied. If no local discovery baseline exists, verified committed page coverage is restored with in-flight query claims reset; an existing baseline is never replaced. Import receipts make retries idempotent; SQLite transactions provide rollback; a temporary pre-merge recovery image is removed after a checked commit and retained on failure. Multi-account packages commit per account, not as a distributed transaction.

Archive imports refresh local profiles and projections through a single coordinator entry point before notifying statistics, calendar and history subscribers. Live ownership remains a discovery decision. Entity platforms delegate concurrency to the account broker, allowing a new control command to replace its previous confirmation observer.

Native options forms use HA file upload, administrator authorization and expiring signed downloads. Temporary workspaces retain ownership through cancellation; file operations finish before staging data is removed. Deleted entries release their credentials and small entry-owned stores independently of the account archive retention option. Unsafe credential cleanup raises a Repair. Account/vehicle selection defines transfer scope. Full archive/transfer content remains outside entity attributes, Recorder and diagnostics. See [usage and limits](guide.md#export-and-import-history-databases).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/archive-en-dark.svg">
  <img src="assets/architecture/archive-en.svg" alt="Account archive identity, validated consolidation and portable transfers" width="960">
</picture>

Successful startup consolidation removes verified inactive legacy entry, retired, import and schema copies. It checks file identity again before unlinking, shares the backup write barrier and only removes empty directories. A failed/changed source stays available for retry with a Repair; another account or unknown file is never cleanup input. Normal startup without leftovers performs no full-copy maintenance, and no startup VACUUM or new cloud query is introduced. Signed download anchors explicitly leave the frontend router; safe ASCII filenames and manifest scope/time/counts distinguish exports.


Initial setup waits for required archive validation and legacy consolidation before creating entities. A first upgrade with several databases can take a few minutes. With the current schema and no remaining sources, setup skips consolidation. Migration-stage progress and reduced first-load latency are follow-up priorities.

简体中文：集成集中导入后的资料／投影／通知入口，保留实时归属边界；导入和旧库临时作业在取消后排空再清理。账号删除分别处理登录凭据、条目设置和保留的行程档案。备份先恢复全部账号，再隔离清理失败。共享日投影在来源、日期和有效期变化时重新计算，保持原数值和来源语义。


<a id="rc4-reliability-boundaries"></a>

## Resource ownership and persistence

Owned file work, session commits, process shutdown and archive closure use a shared cancellation drain. Repeated caller cancellation waits for the owner to finish before resources are released. Account removal attempts independent entry stores even when another store cannot be removed; credential ownership and retained-history rules remain separate.

Rated battery settings acknowledge actual native Store writes, including delayed/final writes. Failed writes retain dirty state and raise a storage Repair; interactive saves report the failure and can be retried. A successful older write cannot mark newer settings as saved.

Today mileage declares the DAY dependency used by daily-index repair. History progress reads audit and evidence counters in one SQL-actor snapshot per vehicle. Single-vehicle archive updates reuse other vehicles’ immutable month/ride views and day-summary caches. Schema 8 keeps the last exact vehicle/month identity set and per-ride listing times in the same transaction. Current reads use an indexed eligibility check. Import compares original observation times, and the recovery archive retains superseded ride and detail rows.

简体中文：统一资源取消排空，账号独立设置清理互不阻断；额定参数以真实落盘结果确认保存，失败保留重试状态。今日里程声明日索引依赖；历史进度合并为一次数据库快照，单车更新复用其他车辆投影及日统计缓存。

<a id="optional-assistant-boundary--21-preview"></a>

## Optional Assistant boundary

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/assistant-en-dark.svg">
  <img src="assets/architecture/assistant-en.svg" width="960" alt="Authorized local measurements and retrieved guidance reach Assist, MCP and the AI Task Action">
</picture>

| Layer | Contract |
|---|---|
| Native host | Assist and MCP use the single `ninebot` API. A `ninebot.ask` turn binds to its selected HA device and uses the query tools. |
| Policy | Require an active administrator. Resolve the account, vehicle, ownership and permission for the requested operation. Revalidate before returning private results. |
| Data | A selected status metric reads its own group snapshot. Trip, sync and statistics tools use deterministic local projections under the selected vehicle’s grant. |
| Knowledge | Search the packaged, versioned bilingual corpus. A checklist names the next check. |
| History requests | Preview gaps locally, then record applications for eligible vehicles when the review service is ready. The requester approves in the native HA panel. |
| Presentation | Tools return structured receipts. The Action can render a supported measurement or a pinned citation. Host-generated prose is outside this contract. |

[Native LLM API](https://contributors.home-assistant.io/core/internals/llm-api/) · [Tool and task contracts](assistant.md)

A compatible host selects **Ninebot** in the HA LLM registry or MCP Server. The dedicated MCP URL is `/api/mcp/ninebot`. HA context and each vehicle's operation grants govern discovery, execution and delivery. The API uses cached snapshots and existing local archive Actions. Structured results retain units, freshness, timestamps and coverage.

`explain_statistics` requires the selected vehicle's statistics grant. A closed, complete reading with supporting evidence ends the plan, including zero. A current-day or otherwise unresolved value can use the public SK05 checklist. Reading local synchronization health requires that vehicle's separate sync-health grant. Evidence reports the missing grant when it limits the explanation. History task approval and execution stay in the existing scheduler and native review flow.

For single-metric follow-ups, a receipt carries the HA device reference, metric and absolute business date or month. A monthly receipt includes its last covered date. A metric change reads the same interval, and an extended month-to-date summary requires a new selection. An automation can pass those fields into the next Action. That Action authorizes the anchor again and checks any alternative vehicle before reading. Multiple visible alternatives require selection. The integration stores no conversation transcript. [Follow-up contract](assistant.md#statistics-follow-ups)

The feature is off by default. Its modern native API requirement is separate from the overall integration minimum. [Setup, tool schemas and data disclosure](assistant.md) describe the optional tools, and [development entry points](development.md#assistant-development) identify the implementation and isolated checks.

The optional `ninebot.ask` response Action delegates tool selection to an existing native AI Task entity. Each turn supplies up to nine query tools according to the selected vehicle's permissions, preserves the caller's context and returns actual tool evidence. Scope snapshots, explicit multi-vehicle selection, four-call admission, a 180-second deadline and a 32 KiB response bound apply independently of the chosen model. Provider-facing tool results are independent copies of the recorded evidence, including nested fields. A late provider failure retains successful tool receipts as an explicit partial response after the same final permission checks. The Action shares the Assistant API's lifetime.

Approved tasks use the existing preservation scheduler. A restored driver rechecks its own and its Store's closure after reading durable tickets, before attaching to that scheduler; a late read cannot replace the active driver after detachment.

Task progress and the human review panel bind reads to the current grant and verify it after asynchronous work. Withdrawing and restoring consent invalidates the previous read. API migration or equivalent permissions preserve the existing task grant. The one-time confirmation for eligible older accounts allows outstanding work to remain reviewable and executable under its original grant until the administrator confirms vehicle-specific access.

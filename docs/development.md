# Development and validation

[Documentation](README.md) · [Architecture](architecture.md) · [Contributing](../CONTRIBUTING.md)

This guide covers the 2.6 series. For the previous stable release, see the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/development.md).

For frontend work, the [archive panel](history.md#local-archive-replay) and [synthetic replay example](history.md#standalone-replay) share the card’s selection and playback logic. Reuse the same two synthetic rides when checking account changes, late reads and revoked GPS permissions. The [statistics receipt contract](assistant.md#compound-statistics) describes multi-field follow-ups.

## Start with a task, not the whole repository

Read [AGENTS](../AGENTS.md), record the base SHA and reproduce the reported behavior before editing. Use the table to find the smallest source area and validation that exercises its normal entry point. See the [changelog](../CHANGELOG.md) when behavior differs by release.

| Task | Source boundary | Offline evidence |
|---|---|---|
| Account setup and authentication | `config_flow`, `account`, `session`, `runtime`, `client`, [`passport`](architecture.md#session-renewal), `renewal_history` | Config flow, reauth, account display and options. Use `test_passport.py` for shared renewal, separate automatic and manual results, backoff, cancellation and replacement during sign-in. |
| Current data and entities | `adapters`, `models`, `entity`, platform modules, `registry`, `migration` | Field fixtures, normalization, identity, entity and translation tests |
| Polling and recovery | `polling_policy`, `polling_activity`, `coordinator`, `realtime`, `demand`, `query_broker`, `backend` | Demand, broker, partial discovery, availability and cancellation tests |
| Controls and events | `lock`, `control_polling`, `native_control`, `button`, `event`, `ride_reports`, `vehicle_events` | Confirmation, native business routing, replacement command, latch observation and baseline tests |
| History acquisition | `bootstrap`, `history_plan`, `preservation`, `incremental_runs`, `history_store` | Pagination, coverage, retry, budget and restart tests |
| Day/month statistics | `daily_sync`, `travel_statistics`, `period_statistics`, `ride_presentation` | Daily-index repair, period completeness and rollover tests |
| Archive and transfer | `ride_archive`, `account_archive`, `archive_transfer`, `archive_evidence`, `archive_options` | Schema, ownership, merge, retention, upload/download and backup tests |
| [Ride calendar identity](history.md#retained-calendar) | `calendar`, `ride_archive`, `archive_transfer` | Check the original event ID after two account replacements, a fresh start after removal with history disabled, and local identity after an archive import. |
| Integrity and repair | `object_checks`, `archive_audit`, `local_reconstruction`, `startup_recovery` | Corruption, raw replay, reference and recovery tests |
| Local history and maps | `recorded_actions`, `history_websocket`, `archive_browse`, `frontend/` | Service/authorization tests, Node tests and synthetic browser fixtures |
| [Track review](history.md#saved-track-review) | `track_review`, `track_reminders`, `recorded_actions` | Check cross-page totals, changing archives, revoked access and reminder deduplication after reload |
| [Charging session](guide.md#charge-session) | `vehicle_events`, `event`, `charge_report` and the `charge_session` template | Exercise the status cursor, scoped Action and card with missing SOC, interrupted observations, a shared plug, a counter reset and revoked read access |
| [Selected rides](assistant.md#selected-distance) | `ride_comparison`, `assistant_views`, `assistant_evidence`, `frontend/ride-selection-questions.js` | Check total distance separately from the Wh/km sample. Use [the same selection](assistant.md#ride-follow-up) for missing data, zero, removal and revocation. `scripts/check_assistant_ask.py` verifies that a bound AI Task keeps the requested reading and vehicle. |
| [Assistant diagnosis](assistant.md#data-diagnosis) | `assistant_queries`, `assistant_views`, `assistant_diagnosis`, `assistant_evidence` | Compare a closed zero with a running zero, a stale day and a list gap. With only statistics access, assert that no sync read occurs. Check the next eligible request separately from retry delays. |
| Household month and metering | `household_month`, `household_statistics`, `blueprints/`, `examples/home-charging/` | Compare a closed month with a partial one, missing energy, a shared meter and a reset. Check the time zone for each report. |
| [Current charge](guide.md#charge-progress) | `vehicle_events`, `event`, `charge_report`, `assistant_policy` | Match the active cursor to the same committed status receipt. Exercise a missed start, stale or repeated observations, zero SOC and access loss. The default completed report keeps its meter checks. |
| [Departures from saved rides](assistant.md#ride-departure) | `ride_selection`, `ride_departure`, `history_websocket`, `frontend/ride-departure.js`, `frontend/ride-review.js`, `assistant_departure` | Map and tools resolve ordered, local ride identities. Recheck archive ownership and current sensor access at delivery. A plan reference stores inputs for at most ten minutes. Test changed ownership and edited thresholds in `tests/test_assistant_queries.py` and both map hosts in `tests/browser/ride-selection-questions.mjs`. |
| [Departure range](guide.md#compare-trip-range) | `services`, `battery` and the `trip_range` automation blueprint | Keep the range-only response stable. For a [charge threshold](guide.md#departure-plan), check both sensors before reading a single status receipt. [Assistant](assistant.md#departure-plan) and MCP use the same action. Recheck grants on delivery. Exercise split conditions across vehicles in `tests/test_trip_range.py`, then alter a receipt in `tests/test_assistant_queries.py` to verify rejection. |
| [Scheduled departures](guide.md#calendar-departure) | `trip_range.yaml` and `tests/test_trip_range.py` | Check a single selection with `check_trip_range` and two to five with `compare_trip_range`. Filter triggers before the action. Keep ready and undecided IDs in selection order. Re-import the blueprint separately from the integration. |
| [Charge and range trigger](guide.md#charge-ready) | `trigger`, `triggers.yaml`, `battery` and `services.registered_vehicle` | Bind one vehicle across entry reloads. Require an observed shortfall and a later qualifying status during charging. Use `tests/test_vehicle_events.py` to cover both arrival orders, duplicate reports, unknowns and cleanup. |
| Portable rides | `portable_rides`, `history_websocket`, `frontend/ride-selection-export.js` | Open a synthetic dual-vehicle export offline. Check grouping, focus, withdrawn access and the per-export coordinate choice. |
| Optional Assistant API | `assistant`, `assistant_api`, `assistant_ask`, `assistant_policy`, `assistant_queries`, `assistant_views`, `assistant_limits` | Account consent, active-user/ownership guards, native AI Task evidence queries, local Action queries, safe projections, read admission/cancellation and installed native API/MCP canaries |
| Documentation and releases | `docs/`, `scripts/`, `.github/workflows/` | Link/diagram checks, release-policy and package tests |

Use `rg --files` to locate test families and [fixture metadata](../tests/fixtures/ninecli/0.1.7/metadata.json) to establish provenance. Each source file stays responsible for its own layer; shared contracts belong in the relevant model or protocol.

For a support case, collect one relevant observation of the failing operation before changing behavior. `diagnostics` reads bounded cached months and progress. `history_progress` owns percentage semantics. See `FailureContext` for the query stage and the single `Control result` DEBUG record for dispatch and confirmation. [Data and control troubleshooting](guide.md#missing-data-and-controls)

## Documentation ownership

| Question | Maintained source |
|---|---|
| What should a user do now? | Setup, history and migration guides, with paired English/Chinese pages. |
| How do layers and contracts fit together? | Architecture and the task-to-source/test map above. |
| Why did the implementation evolve? | [2.0 design timeline](releases/2.0.md); individual changes remain in CHANGELOG/releases. |
| What comes next? | Roadmap, scoped issue/PR and a concise handoff. |

Update the owning topic instead of adding overlapping reports. A release overview summarizes a version cycle; it does not replace current configuration or parser contracts. Agent handoffs link evidence and exact commits rather than repeating manuals.

## Repository layout

```text
custom_components/ninebot/   Installable Python, translations and bundled assets
  frontend/                 Experimental history card and vendored map library
  brand/                    Integration artwork
  licenses/                 Runtime attribution and source pins
tests/                      Offline HA, Node and synthetic browser tests
  fixtures/                 Sanitized recorded responses and synthetic inputs
scripts/                    Documentation, profiling and release utilities
.github/workflows/          Automatic scoped checks and manual release jobs
docs/                       User guides, architecture and development contracts
```

## Select the smallest meaningful checks

| Change | Validation |
|---|---|
| Documentation | `python scripts/check_docs.py`, documentation unit tests and generated-diagram check |
| Python behavior | Ruff/format, typing and affected offline pytest cases |
| Frontend | Related Node tests; synthetic browser render for interaction/layout changes |
| Identity, authentication or storage | Migration, authorization, cancellation and failure cases; both HA boundaries at major milestones |
| Release candidate | Lightweight candidate checks, one full HA boundary run and final package verification |

**Checks** runs Core lint and Release policy on PRs and `main`/`dev` pushes. Documentation, HACS and Hassfest have separate jobs. **Runtime checks** builds one deduplicated test plan for every PR from `.github/ci.json`, comparing the topic with its shared ancestor so later base changes do not inflate the selection. Known account/history/statistics/live scopes are combined; a new unmapped runtime file falls back to the offline suite. Critical account and compatibility changes select both HA boundaries. Battery changes exercise their entity, Action, Assistant and diagnostics consumers. Charging blueprints use the charging regressions, and service descriptions also pass Hassfest. The standalone replay example runs its collection and local file smoke in the existing browser job. Standalone-only changes skip the dashboard and Assistant review fixtures. Shared map changes keep their regular browser checks. The plan and test reports are retained as Actions artifacts. Scope and HA report names include the run attempt so rerunning a failed job preserves earlier evidence without upload-name conflicts. HA jobs allow 25 minutes for installation, typing, tests and report upload; selected tests and coverage requirements are unchanged. Release evidence uses verified job/step results, independently of report artifact names.

When the selected plan already contains every offline test file, Runtime checks collects the same 91% coverage gate and reports in that run. A successful complete two-boundary candidate result can be reused; run Node tests once on the frozen frontend inputs.

For an RC or major compatibility change without that complete result, dispatch **Checks** with `full_validation=true` on the fixed candidate. The current full matrix pins:

| Home Assistant | Python | Test plugin |
|---|---|---|
| 2026.1.0 | 3.13 | 0.13.305 |
| 2026.10.4 | 3.14 | 0.13.375 |

Both pytest plugins patch `habluetooth.util.recover_adapter`, removed in version 10. Each test environment pins a compatible release in `.github/ci.json`. Review it when changing Core or the plugin. Native API checks and the installed integration use Home Assistant’s own dependencies.

The job verifies installed versions and dependency consistency, runs mypy and the full offline pytest suite, and uploads JUnit/coverage reports. Node tests run in the same dispatch. Both complete CI entry points use `python scripts/ci.py --run-full` or the equivalent full selection. The gate compares the covered and total statement-plus-branch counts from Coverage XML against 91% before rounding. The terminal report shows two decimal places. The complete run includes the bundled public-help tests. Documentation-only topics run the lightweight jobs. Same-repository PRs may reuse a successful full result only when runtime, tests and relevant execution inputs are unchanged; record the source SHA/run in the PR instead of launching another matrix. Both focused and complete HA jobs use the exact boundary/plugin pairs in `.github/ci.json`; update a boundary and its plugin together. Dependency consistency is checked after installation. Reuse unchanged successful evidence between candidates; repeat only affected checks after a fix.

In an existing compatible environment:

```sh
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts
mypy custom_components/ninebot --follow-imports=silent
python -m pytest -q tests/test_config_flow.py
node --test tests/frontend/*.mjs
```

Select the test files for the change. Cloud CI provides isolated heavy environments; local documentation work needs only Python's standard library. A local test plan needs no HA installation:

```sh
python scripts/ci.py --plan --base FULL_BASE_SHA --head FULL_HEAD_SHA --output ci-scope.json
```

Update the owning scope in `.github/ci.json` when adding a source/test boundary. CI selection has standard-library regression tests for new files, shared fixtures, overlapping scopes and renames. Documentation validation runs for every candidate so the release gate can always find its result. Workflow-only changes run a small pipeline canary; they do not automatically render the map or repeat archive profiling.


## Map and archive browser development

The sidebar collection passes authorized summaries to `commute-comparison.js`. It uses the archive’s Shanghai date window and `rideInsights` for per-ride measurements. A choice returns to the existing replay view with its device, source month and ride ID. The focused browser case is `tests/browser/commute-comparison.mjs`.

Start in `frontend/history-selection.js`, `trip-card-view.js` and `route-map.js`. Use the actual dashboard entry point with the bundled card and the same synthetic two-device set on the native map and fallback. Verify keyboard focus, overlapping touch markers, narrow layout, empty/endpoint-only tracks and light/dark contrast. Keep physical screen-reader speech verification distinct from DOM semantics.

For [sampled areas](history.md#new-sampled-areas), `frontend/shared-footprints.js` indexes loaded archive points when the user opens the comparison. The selected route, reference set, track freshness or GPX file can change the result. Moving the replay cursor cannot. Keep the grid independent of zoom and skip unsampled gaps. Run `tests/browser/shared-footprints.mjs` for the card and HA map, or `tests/browser/ride-collections.mjs` for local GPX.

For v2.2.12, compare one and several rides, including zero readings, missing inputs and an unusable denominator. For the average speed case, use rides that overlap in time. Check that **Keep current ride** keeps cursor, playing state and zoom while the other tracks clear, and leaves archive request counts unchanged. Change date and then revoke or disconnect access to verify both selection preservation and stale-result clearing at their respective boundaries. [Playback and privacy behavior](history.md#replay-saved-routes)

### Reuse selection and playback in another frontend

Import `HistorySelection` from `custom_components/ninebot/frontend/history-selection.js`. Give it the already authorized ride summaries and pass the vehicle-scoped track cache to each read. The module runs without the DOM, a map component or Home Assistant.

```js
const selection = new HistorySelection();
selection.select(firstRide);
selection.select(secondRide, true);
const view = selection.snapshot(localTracks.tracks);
const cursor = selection.seek(15, localTracks.tracks);
```

`view.primaryKey` identifies the current ride. Each entry in `view.routes` carries its stable color slot, ride summary and available track. `view.statistics.current` and `view.statistics.selected` describe whole rides. Seeking returns a bounded saved-point index, count and point. Use `point.sequence` for its original sample number. The map adapter owns rendering, playback timing and authorization lifetime. Clear selection and track data on access withdrawal and discard responses from the previous scope.

## Assistant development

Trace normalized readings through `assistant_queries.SPECS`, the relevant projection in `assistant_views` and `assistant_evidence.render_evidence_answer`. Keep the same native HA Context across the model Action and local read. Cover reported zero, false, stale/missing data and revoked authorization.

In v2.2.12, check `explain_statistics` with the statistics grant alone. A documented closed and complete value, including zero, returns `metric_verified` without requesting sync health. An unresolved metric enters `coverage_review` and keeps applicable SK05 public help. A missing synchronization grant for the selected vehicle yields a partial explanation with `sync_health_outside_grant`. Verify that a second vehicle's permission never supplies the first vehicle's missing grant. Current-day observations remain provisional.

Start with the failing boundary. The [user guide](assistant.md) owns the tool contract, account options and response examples. The Assistant uses Home Assistant's native API registry and the existing account archive. The model is configured in the user's host.

| Boundary | Implementation | Contract to protect |
|---|---|---|
| Registration and tools | `assistant`, `assistant_api`, `assistant_catalog`, `assistant_policy`, `assistant_limits` | Register one public API, `ninebot`. Preserve the authenticated HA context and check the per-vehicle operation grant and runtime owner at admission and before returning a result. |
| Local measurements | `assistant_queries`, `assistant_views`, `assistant_evidence` | Reuse deterministic business queries. Preserve units, business dates, observation times, partial coverage and sources. Precise coordinates and raw vehicle responses stay private. |
| Optional AI Task Action | `assistant_ask`, `assistant_plans` | Bind the selected vehicle to the turn. Use only the query tool family. Keep an independent copy of accepted tool evidence and recheck access before delivering a result. |
| Localized public help | `assistant_knowledge`, bundled corpus | Return applicable sources and the corpus version within the existing response budget. The display-ready Action answer is derived from the checked results. |
| Human-reviewed acquisition | `assistant_tasks`, `assistant_task_store`, `assistant_execution` | Preview work locally, persist the scoped request, and require the original requester to approve it. Reuse the existing history worker and account budget. |

Read-only tools run without cloud refresh. Recorded-list cursors bind the account, vehicle, date range and archive revision. Every page is authorized independently. Multi-vehicle queries need an explicit selection. A model host can phrase a reply differently from its inputs. Keep evidence fidelity and free-form answer quality as separate review decisions.

The public catalog defines eleven read-only queries and five history-task operations. A single eligible vehicle can expose up to nine queries. Unbound sessions gain household totals with two statistics grants, and range comparison with status and precise-range access to two vehicles. Discovery and execution both verify the grants. Each selected vehicle must remain authorized when results are delivered. With all query grants, task preview adds four operations and human review can add the request tool. HA’s main MCP URL can filter the request tool in read-only mode. The dedicated `/api/mcp/ninebot` route selects the registered API directly.

Sync health projects whole-vehicle counts from the same local snapshot used by the diagnostic entities. The current history plan provides its own discovery denominator. Pass both scopes through the native tool and retain them in the rendered answer. An unavailable archive projection leaves the whole-archive counts unknown.

Use the native Action canary for short follow-ups. Its two identically named vehicles share the existing count and verified-zero fixtures. The three questions cross Shanghai midnight and then change vehicles a day later. Check the actual device, resolved date, metric, observation time and new receipt on every turn. Withdraw the statistics grant before a fourth question and require an empty private result. The native Conversation canary covers the same HA Context boundary with a retained chat log.

### Local task preview

The account archive examines up to 31 business days and selects at most 20 missing details. The preview counts saved rows, missing mappings and uncertain identities separately. Each selected ride keeps its verified source month and a fingerprint. The executor rechecks these facts before claiming work. Empty, ambiguous and already-saved selections consume no cloud budget.

### Task confirmation contract

1. Freeze the requester, account, vehicle, dates, selected identities and attempt limit in the plan. A tool can submit the proposal for review.
2. The original administrator opens the native review panel. A short-lived, one-use confirmation binds the reviewed plan and parameters. Cancellation removes only this task.
3. The archive actor records actual claims and budget consumption together. A resumed driver rechecks the requester, grant, vehicle and saved scope. Completion verifies the selected saved details.
4. Withdrawing the relevant consent invalidates the old grant. Progress and review reads check the same grant before delivering data. Equivalent settings and API migration preserve outstanding tickets. An eligible account awaiting one-time confirmation retains its original review and execution grants for pending or approved records, with task tools hidden until confirmation.
5. Portable account archives contain ride data. HA backup hooks exclude live approval material from a restored task. Retain the distinction between a plan, an approval, a request attempt and a verified saved result.

See [native review](#native-task-review-panel) and [task notices](#task-notices) for frontend and notification ownership.

### Versioned public help

Keep the packaged catalog within 192 KiB and each result within 4 KiB. Each release may expose up to 64 topics. End a superseded topic at the replacement’s first version. Closed revisions keep their original source.

The bilingual catalog records each topic or checklist with its applicability interval, source commit, anchor and content digest. When behavior changes, keep the old topic's source and close its interval at the first new version. Check both versions and the upper boundary. Keep superseded topics and retired API routes out of current answers. The manifest regression queries every active title from the reviewed source version in both languages. Test the new upper bound with an unsupported version and keep immutable sources reachable.

```sh
python -m scripts.check_assistant_knowledge --verify-sources
python -m unittest scripts.tests.test_assistant_knowledge
```

Commit a revised guide before pinning its SHA in the catalog, then keep the cited commit reachable from the release. The source check reads Git objects and verifies the guide content hash and anchor. `search_help` returns at most three matches within 4 KiB. Match citations precede excerpts. Help and checklists share the response budget. Checklists guide tool use and stopping conditions. Authorization resides in the program.

<a id="small-model-baseline"></a>
<a id="synthetic-model-cases"></a>

<a id="reference-host-evaluation"></a>
<a id="historical-cpu-and-local-gpu-baselines"></a>

### Assistant validation

| Change | Smallest useful check |
|---|---|
| Corpus or citations | Check immutable source links and both languages. Exercise the actual manifest and the display-ready evidence response. |
| Native API, identity or disclosure | Use the native API, MCP and Conversation checks on supported Core. Cover configured discovery limits, revoked access, a vehicle denied an operation listed for another vehicle, and the dedicated URL. |
| Task review or persistence | Exercise proposal, independent approval, cancellation, restart and saved-result verification. The milestone workflow includes a synthetic browser, native HA WebSocket and SQLite. |
| Model-host behavior | Select the affected cases from the [synthetic evaluation set](../tests/fixtures/assistant/evaluation-tasks.json). Review the answer alongside the actual tool receipts. |

`scripts/check_assistant_api.py`, `scripts/check_assistant_mcp.py`, `scripts/check_assistant_conversation.py` and `scripts/check_assistant_ask.py` exercise the native Core and Action boundaries. Check the dedicated and main MCP URLs separately, including main-URL read-only filtering, 404 on the retired URL and recovery of a saved selection after removing the old ID. Confirm that client-supplied device metadata cannot broaden the selected scope. [MCP settings](assistant.md#check-mcp-api-selection) · [Saved selection migration](assistant.md#upgrade-to-the-single-ninebot-api)

Model evaluation is a separate, optional workflow dispatch. Select `assistant_evaluation=true` and the affected profile in **Actions → Checks**. Compare direct prompts with a bounded tool loop on the same synthetic input. Record the exact host, model revision, tool calls, final answer, citation, elapsed time and any missing evidence. The task fixture's `task_execution_contract` specifies the single API and tool counts. Its named native tests should exercise actual synthetic task records and human review; the fixture itself records no execution or model measurements. [Earlier host protocols and recorded evaluation methods](https://github.com/Wuty-zju/ha_ninebot/blob/502aedbb4309fcac3d77ee8ceb61d77549c8ed7c/docs/development.md#assistant-validation)

## Fixtures and privacy

The curated field disposition matrix selects its three inventory contract checks. Recorded payloads, source maps and unknown shared fixture inputs retain the conservative complete-suite selection.

Record fixture source/version and distinguish recorded, synthetic and maintainer-confirmed values. Field semantics are indexed in [source-map.json](../tests/fixtures/field_inventory/source-map.json). Units, aliases and coordinate transformations need evidence before entering a production parser.

Keep credentials, account/vehicle identifiers and precise routes out of Git. Use sanitized fixtures and mock servers for development. Live cloud, SMS, controls and production changes require specific authorization. Share reviewed diagnostics through Issues and use [SECURITY](../SECURITY.md) for sensitive reports.

## Collaboration

Follow [CONTRIBUTING](../CONTRIBUTING.md#parallel-coding-agents). Give each authorized worker a fixed base, scoped files and a separate branch/worktree. One integrator owns shared models, versions, translations and publication. A handoff records the commit, changed contracts, check results and remaining work.

## Synthetic profiling

`python -m scripts.profile_history --output /tmp/ninebot-profile.json` measures disposable 5k/50k/200k summaries and 512/4096/20000-point details. Compare changes on the same runner and fixture. Startup includes validation; report the workload with each measurement. Database indexes, compression or journaling changes should follow those measurements.

## Incremental maintenance and refactoring

1. For Snow Leopard maintenance, capture a reproducible problem such as repeated month reads after restart or loss of better geometry during import. Record the affected state and the original result first.
2. Trace the normal code path across just the affected boundary. For polling or archive performance, reuse the same input and compare request counts, SQL plans and elapsed time. For recovery, check ownership, read/commit order and evidence after interruption.
3. Make the smallest behavior-preserving change that removes the measured cost, or isolate an intentional correction. Replay the original case. Confirm that entity identity, authorization, archive version, budgets and control readback still meet their contracts.
4. Integrate a slice when its normal entry point and relevant failure cases pass. Run the wider compatibility gate once on a fixed milestone candidate. The [roadmap](roadmap.md#next-candidates) describes the frontend and Assistant gates and the prospective read-only client.

## Publication

New maintenance previews use the next available numeric version with the GitHub **Pre-release** flag. Tags and release titles add `v`. Existing `a`, `b` and `rc` releases remain available. Each new release includes a complete `ninebot.zip` and SHA256 checksum. Release notes use English with an equivalent collapsed Simplified Chinese section.

A stable release summarizes the full version cycle and compares against the previous final version. An RC marked as a regular GitHub Release or Latest retains its RC version identity and is excluded from that stable baseline. Preview and candidate notes compare against the preceding published version. Link installation and usage details to the matching README language; keep the development timeline in [the version history](releases/2.0.md).

**Before a stable promotion**

1. Freeze the integration on `dev`. Compare the version and package inputs to the last stable tag. Check the latest preview as a second upgrade source.
2. On a disposable installation, write synthetic rides with the previous package. Open the same archive with the new package, replay a simplified update and restart. Compare the original geometry, updated measurements and calendar identity.
3. Review the bilingual upgrade notes and pinned blueprint links. Use a full Checks run on the frozen inputs and inspect the scoped PR results. Keep the native API check separate from the two pinned pytest environments.
4. After promotion, verify the `main` tip and its tree against the approved candidate. Prepare the stable artifact with publication off. Review package membership, checksums, release comparison and language links before publishing.

### Packaged publication workflow

Check the public release order before publishing a preview. [HA Marketplace 2026.12.4](https://github.com/home-assistant/core/blob/2026.12.4/homeassistant/components/marketplace/repositories/base.py#L1601-L1636) uses up to 30 releases from the GitHub API before filtering previews for a manually added repository. The workflow projects the first stable version’s position, skips drafts and counts an existing public tag once. It warns at 26 and blocks new public previews above 30. Use the prepared artifact for internal testing until the next stable release.

Run **Publish packaged release** from `main`, providing channel (`preview`, `candidate` or `stable`), version, source branch, full candidate SHA and bilingual notes. RC and stable publication also requires the ID of a successful full **Checks** dispatch. `publish=false` prepares artifacts for inspection; `publish=true` creates a draft, verifies its assets, then publishes it. The candidate must pass Core lint, Release policy, Documentation, HACS and Hassfest. The maintained workflow reads candidate Git objects and checks the source tip again before publication.

The publisher verifies the selected run belongs to this repository, ran the maintained Checks workflow, completed both pinned HA suites and the frontend tests, and used identical runtime/test/CI/dependency Git inputs. Its run ID, source SHA and input digest are included in the publication report. The digest covers runtime, HA/frontend tests, blueprints, examples, installation/selection code, the four execution workflows (Checks, Runtime, history browser and history profile), `.github/ci.json` and dependency declarations. Only the manifest version is excluded from that behavior digest; all other manifest values remain inputs. Version/package/HACS checks still run on the candidate. Issue templates and publication/documentation-only workflows keep their own lightweight checks. Publication/documentation tools keep their own current-SHA lint and policy tests; a change confined to those tools can reuse unchanged HA/frontend evidence. Selected Runtime regressions cannot stand in for this evidence.

Same-repository topic PRs and normal `dev` → `main` / `main` → `dev` promotions can reuse a successful full dispatch with matching Git inputs. Fork PRs always use the scoped plan. Before opening a release topic PR, freeze and validate its head once; a later change to behavior inputs requires fresh evidence. If no matching evidence is available, the existing regression plan runs. Lint, documentation, HACS, Hassfest and source-tip gates still run for the promoted SHA. History browser/profile workflows also support explicit manual dispatch for changes to their own commands or dependencies.

The archive contains the contents of `custom_components/ninebot` at its root. Verify the downloaded ZIP/checksum against the tagged tree. GitHub downloads count this asset, including updates and repeat downloads. Published tags and package assets remain fixed. Editing a release description does not require a new version: preserve its opening format, title/tag, distribution flags and assets, and use the [changelog](../CHANGELOG.md) for the current release and the [2.0 development history](releases/2.0.md) for the original refactor.

## Branch and release channels

- `dev`: reviewed development and preview publication.
- `main`: accepted-cycle promotion, recommended release candidates and stable fixes.
- Short `feat/`, `fix/`, `docs/`, `chore/` or `perf/` branches: one bounded task, PR into `dev`.
- Temporary `release/<version>`: only when a frozen candidate must coexist with next-cycle development.

Promote long-lived branches with normal merges, then merge `main` back into `dev`. Retire integrated topics after recording their PR/recovery reference. Use a minimal backport for stable fixes that must exclude later development.

Run the read-only preflight after fetching branches/tags:

```sh
python scripts/check_release.py --channel preview --version REPLACE_WITH_NUMERIC_VERSION \
  --source dev --sha REPLACE_WITH_REVIEWED_FULL_SHA
```

Preview publication accepts `dev` or the matching release branch and sets `prerelease=true`. A numeric version can be a preview: the GitHub flag determines distribution, independently of the version suffix. Once published, that version is reserved; a later stable release uses a higher unused version. Never reuse a preview tag or replace its package. Stable publication uses an unsuffixed version from `main`. The explicit `candidate` channel accepts only an `rc` version from `main` and publishes it as a regular Release with **Latest**, as selected for the 2.0 release candidates. The RC suffix identifies the candidate stage; the GitHub flag controls distribution. See [GitHub release API](https://docs.github.com/en/rest/releases/releases#create-a-release).

A maintainer may explicitly reclassify a historical GitHub release. Snapshot its tag, body and asset digests, update only its distribution flag, then verify those identifiers and the current Latest release. Publishing a new build always uses a new tag.

Code rollback and persisted-schema recovery are separate operations. Follow the [migration guide](migration.md#archive-schema-and-rollback) with a matching backup.

## Documentation assets and preview

```sh
python -m unittest discover -s scripts/tests -p 'test_docs.py'
python scripts/check_docs.py
python scripts/render_architecture.py --check
```

Documentation CI validates local links/anchors, paired language outlines, NOTICE references, asset hashes and generated SVGs. Review English/Chinese meaning and rendering alongside these checks.

Six architecture diagrams cover data flow, history acquisition, controls, archive lifecycle, Assistant authorization and task confirmation. The renderer in `scripts/render_architecture.py` generates English and Chinese light and dark variants. Edit the source, regenerate and inspect the affected images in both palettes. GitHub `<picture>` sources select the dark variant; the light image is the portable fallback. CI checks every source path, theme parity and text contrast. See [GitHub theme-aware images](https://github.blog/changelog/2022-08-15-specify-theme-context-for-images-in-markdown-ga/).

`python scripts/docs_preview.py` provides a loopback synthetic frontend preview, including `/branding`. The [asset manifest](assets/manifest.json) records the existing synthetic captures and their source digests. Keep product screenshots separate from architecture diagrams; README currently uses diagrams only.

## HACS readiness and branding

The root `hacs.json` describes one integration, `custom_components/ninebot`. The manifest declares domain `ninebot` and the vehicles category. Every packaged release places the contents of that integration directory at the root of `ninebot.zip`. User settings and archives live outside the integration directory, so replacing installed files preserves them. Keep the exact `ninebot.zip` filename and attach it before `SHA256SUMS`. [Integration packaging](https://contributors.home-assistant.io/marketplace/guides/integrations/) · [Releases and updates](https://contributors.home-assistant.io/marketplace/guides/releases/)

The brand set in `custom_components/ninebot/brand/` contains:

| Shape | Light theme | Dark theme | Sizes |
|---|---|---|---|
| Square | `icon.png`, `icon@2x.png` | `dark_icon.png`, `dark_icon@2x.png` | 256 × 256, 512 × 512 |
| Horizontal | `logo.png`, `logo@2x.png` | `dark_logo.png`, `dark_logo@2x.png` | 904 × 192, 1808 × 384 |

The assets use the `ic-nine-logo` vector from the [mainland China support site](https://support.ninebot.com/cn-zh/). The [source sprite](https://support.ninebot.com/_nuxt/icons.HSXRRtD1.svg) has SHA-256 `753ca87c06ad80d5461419b14eb06d40a4ba043fce90c31045acb5a1b8afd581`. Render the full 113 × 24 view box for the horizontal logo and its first 24 × 24 units for the circular mark. Preserve transparency and use black for light surfaces and white for dark surfaces. The artwork identifies the supported brand. Ownership and license treatment are in [NOTICE](../NOTICE).

Home Assistant 2026.3+ looks in the installed integration for brand images. Marketplace can show an icon for an uninstalled integration once the catalog has the project and its brand service has scanned the latest release tag. Earlier HA and the retired HACS client can fall back to older brand assets or a placeholder. Use `python scripts/docs_preview.py` and open `/branding` to review both themes locally. [Brand files and fallbacks](https://contributors.home-assistant.io/core/integrations/brands/) · [Marketplace brand sync](https://github.com/home-assistant/brands#marketplace-icons)

## Marketplace catalog preparation

Marketplace and HACS use the same [default integration catalog](https://github.com/hacs/default/blob/master/integration). Until its entry is included, users install Ninebot through the repository link. The core domain `ninebot` and the published package are the same for both store paths. The `CN` metadata describes the verified service region and is used by the old HACS country filter. The README states the region where sign-in was verified. Check the current Marketplace metadata rules before changing the catalog entry. [Catalog requirements](https://contributors.home-assistant.io/marketplace/guides/catalog/) · [Repository metadata](https://contributors.home-assistant.io/marketplace/reference/hacs-json/)

1. Verify the public repository's description, topics, enabled issues, license and manifest. Run HACS validation with every check enabled, and run Hassfest on the candidate.
2. Verify the package from a full GitHub release. The tagged tree contains `hacs.json`, the matching integration manifest and all brand files. Check the ZIP contents, uploaded asset digest and restart behavior. The README's `ha-marketplace:exclude` markers hide GitHub install directions while leaving service requirements visible.
3. Check [the existing catalog request](https://github.com/hacs/default/pull/6217) and the latest maintainer guidance before submitting updates. Reuse the original review unless maintainers request a replacement. The single changed file is `integration`, with one repository entry in case-insensitive alphabetical order. Use the official checklist, permit maintainer edits on the personal fork, and let the upstream checks run.
4. After review and merge, verify the next catalog refresh finds `Wuty-zju/ha_ninebot`. Test Marketplace search with an account that has never added the repository from a link. Check the catalog icon, the version offered, and its package count.

简体中文：同一份目录控制 Marketplace 和旧 HACS 的默认搜索。申请时核对正式版标签与品牌图片、完整安装包、仓库公开信息、HACS 全量校验和 Hassfest。按审核员要求在 #6217 继续复审，合入及目录同步后再验证无自定义仓库的首次安装。

## Package download audit

Run **Actions → Package download audit → Run workflow** on the maintained branch. The read-only workflow paginates the full release catalog (100 per page), excludes drafts and checksums, deduplicates asset IDs and counts only uploaded `ninebot.zip` assets. It includes previews, updates and repeat downloads. Its job summary and `package-download-counts` JSON artifact provide totals, per-release counts, asset IDs and the capture interval. Failed reads fail the job and do not publish a zero count.

The README package badge sums the named ZIP assets across published releases and may lag the audit because of caching. Home Assistant Marketplace selects the version's package by filename and can use the shared catalog's cached count. HACS 2.0.5 reads the first asset of the selected release, so the publisher attaches `ninebot.zip` first. Counts include downloads by testers, updates and repeat downloads. GitHub source archives, clones, cached mirror requests and local copies fall outside these counts. The integration sends no installation telemetry. [Marketplace asset selection](https://github.com/home-assistant/core/blob/2026.11.2/homeassistant/components/marketplace/repositories/base.py) · [HACS 2.0.5 implementation](https://github.com/hacs/integration/blob/2.0.5/custom_components/hacs/repositories/base.py)

The counter is a standard-library maintenance tool: `python -m scripts.download_counts --repository OWNER/REPOSITORY --output downloads.json`, using `GH_TOKEN` with read access. Keep the output outside the runtime directory. Unit checks use synthetic metadata and no network.

简体中文：下载审计通过现有 GitHub Actions 手动运行，完整分页统计规范 ZIP，排除草稿与校验文件；输出逐版本报告，不新增遥测、不改发布资产、不自动提交计数日志。原生商店所选版本计数与跨版本审计是不同口径。


### Native task review panel

Task access starts off for each vehicle. `assistant_panel` lazily registers a packaged administrator-only HA custom panel at `/ninebot-assistant`. It uses the existing static route and native HA WebSocket connection. Panel registration follows the review lifecycle, including eligible prior grants awaiting confirmation. The five task tools require a ready review service. A panel path collision or headless configuration can still leave the review WebSocket service and eligible tools available.

`ninebot/assistant/vehicles` is a narrow local discovery command which reuses the task query layer's original Context, consent, safe projection and admission limits. The review panel lists only that user's tasks for the selected authorized vehicle. Preparation displays the server's exact scope before a separate approval click; the nonce remains in memory and the redacted `token` message, never in DOM, URL or browser storage. Leaving the view or changing identity/vehicle clears it. Approval and cancellation are never automatically retried.

The page refreshes only the selected vehicle's local task metadata: ten seconds for active work, thirty seconds for pending review, and no periodic refresh for a finished or empty list. Hidden/disconnected pages stop polling; at most one page request is in flight. Refreshing the page does not query Ninebot Cloud. Both languages use HA theme variables and safe text nodes. Node state tests and the isolated browser proof cover the approval sequence, cancellation, stale responses, revoked access and light/dark mobile layouts with synthetic data. Task support is available from 2.1.2 and remains optional.


### Task notices

`assistant_notifications` publishes only generic, fixed English/Chinese messages through HA's native persistent-notification API. A hashed entry key coalesces notices without exposing account or task identities. The Store computes meaningful phase changes only after the atomic write and envelope acknowledgement. New applications and terminal outcomes notify; nonce rotation, checkpoints within a phase and waiting/retry transitions do not. Remaining pending reviews take precedence over another task's result.

The owned Store checks current policy, runtime owner and lifecycle blocks before and after the lazy helper import. Revocation/removal dismisses its notice even when authority-file removal fails. Notification failures do not invalidate a saved task. Ordinary reloads retain task metadata; a notification is a UI convenience, not a durable queue or an authorization record. The task API prompt sends the original requester to the HA panel using the same administrator identity, without returning a nonce or adding an approval tool.

The Assistant milestone acceptance workflow connects the packaged review panel to an ephemeral HA WebSocket server and the real account archive. It approves one synthetic scope, runs the existing scheduler with a fake upstream, and reads the saved result back in the browser. Run it at task-flow milestones; ordinary runtime checks skip this browser-only case. The workflow retains a screenshot and a small result summary without authentication payloads.

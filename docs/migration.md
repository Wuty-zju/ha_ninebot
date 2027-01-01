# Upgrades, entity identity and rollback

[简体中文](migration_zh.md) · [Documentation](README.md)

This guide covers the 2.6 series. For the previous stable release, see the [2.4.0 guide](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/migration.md).

Keep the account entry when upgrading. For a downgrade, check which archive schema the target version reads before restarting.

## Before upgrading

1. Back up the full matching HA configuration and storage, including registries, account entries, private sessions, settings and archive/recovery files.
2. To move saved rides or keep a separate copy of new data before restoring an older HA backup, use [archive export/import](guide.md#export-and-import-history-databases). Treat exports as private GPS records.
3. Keep the account entry installed. After changing code, follow the restart prompt and refresh the dashboard browser. If moving to an older archive schema or identity store, use [storage rollback](#archive-schema-and-rollback).

## Upgrade from 2.4 to 2.6

Use the existing account entry when upgrading from 2.4.0 or a 2.5 preview. The archive stays on schema 9. No export, import or new history scan is required for this upgrade.

1. Update the integration, restart HA and reload any dashboard with the ride card. Open a previously saved ride to verify the archive.
2. If you use the [departure blueprint](guide.md#calendar-departure), reimport the updated blueprint to use its calendar and minimum charge options. Check the selected vehicles and the notification action before enabling it.
3. Verify the displayed reading time in [Departure check](history.md#map-departure). An expired estimate needs a new vehicle report. If an Assistant conversation was open during restart, select the rides again.

To return to 2.4.0, disable automations that use the new actions or triggers and restore the matching blueprint and dashboard configuration before downgrading. Keep the pre-update HA backup for recovery.

## Upgrade from 2.3 to 2.4

Update directly from 2.3.0 or any 2.3.x preview. Both series use archive schema 9. Keep the existing accounts, vehicles and entities in place. The integration opens the archive without a separate import.

1. After backing up, update through your existing installer. Restart HA when prompted and reload the dashboard. Open a known ride and check its distance and route. If the archive only holds the endpoints, the upgrade cannot reconstruct the missing samples.
2. Check [session renewal](guide.md#session-renewal) in account options. A saved profile carries forward. Entries without a profile use Default. Automatic and manual attempts have separate records. An empty field means no attempt has been observed yet. If HA requests reauthentication, sign in to the same account.
3. If you use the [ride calendar](history.md#retained-calendar), keep it enabled. Once a writable archive stores the calendar identity, retaining that archive across account removal preserves event IDs for the same account. Your calendar app manages any separate copies you imported.
4. To use the updated [track review](history.md#saved-track-review) or [home charging dashboard](guide.md#home-charging-comparison), update the relevant imported blueprints separately. Check vehicle, plug and notification targets. Existing Assistant permissions and background sync choices carry forward.

**Rolling back** · Export any rides collected since the upgrade, then restore the [matching full backup](#archive-schema-and-rollback). Its session may have expired. Follow HA’s reauthentication prompt if needed.

## Upgrade from 2.2 to 2.3

1. Back up Home Assistant and update the existing account in place. The v2.2.0 archive moves from schema 7 to 9. Previews v2.2.67–v2.2.76 move from 8 to 9, and v2.2.77 and later previews already use schema 9. Account options carry forward.
2. If a conversation host previously selected **Ninebot tasks**, select **Ninebot** and start a new conversation. Review per-vehicle task grants in account options. [Assistant migration](assistant.md#upgrade-to-the-single-ninebot-api)
3. Open a saved ride. If you already imported native statistics, repeat one previous date range and compare the returned series IDs with your charts. [Native charts](history.md#native-charts)

If an older archive reaches its storage allowance during migration, you can still read and export it once the migration succeeds. Free disk space is needed for the migration and its rollback copy. Increase the account’s allowance if you want to resume automatic acquisition.

## Move between 2.2 releases

Keep the existing account entry when updating. Vehicle IDs, the map card type and its module URL carry forward. v2.2.67 added archive schema 8 for verified month memberships. v2.2.77 adds schema 9 so repeated observations can share the same monthly source data. If a downgrade crosses one of these changes, restore the full Home Assistant backup made for the older version. [Archive rollback](#archive-schema-and-rollback)

1. Install the complete package for the version you chose and follow Home Assistant's restart prompt. Verify the running version in **Devices & services → Ninebot**.
2. Reload the dashboard and open a known saved ride. In the preview, select two rides and check that **Keep current ride** preserves the active playback position.
3. If you use Assistant, [update the saved API selection](assistant.md#upgrade-to-the-single-ninebot-api) and open a new host session. Verify access for one allowed vehicle and one intentionally ungranted operation before requesting history work.

When returning to an earlier 2.2 release, the old format can represent a vehicle as readable only when its four read categories are all granted. The old account-wide task switch is off while confirmation is pending, when the list is empty, or when any included vehicle lacks **Allow requests**. Review options and the host's API selection after switching versions. After changing permissions in an earlier release, confirm the per-vehicle choices when upgrading again.

## Upgrade to 2.2.0

| Installed version | Upgrade path |
|---|---|
| 2.0.x | Update from Marketplace, HACS or the packaged ZIP and follow the restart prompt. Check the running version in Devices & services. Assistant is optional and starts off. |
| 2.1.x | Update in place. Existing account options, vehicle entities, history tasks and schema 7 archives keep their identities. An interrupted month scan can reuse a complete verified page when it is due again. |
| 1.x | Back up HA and private storage, then review the account, entity and lock transitions below. |

An existing 2.x archive stays in place. A rollback to an older storage format requires a matching pre-upgrade backup. Use the [archive transfer tools](guide.md#export-and-import-history-databases) to move saved rides between installations.

## From 1.x to 2.0

2.0 replaces the earlier backend and reorganizes authentication, snapshots, scheduling and historical storage. Reauthentication may be necessary. Meaningful legacy identities and reviewed aliases are migrated rather than blindly recreated. Vendor API availability and dependency/platform limits remain relevant.

For the original transition table, see the [fixed historical migration matrix](https://github.com/Wuty-zju/ha_ninebot/blob/9ba20bcadea1ea0500d9c080e60a48adc35e2387/docs/2.0-实体迁移矩阵.md). It is historical evidence, not a second current manual.

## Generated IDs and names

New entities use:

```text
<platform>.<account_slug>_<vehicle_model_slug>_<serial_slug>_<stable_key>
```

ASCII model tokens are preferred over translated nicknames. Lossy/non-ASCII/long inputs get deterministic hash suffixes; occupied targets do not get arbitrary `_2` names. Frozen naming seeds prevent later nickname/account-label/model changes from renaming IDs. Display names remain translated and separate from identity.

b36 introduced conservative generated-ID migration. **b44 then performed a one-time canonical migration including prior custom IDs** for loaded vehicles. Later user renames are not overwritten on every reload. Preserve this distinction when comparing old release notes.

Meaningful unique IDs and user metadata remain protected. Exclusive ownership, conflict detection, a durable identity journal and HA's registry APIs guard renames. Occupied targets, foreign ownership and concurrent user changes create Repairs rather than deletion/overwrite. An invalid established identity store can block setup to avoid duplicate identities.

## Inspect the migration mapping

In Developer Tools → Actions, or in a response-capable script:

```yaml
action: ninebot.get_entity_migration
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
response_variable: mapping
```

The response contains the prefix and old/new entity-ID mappings with status/reason. It is local-only and contains private identity information; do not publish it. Update YAML, templates, automations and external dashboards referring to renamed IDs. Automatic rewriting of every reference is not promised.

## Vehicle and seat lock conversion

b38 converted reviewed old vehicle-lock/unlocked binary sensors and seat-lock sensors to native Lock entities. Unique-ID strings and applicable custom names/icons/areas/labels/aliases/disabled/hidden choices are retained where safely owned. A different platform needs a different entity-registry row.

Old Recorder rows remain under the old entity ID; new Lock history begins separately. Change automation conditions from `on`/`off` to `locked`/`unlocked` as appropriate. Same-domain renames use HA's history/statistic metadata handling, but unrelated existing histories are not merged.

## Deliberately retired entities

Low-confidence plugin-generated SOC cumulative estimates and reviewed duplicates remain retired. Nominal V/Ah and rated energy describe a battery specification, not an estimate of measured capacity/SOH. The three cloud range sensors are separate current fields; their missing values do not fall back to another range algorithm.

Historical manual-job entities were retired separately from the current automatic-history progress sensors. Old beta statements about having no progress entities should not be used to remove the current sensors. No Recorder rows are deleted to clean up presentation.

## Archive schema and rollback

Archive migrations validate the source, check space and create an exclusive consistent `rides.schema<old>-<digest>.sqlite3` recovery copy before transactional schema changes. Source evidence and checkpoints are retained inside the account archive. Consolidation retires validated legacy sources. The schema 8 to 9 upgrade retains its verified schema 8 recovery copy beside the account database. A full HA backup also covers the account settings, entity registry and integration version.

Older versions may not read the upgraded schema or identity journal. Restore the matching full pre-upgrade backup in a deliberate recovery environment with the integration stopped. Keep the only recovery original intact; an older copy lacks data acquired after it was created. Do not overwrite a live archive, lower its schema marker manually or delete it to force setup.

If an archive has saved motor pages with v2.2.2, use an archive backup from before the upgrade when returning to v2.2.1 or earlier.

Use recovery-job copies such as `.recovery-<job_id>.sqlite3` through the supported [verification and recovery](history.md#verification-and-recovery) workflow. Keep the matching full HA backup for version rollback and retain unresolved Repairs for diagnosis.

<details>
<summary>Historical 2.0 release transitions</summary>

## Moving to 2.0.0

v2.0.0 retained rc4 entity identities, schema 7, polling profiles and control timing. Updating the installed files and restarting HA is sufficient from rc4. From 1.x or an early beta, first check the applicable entity and archive migration notes above.

## rc3 to rc4

The legacy numeric polling interval moves to Balanced once. An existing valid profile is kept. PR #152 also introduced a seat-specific unlock message. Account and archive identities carried over unchanged; a failed nominal-parameter write remains pending for repair and retry.

## rc2 to rc3

Install the updated package and restart with the existing entries and schema 7 archive. Deleting an account now removes entry-owned credentials, rated parameters and event cursors independently of retained history. An interrupted archive consolidation retains the source needed for recovery. Unsafe credential cleanup raises a Repair.

## rc1 to rc2

At this stage an existing custom interval kept its previous target until a profile was explicitly selected. Default or 60-second entries used Balanced. Polling-only changes retargeted the current runtime. After a code rollback to rc1, set the interval again in that release. The later rc4 migration applies different rules as described above.

</details>

## History controls and debug entities

Sync trip history now also resumes paused work. The old Resume history sync button retires; update automations using it to the existing sync button, or retain the compatible `ninebot.sync_history` Action with `operation: resume`. Pause remains available. Saved rides, other entity identities and user names are retained.

With debug off, related diagnostics are integration-disabled and hidden; enabling debug restores the same identities without overriding user-disabled/hidden choices. The default request budget becomes 60 and its maximum becomes 120; explicit valid preferences are retained.

## Trip events and duration display in b101

The two standalone latest-trip start/end sensors are retired into the existing Vehicle trip event. Update dashboards/templates to its `latest_start_time` and `latest_end_time` attributes; archived rides and old Recorder rows are not deleted. Vehicle events now use concrete event types instead of `state_changed`; update automation filters. Event IDs and other trip sensor identities remain. Duration display is migrated once to hours/four decimals. Existing calendar/history options remain as selected; only new accounts default these Beta features off.

## Account-owned archive directories

History uses a stable authenticated-account directory. Schema 7 consolidates matching entry databases, previous `imports/` and `retired/` copies, rollback files and supported schema snapshots. Each source is upgraded on an isolated copy, validated and committed before its managed file is removed. Distinct business originals are preserved in the canonical database; unrelated accounts, unknown names, symlinks, changed/in-use files and failed sources are not deleted. A failed source does not hide a healthy account archive; a Repair identifies incomplete cleanup.

Back up Home Assistant **before upgrading**. Successful consolidation removes the old local database copies; downgrade requires a matching external/full HA backup. Same-account re-addition reconnects its canonical archive, and entity identities are unchanged. Do not copy files over a running database or manually change schema markers.

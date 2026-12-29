"""Small versioned public help corpus, independent of HA and private archives."""

import hashlib
import json
import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG = Path(__file__).with_name("assistant_knowledge") / "catalog.json"
MAX_CATALOG_BYTES = 192 * 1024
MAX_HELP_BYTES = 4 * 1024
MAX_ACTIVE_TOPICS = 64
SOURCE_PREFIX = "https://github.com/Wuty-zju/ha_ninebot/blob/"
STOP_WORDS = {"a", "an", "the", "is", "are", "why", "how", "my", "of", "to", "for", "and"}
READ_TOOLS = {
    "get_vehicles",
    "get_vehicle_status",
    "get_statistics",
    "get_recorded_trips",
    "get_trip_detail",
    "get_sync_health",
    "explain_statistics",
    "search_help",
}


PROCEDURE_TOOLS = {
    **{f"SK{i:02}": READ_TOOLS for i in range(1, 9)},
    "SK09": {"task_vehicles", "preview_detail_sync", "request_detail_sync_approval", "search_help"},
    "SK10": {"task_vehicles", "get_tasks", "get_task", "search_help"},
    "SK11": {"get_recorded_trips", "compare_recorded_trips"},
    "SK12": {"get_recorded_trips", "get_trip_detail", "compare_recorded_trips"},
}


class KnowledgeUnavailable(ValueError):
    """Public help is unavailable; other Assistant reads remain independent."""


def release_tuple(value: object) -> tuple[int, ...]:
    """Only the project's published numeric release contract is applicable."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", value):
        raise KnowledgeUnavailable("unsupported_knowledge_version")
    return tuple(int(part) for part in value.split("."))


def content_hash(entry: dict[str, Any]) -> str:
    body = {key: value for key, value in entry.items() if key != "content_sha256"}
    return hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _text(value: object, maximum: int) -> bool:
    return isinstance(value, str) and 0 < len(value.encode()) <= maximum


def _valid_source(source: Any) -> bool:
    return (
        set(source) == {"path", "commit", "sha256", "url"}
        and bool(re.fullmatch(r"[0-9a-f]{40}", source["commit"]))
        and bool(re.fullmatch(r"[0-9a-f]{64}", source["sha256"]))
        and bool(re.fullmatch(r"docs/[a-z_]+\.md", source["path"]))
        and source["url"].startswith(f"{SOURCE_PREFIX}{source['commit']}/{source['path']}#")
        and bool(
            re.fullmatch(
                r"[a-z0-9-]+",
                source["url"].removeprefix(f"{SOURCE_PREFIX}{source['commit']}/{source['path']}#"),
            )
        )
    )


def _bounds(versions: Any) -> tuple[tuple[int, ...], tuple[int, ...]]:
    if set(versions) != {"min_inclusive", "max_exclusive"}:
        raise ValueError
    low, high = (release_tuple(versions[key]) for key in ("min_inclusive", "max_exclusive"))
    if low >= high:
        raise ValueError
    return low, high


def validate_catalog(catalog: Any) -> dict[str, Any]:
    """Reject corrupted, unreviewed or ambiguous catalog metadata atomically."""
    try:
        if (
            not isinstance(catalog, dict)
            or set(catalog)
            != {
                "schema_version",
                "corpus_version",
                "source_version",
                "entries",
                "procedures",
            }
            or type(catalog["schema_version"]) is not int
            or catalog["schema_version"] != 2
            or not isinstance(catalog["entries"], list)
            or not catalog["entries"]
        ):
            raise ValueError
        release_tuple(catalog["corpus_version"])
        release_tuple(catalog["source_version"])
        if not isinstance(catalog["procedures"], list) or len(catalog["procedures"]) > 16:
            raise ValueError
        procedures = {}
        for procedure in catalog["procedures"]:
            if (
                set(procedure)
                != {
                    "id",
                    "source",
                    "applicable_versions",
                    "evidence_status",
                    "reviewed_at",
                    "allowed_tools",
                    "max_calls",
                    "translations",
                    "content_sha256",
                }
                or procedure["id"] not in PROCEDURE_TOOLS
                or procedure["id"] in procedures
                or procedure["evidence_status"] != "reviewed_procedure"
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", procedure["reviewed_at"])
                or not _valid_source(procedure["source"])
                or content_hash(procedure) != procedure["content_sha256"]
                or type(procedure["max_calls"]) is not int
                or not 1 <= procedure["max_calls"] <= 4
                or not isinstance(procedure["allowed_tools"], list)
                or not procedure["allowed_tools"]
                or not set(procedure["allowed_tools"]) <= PROCEDURE_TOOLS[procedure["id"]]
                or len(set(procedure["allowed_tools"])) != len(procedure["allowed_tools"])
                or set(procedure["translations"]) != {"en", "zh-Hans"}
            ):
                raise ValueError
            _bounds(procedure["applicable_versions"])
            for translation in procedure["translations"].values():
                if (
                    set(translation)
                    != {"title", "trigger", "required_inputs", "steps", "stop", "verify"}
                    or any(
                        not _text(translation[key], 300)
                        for key in ("title", "trigger", "stop", "verify")
                    )
                    or any(
                        not isinstance(translation[key], list)
                        or not 1 <= len(translation[key]) <= 4
                        or any(not _text(text, 300) for text in translation[key])
                        for key in ("required_inputs", "steps")
                    )
                ):
                    raise ValueError
            procedures[procedure["id"]] = procedure
        # Closed revisions are kept for citations. Bound the live set at every release.
        changes: Counter[tuple[int, ...]] = Counter()
        identifiers = set()
        for entry in catalog["entries"]:
            if not isinstance(entry, dict) or set(entry) != {
                "id",
                "applicable_versions",
                "evidence_status",
                "reviewed_at",
                "supersedes",
                "source",
                "translations",
                "content_sha256",
                "procedure_id",
            }:
                raise ValueError
            identifier = entry["id"]
            if (
                not isinstance(identifier, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", identifier)
                or identifier in identifiers
                or entry["evidence_status"] != "first_party_contract"
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["reviewed_at"])
                or not isinstance(entry["supersedes"], list)
                or len(entry["supersedes"]) > 16
                or any(not _text(old, 64) for old in entry["supersedes"])
                or content_hash(entry) != entry["content_sha256"]
            ):
                raise ValueError
            identifiers.add(identifier)
            low, high = _bounds(entry["applicable_versions"])
            changes[low] += 1
            changes[high] -= 1
            procedure_id = entry["procedure_id"]
            if procedure_id is not None:
                if procedure_id not in procedures:
                    raise ValueError
                start, end = _bounds(procedures[procedure_id]["applicable_versions"])
                if not start <= low < high <= end:
                    raise ValueError
            if not _valid_source(entry["source"]):
                raise ValueError
            if set(entry["translations"]) != {"en", "zh-Hans"}:
                raise ValueError
            for translation in entry["translations"].values():
                if (
                    set(translation) != {"title", "text", "keywords"}
                    or not _text(translation["title"], 160)
                    or not _text(translation["text"], 1200)
                    or not isinstance(translation["keywords"], list)
                    or not 1 <= len(translation["keywords"]) <= 16
                    or any(not _text(word, 64) for word in translation["keywords"])
                ):
                    raise ValueError
        active = 0
        for version in sorted(changes):
            active += changes[version]
            if active > MAX_ACTIVE_TOPICS:
                raise ValueError
        if any(entry["id"] in entry["supersedes"] for entry in catalog["entries"]):
            raise ValueError
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as err:
        raise KnowledgeUnavailable("invalid_knowledge_catalog") from err
    return catalog


def terms(text: str) -> set[str]:
    """English/code tokens and Han bigrams; no model or index dependency."""
    result = set(re.findall(r"[a-z0-9_]+", text.casefold())) - STOP_WORDS
    for phrase in re.findall(r"[\u3400-\u9fff]+", text):
        result.update(phrase[index : index + 2] for index in range(len(phrase) - 1))
    return result


@dataclass(frozen=True, slots=True)
class HelpIndex:
    """Only packaged public text is indexed. Search terms from callers are temporary."""

    catalog: dict[str, Any]
    digest: str
    entry_terms: dict[str, tuple[set[str], set[str]]]


def index_catalog(catalog: dict[str, Any]) -> HelpIndex:
    entry_terms = {}
    for entry in catalog["entries"]:
        texts = entry["translations"].values()
        keywords = terms(" ".join(word for text in texts for word in text["keywords"]))
        prose = terms(" ".join(text["title"] + " " + text["text"] for text in texts))
        entry_terms[entry["id"]] = (keywords, prose)
    digest = hashlib.sha256(json.dumps(catalog, ensure_ascii=False, sort_keys=True).encode())
    return HelpIndex(catalog, digest.hexdigest(), entry_terms)


@lru_cache(maxsize=1)
def load_help_index() -> HelpIndex:
    """Read and index the packaged edition on the first query in HA's executor."""
    try:
        with CATALOG.open("rb") as stream:
            data = stream.read(MAX_CATALOG_BYTES + 1)
        if len(data) > MAX_CATALOG_BYTES:
            raise KnowledgeUnavailable("knowledge_catalog_too_large")
        return index_catalog(validate_catalog(json.loads(data)))
    except (OSError, UnicodeError, ValueError, RecursionError) as err:
        raise KnowledgeUnavailable("knowledge_unavailable") from err


def load_catalog() -> dict[str, Any]:
    """Return the validated edition for release checks and source verification."""
    return load_help_index().catalog


def search_help(
    query: str, language: str, installed_version: str, *, include_procedures: bool = False
) -> dict[str, Any]:
    """Retrieve at most three applicable evidence chunks in a 4 KiB body."""
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 240:
        raise KnowledgeUnavailable("invalid_help_query")
    if type(include_procedures) is not bool:
        raise KnowledgeUnavailable("invalid_help_options")
    index = load_help_index()
    catalog = index.catalog
    version = release_tuple(installed_version)
    language = "zh-Hans" if language.casefold().startswith("zh") else "en"
    query_terms = terms(query)
    requested_title = query.strip().casefold()
    applicable = [
        entry
        for entry in catalog["entries"]
        if release_tuple(entry["applicable_versions"]["min_inclusive"])
        <= version
        < release_tuple(entry["applicable_versions"]["max_exclusive"])
    ]
    retired = {old for entry in applicable for old in entry["supersedes"]}
    exact_titles: list[tuple[int, str, dict[str, Any]]] = []
    ranked: list[tuple[int, str, dict[str, Any]]] = []
    keyword_matches: list[tuple[int, str, dict[str, Any]]] = []
    matched_terms: dict[str, set[str]] = {}
    for entry in applicable:
        if entry["id"] in retired:
            continue
        if any(
            text["title"].casefold() == requested_title for text in entry["translations"].values()
        ):
            exact_titles.append((0, entry["id"], entry))
            continue
        keywords, prose = index.entry_terms[entry["id"]]
        hits = query_terms & keywords
        keyword_hits = len(hits)
        if hits:
            matched_terms[entry["id"]] = hits
        score = 3 * keyword_hits + len(query_terms & prose)
        if score:
            target = keyword_matches if keyword_hits else ranked
            target.append((score, entry["id"], entry))
    # Curated topic keywords distinguish intent from incidental prose mentions.
    # Keep prose-only discovery when no applicable topic has a keyword match.
    ranked = exact_titles or keyword_matches or ranked
    ranked.sort(key=lambda row: (-row[0], row[1]))
    if keyword_matches and not exact_titles:
        # An incidental word such as “location” adds no second intent when the
        # leading topic already matches that word and the requested activity.
        leading = matched_terms[ranked[0][1]]
        ranked = [
            row
            for row in ranked
            if not (len(matched_terms[row[1]]) == 1 and matched_terms[row[1]] < leading)
        ]
    result: dict[str, Any] = {
        "corpus_version": catalog["corpus_version"],
        "corpus_sha256": index.digest,
        "retrieval_contract": "lexical-v2",
        "procedure_contract": "read-workflows-v1",
        "installed_version": installed_version,
        "language": language,
        "matches": [],
        "procedures": [],
        "match_status": "matched"
        if ranked
        else ("no_match" if applicable else "no_applicable_knowledge"),
        "more_available": False,
    }
    procedure_omitted = False
    for _, _, entry in ranked[:3]:
        text = entry["translations"][language]
        match = {
            "source_id": entry["id"],
            "title": text["title"],
            "citation": f"[Source]({entry['source']['url']}) (KB {catalog['corpus_version']})",
            "text": text["text"],
            "source": entry["source"],
            "content_sha256": entry["content_sha256"],
            "applicable_versions": entry["applicable_versions"],
            "evidence_status": entry["evidence_status"],
            "reviewed_at": entry["reviewed_at"],
            "procedure_id": entry["procedure_id"],
        }
        result["matches"].append(match)
        new_procedure = (
            include_procedures
            and entry["procedure_id"] is not None
            and all(row["id"] != entry["procedure_id"] for row in result["procedures"])
        )
        if new_procedure:
            procedure = next(
                row for row in catalog["procedures"] if row["id"] == entry["procedure_id"]
            )
            result["procedures"].append(
                {
                    **{key: value for key, value in procedure.items() if key != "translations"},
                    **procedure["translations"][language],
                    "allowed_tools": [f"ninebot__{key}" for key in procedure["allowed_tools"]],
                    "advisory_only": True,
                }
            )
        if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_HELP_BYTES:
            if new_procedure:
                result["procedures"].pop()
                if (
                    len(result["matches"]) == 1
                    and len(json.dumps(result, ensure_ascii=False).encode()) <= MAX_HELP_BYTES
                ):
                    procedure_omitted = True
                    break
            result["matches"].pop()
            break
    result["more_available"] = procedure_omitted or len(ranked) > len(result["matches"])
    if ranked and not result["matches"]:
        result["match_status"] = "no_match_within_limit"
    return deepcopy(result)

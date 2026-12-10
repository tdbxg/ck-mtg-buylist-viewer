"""Resume language-specific purchase-list pages across the site's series filters."""

import re
import time
import copy
import hashlib
from datetime import timedelta
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

from hareruya_capture import BASE, Document, listing_rows, timestamp
from update_hareruya_prices import fetch

DISCOVERY_URL = f"{BASE}/purchase/search?tags=633"
BLOCKED_HTTP = {401, 403, 429, 451}


LANGUAGE_IDS = {"EN":"2", "JP":"1"}


def parse_languages(value):
    values = value.split(",") if isinstance(value, str) else list(value)
    values = [v.strip().upper() for v in values]
    if values == ["ALL"]:
        return ("EN", "JP")
    if not values or any(v not in LANGUAGE_IDS for v in values):
        raise ValueError("catalog languages must be EN, JP, EN,JP or all")
    return tuple(dict.fromkeys(values))


def partition_language(partition):
    # Every pre-language cursor was an English-only query.
    return partition.get("language", "EN")


def partition_key(partition):
    return f"{partition['id']}|{partition_language(partition)}|{partition.get('foil', 'all')}"


def discover_partitions(html):
    select = next(Document(html).root.find_all(lambda n: n.tag == "select" and n.attrs.get("name") == "cardset"), None)
    if select is None:
        raise ValueError("official series search form missing")
    values = [{"id":n.attrs["value"], "name":n.text(), "nextPage":1}
              for n in select.find_all(lambda n: n.tag == "option" and str(n.attrs.get("value") or "").isdigit())]
    if len({p["id"] for p in values}) != len(values):
        raise ValueError("official series search form repeats a series ID")
    if len(values) < 100:
        raise ValueError("series search form unexpectedly small")
    # Cover the user's SL inventory first, then follow the official series order.
    values.sort(key=lambda p: ("secret lair" not in p["name"].lower(),))
    return {"version":2, "partitions":values, "cursor":0}


def discovery_due(state, at):
    """Refresh the public series list daily, backing off failed reads for 6h."""
    discovery = state.get("discovery", {})
    attempted = discovery.get("lastAttemptAt")
    hours = 6 if discovery.get("error") else 24
    return not attempted or timestamp(at) - timestamp(attempted) >= timedelta(hours=hours)


def merge_discovered_partitions(state, html, at, languages=("EN",)):
    """Append new series without discarding page cursors or completed history."""
    discovered = discover_partitions(html)
    result = copy.deepcopy(state)
    parts = result.setdefault("partitions", [])
    names = {p["id"]: p["name"] for p in discovered["partitions"]}
    known = {p["id"] for p in parts}
    known_languages = {(p["id"], partition_language(p)) for p in parts}
    languages = parse_languages(languages)
    added = []
    for part in parts:
        # A split foil partition keeps its own cursor and previous passes. A
        # disappeared series remains saved and is not interpreted as sold out.
        part["listedInLatestCatalog"] = part["id"] in names
        if part["id"] in names:
            part.update(name=names[part["id"]], catalogLastSeenAt=at)
    for language in languages:
        for part in discovered["partitions"]:
            if (part["id"], language) not in known_languages:
                parts.append({**part, "language":language, "discoveredAt":at, "catalogLastSeenAt":at,
                              "listedInLatestCatalog":True})
                known_languages.add((part["id"], language))
                if part["id"] not in known and part["id"] not in added:
                    added.append(part["id"])
    result.setdefault("cursor", 0)
    result["version"] = 3
    result["discovery"] = {"lastAttemptAt":at, "lastSuccessfulAt":at,
        "sourceUrl":DISCOVERY_URL, "sourceSha256":hashlib.sha256(html.encode("utf-8")).hexdigest(),
        "reportedSeries":len(names), "addedSeries":added,
        "retainedUnlistedSeries":sorted(known - names.keys()), "error":None,
        "refreshIntervalHours":24, "failureBackoffHours":6}
    return result


def coverage(state, at):
    parts = state.get("partitions", [])
    def summarize(values):
        completed = sum(bool(p.get("completedAt")) for p in values)
        recent = sum(bool(p.get("completedAt")) and
                     timedelta(0) <= timestamp(at) - timestamp(p["completedAt"]) < timedelta(hours=24) for p in values)
        return {"complete":False, "partitions":len(values), "everCompletedPartitions":completed,
                "neverCompletedPartitions":len(values)-completed, "completedWithin24Hours":recent,
                "pendingContinuationPartitions":sum(p.get("nextPage", 1)>1 for p in values)}
    languages = sorted({partition_language(p) for p in parts})
    return {"scope":"Purchase listings partitioned by official series, language and optional foil filter",
        "languages":languages, "activeLanguages":state.get("activeLanguages", languages),
        "complete":False, "series":len({p["id"] for p in parts}), **summarize(parts),
        "byLanguage":{language:summarize([p for p in parts if partition_language(p)==language]) for language in languages},
        "discoveredAt":state.get("discovery", {}).get("lastSuccessfulAt"),
        "meaning":"Partition history is cumulative across runs; not a current complete inventory. Each language has independent coverage."}


def partition_url(partition, page):
    params = {"cardset":partition["id"], "language[]":LANGUAGE_IDS[partition_language(partition)], "purchaseFlg":"1", "sort":"price", "order":"DESC", "page":str(page)}
    if "foil" in partition:
        params["foilFlg[]"] = str(partition["foil"])
    return f"{BASE}/purchase/search?{urlencode(params)}"


def page_info(html, series, foil=None, language="EN", current_page=1):
    root = Document(html).root
    if any(root.find_all(lambda n: n.has_class("search_results_exceeded"))):
        raise ValueError("too many results; refine official series/foil filters")
    counter = next(root.find_all(lambda n: n.has_class("count_number")), None)
    total = int(counter.text().replace(",", "")) if counter and re.fullmatch(r"[\d,]+", counter.text()) else None
    pages = [current_page]
    for link in root.find_all(lambda n: n.tag == "a" and "page=" in n.attrs.get("href", "")):
        url = urlsplit(link.attrs["href"])
        q = parse_qs(url.query)
        if url.hostname not in (None, "www.hareruyamtg.com") or url.path != "/ja/purchase/search":
            continue
        languages = [v for key, values in q.items() if re.fullmatch(r"language\[\d*\]", key) for v in values]
        if q.get("cardset") != [str(series)] or languages != [LANGUAGE_IDS[language]]:
            continue
        foils = [v for key, values in q.items() if re.fullmatch(r"foilFlg\[\d*\]", key) for v in values]
        if foil is not None and foils != [str(foil)]:
            continue
        if q.get("page", [""])[0].isdigit():
            pages.append(int(q["page"][0]))
    return {"lastPage":max(pages), "total":total}


def capture(state, page_limit, at, checkpoint=None):
    report = {"pagesAttempted":0, "pagesCompleted":0, "rows":0, "failures":[], "at":at, "pagesAttemptedByLanguage":{}, "pagesCompletedByLanguage":{}, "rowsByLanguage":{}}
    if state.get("blockedUntil") and timestamp(state["blockedUntil"]) > timestamp(at):
        report["blockedUntil"] = state["blockedUntil"]
        report["coverage"] = coverage(state, at)
        state["lastRun"] = report
        return [], state, report
    state.pop("blockedUntil", None)
    rows, visited = {}, set()
    parts = state.get("partitions", [])
    available = {partition_language(p) for p in parts}
    languages = [lang for lang in parse_languages(state.get("activeLanguages", sorted(available) or ["EN"])) if lang in available]
    cursors = state.setdefault("languageCursors", {})
    for language in sorted(available):
        candidates = [i for i,p in enumerate(parts) if partition_language(p)==language]
        start = state.get("cursor", 0) % len(parts)
        index = next((i for i in candidates if i >= start), candidates[0])
        cursors.setdefault(language, partition_key(parts[index]))
    def next_index(index, language):
        return next((index+step)%len(state["partitions"]) for step in range(1,len(state["partitions"])+1)
                    if partition_language(state["partitions"][(index+step)%len(state["partitions"])])==language)
    while report["pagesAttempted"] < page_limit and state.get("partitions"):
        selected = None
        for offset in range(len(languages)):
            turn = (state.get("languageTurn", 0) + offset) % len(languages)
            language = languages[turn]
            cursor = next((i for i,p in enumerate(state["partitions"]) if partition_key(p)==cursors[language]), None)
            if cursor is None:
                cursor = next(i for i,p in enumerate(state["partitions"]) if partition_language(p)==language)
            part = state["partitions"][cursor]
            page = part.get("nextPage", 1)
            token = (partition_key(part), page)
            if token not in visited:
                selected = (cursor, part, page, token, language, turn)
                break
        if selected is None:
            break
        cursor, part, page, token, language, turn = selected
        visited.add(token)
        state["languageTurn"] = (turn + 1) % len(languages)
        url = partition_url(part, page)
        report["pagesAttempted"] += 1
        report["pagesAttemptedByLanguage"][language] = report["pagesAttemptedByLanguage"].get(language,0)+1
        time.sleep(0.8)
        try:
            html = fetch(url)
            info = page_info(html, part["id"], part.get("foil"), language=language, current_page=page)
            found = listing_rows(html)
            if not found and info["total"] != 0:
                raise ValueError("no verified purchase rows or explicit zero-result count")
            if page == 1 and info["total"] and info["total"] > len(found) and info["lastPage"] == 1:
                raise ValueError("result count requires pagination but verified next-page links are missing")
            if any(r["language"] != language for r in found):
                raise ValueError(f"{language} filter returned another language")
            for row in found:
                row["identityEvidence"]["listingUrl"] = url
                rows[(row["productId"], row["language"])] = row
            part.update(lastPage=info["lastPage"], total=info["total"], lastSuccessfulAt=at)
            part["nextPage"] = page + 1
            if page >= info["lastPage"]:
                part.update(nextPage=1, completedAt=at, completedPasses=part.get("completedPasses", 0) + 1)
                state["cursor"] = next_index(cursor, language)
                cursors[language] = partition_key(state["partitions"][state["cursor"]])
            report["pagesCompleted"] += 1
            report["pagesCompletedByLanguage"][language] = report["pagesCompletedByLanguage"].get(language,0)+1
            report["rowsByLanguage"][language] = sum(key[1]==language for key in rows)
            report["rows"] = len(rows)
            if checkpoint and report["pagesCompleted"] % 10 == 0:
                checkpoint(list(rows.values()), state, report)
            if report["pagesCompleted"] % 10 == 0:
                print(f"Purchase catalog: {report['pagesCompleted']}/{page_limit} pages, {len(rows)} verified rows", flush=True)
        except Exception as error:
            report["failures"].append(f"{url}: {type(error).__name__}: {error}")
            part["lastAttemptAt"] = at
            if isinstance(error, HTTPError):
                error.close()
            if isinstance(error, HTTPError) and error.code in BLOCKED_HTTP:
                state["blockedUntil"] = (timestamp(at) + timedelta(hours=6)).isoformat(timespec="seconds")
                report["blockedUntil"] = state["blockedUntil"]
                break
            if isinstance(error, ValueError) and "refine official" in str(error) and "foil" not in part:
                state["partitions"][cursor:cursor + 1] = [
                    {"id":part["id"], "name":part["name"], "language":language, "foil":f, "nextPage":1,
                     "splitFrom":copy.deepcopy(part)} for f in (0, 1)]
                cursors[language] = partition_key(state["partitions"][cursor])
            else:
                # Keep the failed page for the next pass; do not starve other series.
                state["cursor"] = next_index(cursor, language)
                cursors[language] = partition_key(state["partitions"][state["cursor"]])
            if checkpoint:
                checkpoint(list(rows.values()), state, report)
    report["coverage"] = coverage(state, at)
    state["lastRun"] = report
    if checkpoint:
        checkpoint(list(rows.values()), state, report)
    return list(rows.values()), state, report

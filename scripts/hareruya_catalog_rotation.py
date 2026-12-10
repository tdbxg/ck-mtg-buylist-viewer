"""Resume language-specific purchase-list pages across the site's series filters."""

import re
import time
import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit, urljoin

from hareruya_capture import BASE, Document, listing_rows, timestamp, amount
from update_hareruya_prices import fetch

DISCOVERY_URL = f"{BASE}/purchase/search?tags=633"
BLOCKED_HTTP = {401, 403, 429, 451}
EMPTY_RESPONSE_LIMIT = 2 * 1024 * 1024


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
        "meaning":"Partition history is cumulative across runs; not a current complete inventory. Each language has independent coverage.",
        "verifiedCoverage":verified_coverage(state)}


def partition_order(partition):
    value = (partition.get("sort", "price"), partition.get("order", "DESC"))
    if value not in {("price", "DESC"), ("default", "ASC")}:
        raise ValueError("unsupported catalog sort scope")
    return value


def partition_url(partition, page):
    sort, order = partition_order(partition)
    params = {"cardset":partition["id"], "language[]":LANGUAGE_IDS[partition_language(partition)], "purchaseFlg":"1", "sort":sort, "order":order, "page":str(page)}
    if "foil" in partition:
        params["foilFlg[]"] = str(partition["foil"])
    return f"{BASE}/purchase/search?{urlencode(params)}"


def proven_empty_response(error, url, partition, page):
    """A 404 is empty only when the complete official response binds its scope."""
    if error.code != 404:
        return None
    try:
        body = error.read(EMPTY_RESPONSE_LIMIT + 1)
    except Exception as read_error:
        partial = getattr(read_error, "partial", b"")
        error._catalog_response = {"body":partial[:EMPTY_RESPONSE_LIMIT+1] if isinstance(partial, bytes) else b"",
            "complete":False, "readError":type(read_error).__name__}
        error.close()
        return None
    if not isinstance(body, bytes):
        error._catalog_response = {"body":b"", "complete":False, "readError":"MissingResponseBody"}
        error.close()
        return None
    length = error.headers.get("Content-Length") if error.headers else None
    complete = len(body) <= EMPTY_RESPONSE_LIMIT and (length is None or
        (str(length).isdigit() and int(length) == len(body)))
    error._catalog_response = {"body":body, "complete":complete}
    error.close()
    if not complete or page != 1:
        return None
    content_type = (error.headers.get("Content-Type") or "") if error.headers else ""
    if content_type.split(";", 1)[0].strip().lower() != "text/html":
        return None
    expected = normalized_query(urlsplit(partition_url(partition, 1)).query)
    def matching_url(value):
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and parsed.hostname == "www.hareruyamtg.com" and
            parsed.path == "/ja/purchase/search" and not parsed.fragment and
            normalized_query(parsed.query) == expected)
    if not matching_url(url) or not matching_url(error.geturl()):
        return None
    try:
        html = body.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if (not re.search(r"<html\b", html, re.I) or not re.search(r"</head\s*>", html, re.I)
            or not re.search(r"<body\b", html, re.I)
            or not re.search(r"</body\s*>\s*</html\s*>\s*$", html, re.I)):
        return None
    root = Document(html).root
    titles = [n.text() for n in root.find_all(lambda n:n.tag == "title")]
    language = partition_language(partition)
    expected_title = f"{partition['name']}/{language}の買取価格"
    if len(titles) != 1 or titles[0].split("|", 1)[0].strip() != expected_title:
        return None
    headings = [n.text() for n in root.find_all(lambda n:n.tag in ("title", "h1", "h2"))]
    if any(re.search(r"access denied|forbidden|too many requests|request blocked|captcha", text, re.I)
           for text in headings):
        return None
    canonical = [n.attrs.get("href", "") for n in root.find_all(
        lambda n:n.tag == "link" and n.attrs.get("rel") == "canonical")]
    scoped = [value for value in canonical if urlsplit(value).query]
    if not scoped or not all(matching_url(value) for value in scoped):
        return None
    forms = list(root.find_all(lambda n:n.tag == "form" and n.attrs.get("id") == "ec-goodsDetailSearch_submit"))
    if len(forms) != 1:
        return None
    form = forms[0]
    action = urlsplit(urljoin(url, form.attrs.get("action", "")))
    if (form.attrs.get("method", "").lower() != "get" or action.scheme != "https"
            or action.hostname != "www.hareruyamtg.com" or action.path != "/ja/purchase/search"
            or action.query or action.fragment):
        return None
    selects = list(form.find_all(lambda n:n.tag == "select" and n.attrs.get("name") == "cardset"))
    if len(selects) != 1:
        return None
    selected = list(selects[0].find_all(lambda n:n.tag == "option" and "selected" in n.attrs))
    if (len(selected) != 1 or selected[0].attrs.get("value") != str(partition["id"])
            or selected[0].text() != partition["name"]):
        return None
    def checked(name):
        return [n.attrs.get("value") for n in form.find_all(lambda n:n.tag == "input" and
            n.attrs.get("name") == name and "checked" in n.attrs)]
    foil = [str(partition["foil"])] if "foil" in partition else []
    if checked("language[]") != [LANGUAGE_IDS[language]] or checked("foilFlg[]") != foil:
        return None
    active = {}
    for control in form.find_all(lambda n:n.tag in ("input", "select", "textarea", "button")):
        attrs = control.attrs
        name = attrs.get("name")
        if not name or "disabled" in attrs:
            continue
        kind = attrs.get("type", "").lower()
        if kind in ("radio", "checkbox") and "checked" not in attrs:
            continue
        if kind in ("radio", "checkbox") and name not in {
                "language[]", "foilFlg[]", "colorsType", "cardtypesType", "format"}:
            return None
        if kind == "submit" and name in ("search", "search.x"):
            continue
        if control.tag == "select":
            options = [n for n in control.find_all(lambda n:n.tag == "option") if "disabled" not in n.attrs]
            selected_options = [n for n in options if "selected" in n.attrs] or options[:1]
            values = [(n.attrs.get("value") or "") if "value" in n.attrs else n.text() for n in selected_options]
        elif control.tag == "textarea":
            values = [control.text()]
        else:
            values = [attrs.get("value", "on" if kind in ("radio", "checkbox") else "") or ""]
        active.setdefault(name, []).extend(values)
    sort, order = partition_order(partition)
    permitted = {"cardset":[str(partition["id"])], "language[]":[LANGUAGE_IDS[language]],
        "foilFlg[]":foil, "purchaseFlg":["1"], "sort":[sort], "order":[order], "page":["1"],
        "colorsType":["0"], "cardtypesType":["0"]}
    if any(any(value for value in values) and permitted.get(name) != values for name, values in active.items()):
        return None
    counters = [n.text() for n in root.find_all(lambda n:n.has_class("count_number"))]
    messages = [n.text() for n in root.find_all(lambda n:n.has_class("message_"))]
    if (not counters or any(value != "0" for value in counters)
            or not any("お探しのカードは見つかりませんでした。" in value for value in messages)
            or any(root.find_all(lambda n:n.tag == "li" and n.has_class("itemList")))
            or listing_rows(html)):
        return None
    return html, {"kind":"officialEmptyPurchaseListing", "httpStatus":404,
        "completeResponse":True, "bodyBytes":len(body), "wireBodySha256":hashlib.sha256(body).hexdigest(),
        "seriesId":str(partition["id"]), "seriesName":partition["name"], "language":language,
        "foilValues":foil, "requestScope":expected, "canonicalUrl":scoped[0],
        "activeFormValues":{name:values for name,values in active.items() if any(values)},
        "title":titles[0], "reportedTotal":0, "rawItems":0,
        "emptyMessage":"お探しのカードは見つかりませんでした。"}


def page_info(html, series, foil=None, language="EN", current_page=1, sort="price", order="DESC"):
    root = Document(html).root
    if any(root.find_all(lambda n: n.has_class("search_results_exceeded"))):
        raise ValueError("too many results; refine official series/foil filters")
    counters = [n.text() for n in root.find_all(lambda n: n.has_class("count_number"))]
    totals = {int(value.replace(",", "")) for value in counters if re.fullmatch(r"[\d,]+", value)}
    if len(totals) > 1:
        raise ValueError("conflicting official result counts")
    total = next(iter(totals), None) if all(re.fullmatch(r"[\d,]+", value) for value in counters) else None
    expected = {"cardset":[str(series)], "language":[LANGUAGE_IDS[language]],
                "purchaseFlg":["1"], "sort":[sort], "order":[order]}
    if foil is not None:
        expected["foilFlg"] = [str(foil)]
    pages = [current_page]
    for link in root.find_all(lambda n: n.tag == "a" and "page=" in n.attrs.get("href", "")):
        url = urlsplit(link.attrs["href"])
        q = normalized_query(url.query)
        if url.scheme not in ("", "https") or url.hostname not in (None, "www.hareruyamtg.com") or url.path != "/ja/purchase/search":
            continue
        linked_page = q.pop("page", [])
        if q != expected or len(linked_page) != 1:
            continue
        if linked_page[0].isdigit() and int(linked_page[0]) >= 1:
            pages.append(int(linked_page[0]))
    return {"lastPage":max(pages), "total":total}


def normalized_query(query):
    result = {}
    for key, values in parse_qs(query).items():
        if re.fullmatch(r"(?:language|foilFlg)\[\d*\]", key):
            key = key.split("[", 1)[0]
        result.setdefault(key, []).extend(values)
    return result


def digest(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def scope_digest(part):
    return digest(normalized_query(urlsplit(partition_url(part, 1)).query))


def ensure_campaign(state, at):
    """Only the current scope and previous campaign summary are retained."""
    keys = sorted(partition_key(p) for p in state.get("partitions", []))
    signatures = {partition_key(p):scope_digest(p) for p in state.get("partitions", [])}
    campaign = state.get("campaign")
    if campaign is None:
        campaign = {"version":1, "id":digest([at, keys])[:24], "startedAt":at,
                    "initialScopeSha256":digest(signatures), "scopeKeys":keys}
        state["campaign"] = campaign
    # Discovery and foil splits can change the finite scope without resetting
    # any existing page cursor, pass, successful history or language position.
    campaign["scopeKeys"] = keys
    campaign["scopeSignatures"] = signatures
    campaign["scopeSha256"] = digest(signatures)
    campaign["discoverySha256"] = state.get("discovery", {}).get("sourceSha256")
    return campaign


def partition_verified(part, campaign_id):
    proof = part.get("lastVerifiedPass", {})
    return (bool(campaign_id) and proof.get("verified") is True and
        proof.get("campaignId") == campaign_id and proof.get("scopeSha256") == scope_digest(part) and
        not part.get("auditPass") and part.get("lastPassSummary", {}).get("verified") is True and
        part.get("lastPageAttempt", {}).get("status") != "unresolved")


def verified_coverage(state):
    campaign = state.get("campaign", {})
    parts = state.get("partitions", [])
    def summarize(values):
        verified = sum(partition_verified(p, campaign.get("id")) for p in values)
        return {"partitions":len(values), "verifiedPartitions":verified,
                "unresolvedPartitions":len(values)-verified,
                "complete":bool(values) and verified == len(values)}
    result = summarize(parts)
    proven_times = [p["lastVerifiedPass"]["completedAt"] for p in parts if partition_verified(p, campaign.get("id"))]
    return {**result, "campaignId":campaign.get("id"), "startedAt":campaign.get("startedAt"),
        "scopeSha256":campaign.get("scopeSha256"),
        "oldestVerifiedAt":min(proven_times, key=timestamp) if proven_times else None,
        "newestVerifiedAt":max(proven_times, key=timestamp) if proven_times else None,
        "byLanguage":{language:summarize([p for p in parts if partition_language(p)==language])
                      for language in sorted({partition_language(p) for p in parts})},
        "meaning":"A proven continuous pass per public query during this campaign, not an atomic current inventory. Unique directory objects include explicitly identified aggregate exclusions; single-card quotes are counted separately."}


def observed_page(html, found, language):
    """Explain every raw listing object, including deliberate non-card skips."""
    blocks = list(Document(html).root.find_all(lambda n: n.tag == "li" and n.has_class("itemList")))
    ids, excluded = [], 0
    for block in blocks:
        link = next(block.find_all(lambda n: n.tag == "a" and n.has_class("itemName")), None)
        price = next(block.find_all(lambda n: n.has_class("itemDetail__price")), None)
        if link is None:
            continue
        url = urlsplit(urljoin(BASE + "/", link.attrs.get("href", "")))
        identity = re.fullmatch(r"/ja/purchase/detail/(\d+)", url.path)
        langs = parse_qs(url.query).get("lang", [])
        if url.hostname != "www.hareruyamtg.com" or not identity or langs != [language]:
            continue
        ids.append(f"{identity[1]}|{language}")
        if "まとめて買取" in link.text() and price is not None and amount(price.text()) is not None:
            excluded += 1
    return {"rawItems":len(blocks), "parsedItems":len(found), "excludedItems":excluded,
            "unknownItems":len(blocks)-len(found)-excluded, "ids":ids,
            "quoteIds":[f"{r['productId']}|{r['language']}" for r in found]}


def record_page(part, page, html, found, info, at, url, campaign_id, observed=None, empty_evidence=None):
    observed = dict(observed if observed is not None else observed_page(html, found, partition_language(part)))
    signature = scope_digest(part)
    current = part.get("auditPass")
    if page == 1 or current is None or current.get("scopeSha256") != signature:
        current = {"campaignId":campaign_id, "scopeSha256":signature, "startedAt":at,
                   "firstPage":page, "nextExpectedPage":page, "knownLastPage":1 if page == 1 else max(page, part.get("lastPage", page)),
                   "reportedTotal":info["total"], "pages":{}, "seenIds":[], "seenQuoteIds":[], "issues":[]}
        current.update(zip(("sort", "order"), partition_order(part)))
        if page != 1:
            current["issues"].append("missingInitialPages")
        part["auditPass"] = current
    issues = set(current["issues"])
    if page != current["nextExpectedPage"]:
        issues.add("noncontiguousPages")
    if info["total"] is None:
        issues.add("missingTotal")
    elif info["total"] != current["reportedTotal"]:
        issues.add("totalDrift")
    if observed["unknownItems"]:
        issues.add("unknownItems")
    ids, seen = observed.pop("ids"), set(current["seenIds"])
    quote_ids = observed.pop("quoteIds")
    duplicate_count = len(ids) - len(set(ids)) + len(set(ids) & seen)
    if duplicate_count:
        issues.add("duplicateIds")
    receipt = {"page":page, "requestedUrl":url, "httpStatus":200,
               "fetchedAt":datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "bodySha256":hashlib.sha256(html.encode("utf-8")).hexdigest(), "bodyHashEncoding":"decoded-utf8",
               "idsSha256":digest(ids), "reportedTotal":info["total"], "linkedLastPage":info["lastPage"],
               "duplicateItems":duplicate_count, **observed}
    if empty_evidence:
        receipt.update(httpStatus=404, emptyResultEvidence=empty_evidence)
    part["lastPageAttempt"] = receipt
    current["pages"][str(page)] = receipt
    current["seenIds"] = sorted(seen | set(ids))
    current["seenQuoteIds"] = sorted(set(current["seenQuoteIds"]) | set(quote_ids))
    current["knownLastPage"] = max(current["knownLastPage"], info["lastPage"])
    current["nextExpectedPage"] = page + 1
    current["issues"] = sorted(issues)
    part.update(lastPage=current["knownLastPage"], total=info["total"], lastSuccessfulAt=at)
    return current


def finish_pass(part, at):
    current = part.pop("auditPass")
    pages = current["pages"]
    issues = set(current["issues"])
    last = current["knownLastPage"]
    if set(pages) != {str(p) for p in range(1, last+1)}:
        issues.add("noncontiguousPages")
    if current["reportedTotal"] is None or len(current["seenIds"]) != current["reportedTotal"]:
        issues.add("countMismatch")
    summary = {k:v for k,v in current.items() if k not in {"seenIds", "seenQuoteIds", "nextExpectedPage", "issues"}}
    summary.update(completedAt=at, lastPage=last, issues=sorted(issues), verified=not issues,
                   uniqueItems=len(current["seenIds"]), uniqueQuoteItems=len(current["seenQuoteIds"]),
                   uniqueIdsSha256=digest(current["seenIds"]),
                   firstFetchedAt=min(p["fetchedAt"] for p in pages.values()),
                   lastFetchedAt=max(p["fetchedAt"] for p in pages.values()),
                   **{key:sum(p[key] for p in pages.values()) for key in ("rawItems", "parsedItems", "excludedItems", "unknownItems", "duplicateItems")})
    part["lastPassSummary"] = summary
    if summary["verified"]:
        part["lastVerifiedPass"] = copy.deepcopy(summary)
        part.update(completedAt=at, completedPasses=part.get("completedPasses", 0)+1)
    elif (partition_order(part) == ("price", "DESC") and current["firstPage"] == 1
            and issues and issues <= {"duplicateIds", "countMismatch"}
            and set(pages) == {str(p) for p in range(1, last+1)}):
        # Only the next complete pass changes ordering. Keep the failed scope
        # as bounded evidence; neither historical successes nor quotes reset.
        part["sortTransition"] = {"at":at, "from":{"sort":"price", "order":"DESC"},
            "to":{"sort":"default", "order":"ASC"}, "reason":sorted(issues),
            "failedPass":copy.deepcopy(summary)}
        part.update(sort="default", order="ASC")
    # Unproven legacy continuations also reach the natural end of their
    # traversal. They are never silently converted into an audited full pass.
    part["nextPage"] = 1
    return summary["verified"]


def error_receipt(error, url, page):
    receipt = {"page":page, "requestedUrl":url, "status":"unresolved",
               "fetchedAt":datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "error":f"{type(error).__name__}: {error}"}
    if isinstance(error, HTTPError):
        receipt["httpStatus"] = error.code
        try:
            cached = getattr(error, "_catalog_response", None)
            body = cached["body"] if cached else error.read(65537)
            receipt.update(bodyPrefixSha256=hashlib.sha256(body[:65536]).hexdigest(),
                           bodyPrefixBytes=min(len(body), 65536), bodyTruncated=len(body)>65536)
            if cached and cached["complete"]:
                receipt.update(bodySha256=hashlib.sha256(body).hexdigest(), bodyBytes=len(body),
                               bodyHashEncoding="wire-bytes", completeResponse=True)
            if cached and cached.get("readError"):
                receipt["bodyReadError"] = cached["readError"]
            root = Document(body[:65536].decode("utf-8", errors="replace")).root
            title = next(root.find_all(lambda n:n.tag == "title"), None)
            receipt["title"] = title.text()[:300] if title else ""
            receipt["countNodes"] = [n.text()[:100] for n in root.find_all(lambda n:n.has_class("count_number"))][:4]
        except Exception as read_error:
            receipt["bodyReadError"] = type(read_error).__name__
        finally:
            error.close()
    return receipt


def capture(state, page_limit, at, checkpoint=None, max_seconds=None, unfinished_only=False):
    started = time.monotonic()
    if max_seconds is not None and max_seconds < 0:
        raise ValueError("catalog time budget cannot be negative")
    report = {"pagesAttempted":0, "pagesCompleted":0, "rows":0, "failures":[], "at":at, "pagesAttemptedByLanguage":{}, "pagesCompletedByLanguage":{}, "rowsByLanguage":{}}
    if state.get("blockedUntil") and timestamp(state["blockedUntil"]) > timestamp(at):
        report["blockedUntil"] = state["blockedUntil"]
        report["coverage"] = coverage(state, at)
        state["lastRun"] = report
        return [], state, report
    state.pop("blockedUntil", None)
    campaign = ensure_campaign(state, at)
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
        if max_seconds is not None and time.monotonic() - started >= max_seconds:
            report["timeBudgetStopped"] = True
            break
        selected = None
        for offset in range(len(languages)):
            turn = (state.get("languageTurn", 0) + offset) % len(languages)
            language = languages[turn]
            cursor = next((i for i,p in enumerate(state["partitions"]) if partition_key(p)==cursors[language]), None)
            if cursor is None:
                cursor = next(i for i,p in enumerate(state["partitions"]) if partition_language(p)==language)
            # Optional campaign catch-up does not spend its budget refreshing
            # already-proven scopes while other scopes remain unvisited.
            for step in range(len(state["partitions"])):
                index = (cursor + step) % len(state["partitions"])
                part = state["partitions"][index]
                if partition_language(part) != language:
                    continue
                if unfinished_only and partition_verified(part, campaign["id"]):
                    continue
                page = part.get("nextPage", 1)
                token = (partition_key(part), page)
                if token not in visited:
                    selected = (index, part, page, token, language, turn)
                    break
                if not unfinished_only:
                    break
            if selected is not None:
                break
        if selected is None:
            break
        cursor, part, page, token, language, turn = selected
        cursors[language] = partition_key(part)
        visited.add(token)
        state["languageTurn"] = (turn + 1) % len(languages)
        url = partition_url(part, page)
        report["pagesAttempted"] += 1
        report["pagesAttemptedByLanguage"][language] = report["pagesAttemptedByLanguage"].get(language,0)+1
        time.sleep(0.8)
        html = None
        try:
            empty_evidence = None
            try:
                html = fetch(url)
            except HTTPError as error:
                proven = proven_empty_response(error, url, part, page)
                if proven is None:
                    raise
                html, empty_evidence = proven
            part["lastPageAttempt"] = {"page":page, "requestedUrl":url, "httpStatus":404 if empty_evidence else 200,
                "fetchedAt":datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "bodySha256":hashlib.sha256(html.encode("utf-8")).hexdigest(), "bodyHashEncoding":"decoded-utf8"}
            found = listing_rows(html)
            observed = observed_page(html, found, language)
            part["lastPageAttempt"].update({k:v for k,v in observed.items() if k not in {"ids", "quoteIds"}})
            part["lastPageAttempt"]["idsSha256"] = digest(observed["ids"])
            sort, order = partition_order(part)
            info = page_info(html, part["id"], part.get("foil"), language=language, current_page=page,
                             sort=sort, order=order)
            if info["total"] is None:
                raise ValueError("explicit official result count missing")
            if not found and not observed["excludedItems"] and info["total"] != 0:
                raise ValueError("no verified purchase rows or explicit zero-result count")
            if any(r["language"] != language for r in found):
                raise ValueError(f"{language} filter returned another language")
            for row in found:
                row["identityEvidence"]["listingUrl"] = url
                rows[(row["productId"], row["language"])] = row
            report["rowsByLanguage"][language] = sum(key[1]==language for key in rows)
            report["rows"] = len(rows)
            current = record_page(part, page, html, found, info, at, url, campaign["id"], observed=observed, empty_evidence=empty_evidence)
            if page == 1 and info["total"] > observed["rawItems"] and info["lastPage"] == 1:
                current["issues"] = sorted(set(current["issues"]) | {"missingPagination"})
                raise ValueError("result count requires pagination but verified next-page links are missing")
            part["nextPage"] = page + 1
            if page >= current["knownLastPage"]:
                previous_scope = scope_digest(part)
                if not finish_pass(part, at):
                    report.setdefault("unverifiedPasses", []).append({"partition":partition_key(part),
                        "issues":part["lastPassSummary"]["issues"]})
                if scope_digest(part) != previous_scope:
                    ensure_campaign(state, at)
                    report.setdefault("sortTransitions", []).append({"partition":partition_key(part),
                        "fromScopeSha256":previous_scope, "toScopeSha256":scope_digest(part),
                        "nextPage":1, "sort":part["sort"], "order":part["order"]})
                state["cursor"] = next_index(cursor, language)
                cursors[language] = partition_key(state["partitions"][state["cursor"]])
            report["pagesCompleted"] += 1
            report["pagesCompletedByLanguage"][language] = report["pagesCompletedByLanguage"].get(language,0)+1
            if checkpoint and report["pagesCompleted"] % 10 == 0:
                checkpoint(list(rows.values()), state, report)
            if report["pagesCompleted"] % 10 == 0:
                print(f"Purchase catalog: {report['pagesCompleted']}/{page_limit} pages, {len(rows)} verified rows", flush=True)
        except Exception as error:
            report["failures"].append(f"{url}: {type(error).__name__}: {error}")
            part["lastAttemptAt"] = at
            receipt = error_receipt(error, url, page)
            # Preserve hashes/counts of an HTTP200 body whose parser rejected
            # pagination, while keeping only one bounded failed-attempt record.
            prior = part.get("lastPageAttempt", {})
            part["lastPageAttempt"] = {**(prior if html is not None else {}), **receipt}
            if isinstance(error, HTTPError) and error.code in BLOCKED_HTTP:
                state["blockedUntil"] = (timestamp(at) + timedelta(hours=6)).isoformat(timespec="seconds")
                report["blockedUntil"] = state["blockedUntil"]
                break
            if isinstance(error, ValueError) and "refine official" in str(error) and "foil" not in part:
                state["partitions"][cursor:cursor + 1] = [
                    {"id":part["id"], "name":part["name"], "language":language, "foil":f, "nextPage":1,
                     "splitFrom":copy.deepcopy(part)} for f in (0, 1)]
                cursors[language] = partition_key(state["partitions"][cursor])
                ensure_campaign(state, at)
            else:
                # Keep the failed page for the next pass; do not starve other series.
                state["cursor"] = next_index(cursor, language)
                cursors[language] = partition_key(state["partitions"][state["cursor"]])
            if checkpoint:
                checkpoint(list(rows.values()), state, report)
    report["coverage"] = coverage(state, at)
    report["elapsedSeconds"] = round(time.monotonic()-started, 3)
    state["lastRun"] = report
    if checkpoint:
        checkpoint(list(rows.values()), state, report)
    return list(rows.values()), state, report

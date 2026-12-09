"""Read names from retained official titles without changing quote evidence."""

import re
from token_print_identity import english_name_with_japanese_token_label


def title_names(title, language=None):
    """Accept bilingual names, or English-only names explicitly marked EN.

    A language URL/table alone does not turn an unlabelled Japanese title into
    an English name. All quoted faces must parse; malformed partial titles fail.
    """
    title = str(title or "")
    markers = set(re.findall(r"【(EN|JP|JA|FR|DE|IT|ES|PT|RU|KO|KR|CN|ZH|TW|PHY)】", title))
    if language and markers and markers != {language}:
        raise ValueError("product title language conflicts with requested language")
    blocks = re.findall(r"《([^《》]+)》", title)
    if not blocks or title.count("《") != len(blocks) or title.count("》") != len(blocks):
        raise ValueError("complete quoted product name missing from official title")
    english, japanese = [], []
    for block in blocks:
        # A lone slash separates the Japanese and English names. Double
        # slashes belong to an English split-card name and are not that divider.
        split = re.split(r"(?<!/)/(?!/)", block, maxsplit=1)
        if len(split) == 2 and all(part.strip() for part in split):
            ja, en = (part.strip() for part in split)
        elif len(split) == 1 and markers == {"EN"}:
            # This is an explicit product-type label, not a general Japanese
            # transliteration. Final exact-print matching must also prove the
            # official record is a token before accepting this normalized name.
            ja, en = "", english_name_with_japanese_token_label(block) or block.strip()
        else:
            raise ValueError("unverified language or incomplete bilingual product name")
        if not re.search(r"[A-Za-z]", en) or re.search(r"[\u3040-\u30ff\u3400-\u9fff]", en):
            raise ValueError("English product name missing from official title")
        english.append(en); japanese.append(ja)
    return {"name": " // ".join(english),
            "nameJa": " // ".join(japanese) if all(japanese) else ""}


def repair_stored_title_names(row, title=None):
    """Repair the old full-title fallback only; retain all acquisition fields.

    A different nonempty card name is conflicting evidence, not permission to
    replace it. Missing/unlabelled titles and series/number conflicts stay as is.
    """
    title = row.get("variation") or title
    if not isinstance(title, str) or row.get("language") != "EN" or row.get("name") != title:
        return row
    try:
        names = title_names(title, "EN")
    except ValueError:
        return row
    sets = re.findall(r"\[([^\]]+)\]", title)
    if len(sets) != 1 or sets[0] != row.get("set"):
        return row
    evidence_title = (row.get("identityEvidence") or {}).get("title")
    if evidence_title and evidence_title not in (title, title.removeprefix("【EN】")):
        return row
    markers = re.sub(r"《[^》]*》", "", title)
    if len(re.findall(r'\((?:[A-Z0-9]{2,5}-)?\d+[A-Za-z★*\-]*\)', markers)) > 1:
        return row
    from print_treatments import hareruya_treatment
    treatment = hareruya_treatment(title)
    if treatment is None:
        return row
    if row.get('foil') is not None and row.get('foil') is not (treatment != 'nonfoil'):
        return row
    explicit_number = re.search(r"\((\d+[A-Za-z★*\-]*)\)", markers)
    if explicit_number and str(row.get("collectorNumber") or "") != explicit_number[1]:
        return row
    repaired = {**row, **names}
    repaired.setdefault("sourceName", row["name"])
    repaired.setdefault("sourceNameJa", row.get("nameJa"))
    repaired["nameRepairEvidence"] = {"method": "explicitEnglishOfficialTitle",
                                     "title": title, "originalName": row["name"],
                                     "originalNameJa": row.get("nameJa")}
    return repaired

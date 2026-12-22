from hareruya_event_identity import (EventCatalog, GOLD_DIRECTORIES, event_number,
    event_source_required, event_descriptor, event_resolution_key, resolve_event_product,
    event_official_required, event_pair_evidence, revalidate_event_evidence, ck_event_finish,
    event_ck_index, event_ck_claims, event_physical_index, event_conflicting_claims,
    source_identity as event_source_identity)
from hareruya_sld_product_identity import (build_sld_exact_proofs, sld_exact_source_evidence,
    ck_sld_exact_matches, sld_exact_pair_evidence, sld_exact_ck_claims,
    sld_exact_resolution_key, resolve_sld_exact, revalidate_sld_exact_evidence,
    SOURCE_FIELDS as SLD_EXACT_SOURCE_FIELDS, sld_product_number, sld_exact_finish, sld_exact_source_fields, sld_product_evidence_required)
"""Publish lossless source quotes separately from conservative exact-print spreads.

The source snapshots are the inventory. Identity matching enriches those rows;
its failure never removes a positive public quote from the Japan listings.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from itertools import chain
import gzip
import hashlib
import json
import math
import os
import resource
import sys
from pathlib import Path
import re
from urllib.parse import quote_plus

from build_hareruya_opportunities import SPECIAL, NON_ENGLISH
from collect_japan_shops import ALIASES, index_prints, resolve
from hareruya_bulk_prints import read_cards, build_ck_foil_split_proofs, repair_ck_foil_split
from hareruya_promo_identity import (SOURCE_FIELDS as PROMO_SOURCE_FIELDS, ck_promo_evidence,
                                    promo_pair_evidence, revalidate_promo_evidence)
from hareruya_rainbow_identity import (METHOD as RAINBOW_METHOD, SOURCE_FIELDS as RAINBOW_SOURCE_FIELDS,
    hareruya_rainbow_evidence, revalidate_hareruya_rainbow_evidence, ck_rainbow_pair_matches)
from hareruya_category_identity import (CATEGORIES, TARGET_SETS, SOURCE_FIELDS as CATEGORY_SOURCE_FIELDS,
    category_descriptor, category_name_row, category_pair_evidence, revalidate_category_evidence,
    ck_category_finish, category_number, build_category_set_names, with_category_set_name)
from hareruya_surge_identity import (METHOD as SURGE_METHOD, hareruya_surge_evidence,
    revalidate_hareruya_surge_evidence, ck_surge_pair_matches)
from hareruya_sld_star_identity import (METHOD as SLD_STAR_METHOD, hareruya_sld_star_evidence,
    revalidate_hareruya_sld_star_evidence, ck_sld_star_pair_matches, sld_star_target)
from hareruya_catalog_category_identity import (catalog_category_required, catalog_category_descriptor,
    source_identity as directory_source_identity, TARGET_SETS as DIRECTORY_TARGET_SETS,
    catalog_category_pair_evidence, revalidate_catalog_category_evidence, ck_catalog_category_matches)
from hareruya_30a_identity import (TARGET_SETS as THIRTIETH_SETS, thirtieth_source_scope,
    thirtieth_descriptor, thirtieth_source_identity, thirtieth_name_row, thirtieth_official_required,
    thirtieth_pair_evidence, revalidate_thirtieth_evidence, ck_thirtieth_matches)
from hareruya_named_product_identity import (TARGET_SETS as NAMED_PRODUCT_SETS,
    named_source_scope, named_descriptor, source_identity as named_source_identity,
    named_number, named_pair_evidence, revalidate_named_evidence, ck_named_finish, proven_other_list_product, named_official_required, ampersand_number_group, named_physical_index, named_conflicting_claims)
from cardrush_health import source_health
from match_cardrush_buylist import parse_name, set_code, number
from build_hareruya_opportunities import card_name_keys, name_key, hareruya_identity
from japan_retail import load_snapshots, resolve_cardrush, retail_summary, stock_state
from stream_snapshot import snapshot_parts
from hareruya_titles import repair_stored_title_names
from secret_lair_identity import (with_secret_lair_aliases, official_variation_aliases,
                                  strip_official_variation_names)
from token_print_identity import token_print_evidence
from print_treatments import (SUPPORTED_TREATMENTS, hareruya_treatment, ck_treatment,
                              official_treatment_supported, scryfall_finish, ck_print_number_conflict,
                              dbl_product_evidence, STRICT_NAMED_TREATMENTS)

from hareruya_catalog_product_identity import (TARGET_SETS as CATALOG_PRODUCT_SETS,
    catalog_product_source_scope, catalog_product_descriptor, catalog_product_number,
    catalog_product_official_required, catalog_product_pair_evidence, resolve_catalog_product,
    ck_catalog_product_finish, catalog_product_physical_index, catalog_product_conflicting_claims,
    revalidate_catalog_product_evidence, source_identity as catalog_product_source_identity)

from hareruya_numbered_product_identity import (TARGET_SETS as NUMBERED_PRODUCT_SETS,
    numbered_product_source_scope, numbered_product_descriptor, numbered_product_official_required,
    numbered_product_pair_evidence, resolve_numbered_product, ck_numbered_product_finish,
    numbered_ck_claim_index, numbered_ck_conflicting_claims, revalidate_numbered_product_evidence,
    source_identity as numbered_product_source_identity)
from hareruya_promo_identity import CK_SET_SUFFIX_SETS

ROOT = Path(__file__).resolve().parents[1]
CARD_FIELDS = ('name', 'nameJa', 'cn', 'set', 'rawSet', 'collectorNumber', 'language',
               'foil', 'finish', 'image', 'scryfallId', 'productType', 'condition',
               'conditionRaw', 'unit', 'sourceProductId', 'matchStatus', 'cnSource', 'productTypeEvidence', 'sourceLanguage', 'languageStatus', 'treatmentEvidence', 'variant', 'promoEvidence', 'categoryEvidence', 'hareruyaIdentityRepairEvidence')
CARD_FIELDS += ('catalogCategoryEvidence',)


def read(name, root=None, default=None):
    path = Path(root or ROOT) / name
    if not path.exists() and default is not None: return default
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as stream:
        return json.load(stream)


# The quote join consumes only these fields. Preserve field presence (including
# explicit None) and input order; never discard a card row/duplicate identity.
CK_FIELDS = ('scryfallId', 'name', 'ckName', 'cn', 'foil', 'variation', 'edition', 'sku',
             'scryfallSet', 'collectorNumber', 'conditions', 'cashUsd', 'qtyBuying', 'ckUrl',
             'sourceScryfallId', 'sourceCollectorNumber', 'sourceScryfallSet', 'ckIdentityRepairEvidence')


def read_ck_snapshot(path, default=None):
    """Parse a full CK gzip object without materializing the giant JSON string
    or the unused card fields. Exhaust the stream so late corruption fails.
    """
    path = Path(path)
    if not path.exists() and default is not None:
        return default
    result = {'cards': []}
    count = None
    for part, value in snapshot_parts(path, array_field='cards'):
        if part == 'item':
            row = {key: value[key] for key in CK_FIELDS if key in value}
            if isinstance(row.get('conditions'), dict):
                row['conditions'] = {key: row['conditions'][key] for key in ('nm_price', 'nm_qty') if key in row['conditions']}
            result['cards'].append(row)
        elif part == 'items_count':
            count = value
        elif part == 'meta':
            result['meta'] = value
    if count != len(result['cards']) or not isinstance(result.get('meta'), dict):
        raise ValueError('Invalid CK snapshot')
    return result


def restore_authoritative_titles(light, path):
    """Recover metadata omitted by the compact payload from the SAME snapshot.

    Never substitute an old identity proof for a current source title. Require
    source identity, quotes, inventory and acquisition fields to agree; apply
    additions only after the entire authoritative stream has been validated.
    """
    from hareruya_storage import resolve_capture_path
    path = resolve_capture_path(path)
    if not path.exists(): return light
    fields = ('name', 'nameJa', 'set', 'collectorNumber', 'foil', 'buy', 'sale',
              'stock', 'saleStock', 'retailVerified', 'buyCapturedAt', 'capturedAt',
              'saleCapturedAt', 'captureError', 'saleCaptureError', 'buyUrl', 'saleUrl')
    wanted = defaultdict(list)
    for row in light['items']:
        if row.get('language') == 'EN' and (not row.get('variation') or
                ((catalog_category_required(row) or thirtieth_source_scope(row) or named_source_scope(row) or catalog_product_source_scope(row) or numbered_product_source_scope(row) or event_source_required(row)) and 'identityEvidence' not in row)):
            wanted[(str(row['productId']), row['language'])].append(row)
    additions, seen = {}, set()
    metadata = None
    for kind, source in snapshot_parts(path, compressed=path.suffix == '.gz'):
        if kind == 'meta': metadata = source
        if kind != 'item': continue
        identity = (str(source.get('productId')), source.get('language'))
        if identity not in wanted: continue
        if identity in seen:
            additions.pop(identity, None)
            continue
        seen.add(identity)
        candidates = wanted[identity]
        if len(candidates) != 1 or not isinstance(source.get('variation'), str) or not source['variation']: continue
        compact = candidates[0]
        if (all(compact.get(field) == source.get(field) for field in fields)
                and (not compact.get('variation') or compact['variation'] == source['variation'])):
            extra = {} if compact.get('variation') else {'variation': source['variation']}
            if (catalog_category_required(source) or thirtieth_source_scope(source) or named_source_scope(source) or catalog_product_source_scope(source) or numbered_product_source_scope(source) or event_source_required(source)) and 'identityEvidence' not in compact and source.get('identityEvidence'):
                extra['identityEvidence'] = source['identityEvidence']
            additions[identity] = extra
    if (not isinstance(metadata, dict) or not metadata.get('generatedAt')
            or metadata.get('generatedAt') != light.get('meta', {}).get('generatedAt')):
        raise ValueError('Authoritative Hareruya title snapshot does not match compact snapshot time')
    return {**light, 'items': [
        {**row, **additions[(str(row['productId']), row['language'])]}
        if (str(row['productId']), row.get('language')) in additions
        else row for row in light['items']]}


def profile(phase, **counts):
    """Optional phase telemetry only; disabled on normal production runs."""
    if os.environ.get('MTG_BUILD_PROFILE') != '1':
        return
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform.startswith('linux'): peak *= 1024
    print(json.dumps({'phase': phase, 'peak_rss_bytes': peak, **counts}), file=sys.stderr, flush=True)


def encoded_records(value, encoder):
    """Use the C encoder per record, bounding memory by the largest record.

    iterencode on a whole market walks every scalar in Python. The public
    documents have a small header and large top-level record arrays, so their
    framing can be streamed while each record uses the normal fast encoder.
    Encoding singleton objects also preserves JSON's numeric-key semantics.
    """
    if isinstance(value, dict):
        yield b'{'
        for index, (name, part) in enumerate(value.items()):
            if index: yield b','
            if isinstance(part, (list, tuple)):
                yield encoder.encode({name: []})[1:-2].encode('utf-8')
                for row_index, row in enumerate(part):
                    if row_index: yield b','
                    yield encoder.encode(row).encode('utf-8')
                yield b']'
            else:
                yield encoder.encode({name: part})[1:-1].encode('utf-8')
        yield b'}'
    elif isinstance(value, (list, tuple)):
        yield b'['
        for index, row in enumerate(value):
            if index: yield b','
            yield encoder.encode(row).encode('utf-8')
        yield b']'
    else:
        yield encoder.encode(value).encode('utf-8')


def write(name, value, root=None):
    """Atomically export without allocating a second full JSON document.

    The combined market can exceed a gigabyte before compression. Keep the
    UTF-8 buffer bounded while preserving strict JSON and deterministic gzip.
    """
    path = Path(root or ROOT) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    def emit(stream):
        buffer = bytearray()
        for chunk in encoded_records(value, encoder):
            buffer.extend(chunk)
            if len(buffer) >= 1024 * 1024:
                stream.write(buffer); buffer.clear()
        if buffer: stream.write(buffer)
    try:
        with temp.open('wb') as stream:
            if path.suffix == '.gz':
                with gzip.GzipFile(filename='', mode='wb', fileobj=stream, compresslevel=6, mtime=0) as zipped:
                    emit(zipped)
            else:
                emit(stream)
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def write_items(name, rows, root=None):
    """Write an iterable as the same compact JSON items array, without a list."""
    path = Path(root or ROOT) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    count = quotes = 0
    try:
        with temp.open('wb') as stream, gzip.GzipFile(filename='', mode='wb', fileobj=stream, compresslevel=6, mtime=0) as zipped:
            buffer = bytearray()
            def emit(chunk):
                buffer.extend(chunk)
                if len(buffer) >= 1024 * 1024:
                    zipped.write(buffer); buffer.clear()
            emit(b'{"items":[')
            for row in rows:
                if count: emit(b',')
                emit(encoder.encode(row).encode('utf-8'))
                count += 1
                quotes += len(row.get('quotes', []))
            emit(b']}')
            if buffer: zipped.write(buffer)
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return count, quotes


def fresh(value, at, hours=24):
    try:
        then = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if then.tzinfo is None: return False
        return 0 <= (datetime.fromisoformat(at) - then).total_seconds() <= hours * 3600
    except (TypeError, ValueError, AttributeError): return False


def hareruya_coverage_metadata(meta, at):
    """Only a closed current EN+JP campaign proves public-directory coverage.

    This says nothing about simultaneous inventory or quote freshness; each
    retained price keeps its own original observation time.
    """
    partial={'status':'partial','coverageStatus':'partial',
             'coverage':'已保留公开目录报价；本轮逐页核验尚未完成，含历史报价及各自原采集时间'}
    coverage=meta.get('catalogCoverage')
    if not isinstance(coverage,dict):return partial
    proof=coverage.get('verifiedCoverage')
    if not isinstance(proof,dict):return partial
    def counts(group, complete=False):
        if not isinstance(group,dict):return False
        values=[group.get(k) for k in ('partitions','verifiedPartitions','unresolvedPartitions')]
        if any(type(v) is not int for v in values):return False
        total,verified,unresolved=values
        return (total>0 and verified>=0 and unresolved>=0 and verified+unresolved==total
                and (not complete or group.get('complete') is True and verified==total and unresolved==0))
    if counts(proof):
        partial['coverage']=(f"本轮已逐页核验 {proof['verifiedPartitions']}/{proof['partitions']} 个公开分类；"
                             '仍含历史报价，价格和库存保留各自原采集时间')
    if not counts(proof,True):return partial
    rotation=meta.get('catalogRotation')
    campaign=rotation.get('campaign') if isinstance(rotation,dict) else None
    if (not isinstance(campaign,dict) or any(proof.get(k)!=campaign.get(k)
            for k in ('startedAt','scopeSha256')) or proof.get('campaignId')!=campaign.get('id')):return partial
    languages=proof.get('byLanguage')
    declared=coverage.get('byLanguage')
    if (not isinstance(languages,dict) or set(languages)!={'EN','JP'}
            or coverage.get('languages')!=['EN','JP'] or not isinstance(declared,dict)
            or set(declared)!={'EN','JP'} or type(coverage.get('partitions')) is not int
            or coverage['partitions']!=proof['partitions']):return partial
    for lang in ('EN','JP'):
        group=languages[lang];original=declared[lang]
        if (not counts(group,True) or not isinstance(original,dict)
                or type(original.get('partitions')) is not int
                or original['partitions']!=group['partitions']):return partial
    if sum(v['partitions'] for v in languages.values())!=proof['partitions']:return partial
    scope_keys=campaign.get('scopeKeys')
    signatures=campaign.get('scopeSignatures')
    if (not isinstance(scope_keys,list) or not scope_keys
            or any(not isinstance(key,str) or not re.fullmatch(r'[1-9]\d*\|(EN|JP)\|(all|0|1)',key) for key in scope_keys)
            or len(set(scope_keys))!=len(scope_keys) or len(scope_keys)!=proof['partitions']
            or not isinstance(signatures,dict) or set(signatures)!=set(scope_keys)
            or any(not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{64}',value) for value in signatures.values())):return partial
    if any(sum(key.split('|')[1]==lang for key in scope_keys)!=languages[lang]['partitions'] for lang in ('EN','JP')):return partial
    scope_hash=hashlib.sha256(json.dumps(signatures,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()
    if scope_hash!=proof.get('scopeSha256'):return partial
    if (not re.fullmatch(r'[0-9a-f]{24}',str(proof.get('campaignId') or ''))
            or not re.fullmatch(r'[0-9a-f]{64}',str(proof.get('scopeSha256') or ''))):return partial
    try:
        times=[datetime.fromisoformat(value.replace('Z','+00:00')) for value in
               (proof['startedAt'],proof['oldestVerifiedAt'],proof['newestVerifiedAt'],at)]
        if any(value.tzinfo is None for value in times) or times!=sorted(times):return partial
    except (ValueError,TypeError,AttributeError,KeyError):return partial
    return {'status':'ok','coverageStatus':'publicCatalogComplete',
            'coverage':'本轮已逐页核验英日全部公开分类；仍含历史报价，价格和库存保留各自原采集时间'}


def quote_fresh(offer, at, hours=24):
    document_date = offer.get('sourceDocumentDate')
    document_fresh = not document_date or (isinstance(document_date, str) and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', document_date)) and fresh(document_date + 'T00:00:00+09:00', at, hours))
    return not offer.get('failed') and fresh(offer.get('capturedAt'), at, hours) and document_fresh


def key(sid, foil, lang, finish=None):
    if finish and finish not in ('foil', 'nonfoil'):
        if finish not in SUPPORTED_TREATMENTS:
            raise ValueError('Unsupported treatment has no canonical print key')
        return f'{sid}|t:{finish}|{lang}'
    if foil is None: raise ValueError('Unknown finish has no canonical print key')
    return f'{sid}|{int(foil)}|{lang}'


def ck_finish_from_reference(row, reference=None):
    reference = reference or {}
    if event_official_required(reference.get('treatmentPrint')):
        return ck_event_finish(row, reference['treatmentPrint'])
    if numbered_product_official_required(reference.get('treatmentPrint')):
        return ck_numbered_product_finish(row, reference['treatmentPrint'])
    if catalog_product_official_required(reference.get('treatmentPrint')):
        return ck_catalog_product_finish(row, reference['treatmentPrint'])
    if named_official_required(reference.get('treatmentPrint')):
        return ck_named_finish(row, reference['treatmentPrint'])
    if thirtieth_official_required(reference.get('treatmentPrint')):
        return 'nonfoil' if ck_thirtieth_matches(row, reference['treatmentPrint']) else None
    if reference.get('catalogCategoryRequired'):
        return ('foil' if row.get('foil') else 'nonfoil') if ck_catalog_category_matches(row, reference.get('treatmentPrint')) else None
    if reference.get('sldExactProof'):
        proof = reference['sldExactProof']
        return sld_exact_finish(row, proof)
    if reference.get('sldStarSplitProof'):
        proof = reference['sldStarSplitProof']
        return proof['finish'] if ck_sld_star_pair_matches(row, proof) else None
    if reference.get('rainbowSplitProof'):
        return 'foil' if ck_rainbow_pair_matches(row, reference['rainbowSplitProof']) else None
    if reference.get('surgeSplitProof'):
        return 'surgefoil' if ck_surge_pair_matches(row, reference['surgeSplitProof']) else None
    exact = reference.get('treatmentPrint') or {}
    if exact.get('set') in TARGET_SETS:
        category = ck_category_finish(row, exact)
        if category or exact.get('set') != 'dbl' or row.get('foil') is not True:
            return category
    if set(exact.get('promo_types') or []) & {'prerelease', 'promopack'}:
        if reference.get('promoUnique') is not True: return None
        promo = ck_promo_evidence(row, exact)
        return promo['finish'] if promo else None
    markers = strip_official_variation_names(row.get('variation', ''), reference.get('variationAliases', []))
    return ck_treatment({**row, 'variation': markers}, reference.get('treatmentPrint'))


def recent_ck_compatible(row, recent, reference=None):
    """Identity-only part of the existing recent quote validation."""
    if recent and all(recent.get(k) == row.get(k) for k in ('sku', 'scryfallId', 'foil')):
        if NON_ENGLISH.search(recent.get('edition', '') + ' ' + recent.get('variation', '')):
            return False
        treatment = ck_finish_from_reference(row, reference)
        if treatment is None or ck_finish_from_reference(recent, reference) != treatment:
            return False
        reference = reference or {}
        exact = reference.get('treatmentPrint') or {}
        # Identity validation must use this newly observed row before its
        # price/stock fields can replace an older observation. Otherwise a
        # conflicting recent name would disappear during the field merge.
        if exact.get('set') not in TARGET_SETS or treatment in STRICT_NAMED_TREATMENTS:
            names = reference.get('names') or set()
            if names and (name_key(recent.get('name')) not in names
                          or (recent.get('ckName') and name_key(recent['ckName']) not in names)):
                return False
        if any(row.get(k) is not None and recent.get(k) is not None and row.get(k) != recent.get(k)
               for k in ('scryfallSet', 'collectorNumber')):
            return False
        return True
    return False


def newer_ck_quote(row, old_meta, recent, recent_meta, reference=None):
    observed = old_meta['generatedAt']; source_time = old_meta.get('cardKingdomCreatedAt')
    if recent_ck_compatible(row, recent, reference):
        newer = recent_meta.get('capturedAt')
        if fresh(observed, newer, 24 * 365):
            row = {**row, **{k: recent[k] for k in ('conditions', 'cashUsd', 'qtyBuying') if k in recent}}
            observed, source_time = newer, recent_meta.get('sourceCreatedAtRaw')
    return row, observed, source_time


CK_HARERUYA_COMPARISON_MIN_RATIO = 0.95


def ck_hareruya_price_eligible(sale_price, buy_price):
    """Compare published four-decimal JPY amounts without boundary rounding."""
    try:
        sale_value, buy_value = Decimal(str(sale_price)), Decimal(str(buy_price))
        return (sale_value.is_finite() and buy_value.is_finite() and sale_value > 0
                and buy_value > 0 and buy_value * 100 >= sale_value * 95)
    except (InvalidOperation, ValueError, TypeError):
        return False


def ck_hareruya_comparison(card, sale, buy, at, fx_fresh):
    return opportunity(card, sale, buy, at, fx_fresh, ck_hareruya_near_cost=True)


def opportunity(card, sale, buy, at, fx_fresh, *, ck_hareruya_near_cost=False):
    if ck_hareruya_near_cost and (sale.get('store') != 'ck' or buy.get('store') != 'hareruya'
            or any(q.get('language') != 'EN' or q.get('condition') != 'NM' for q in (sale, buy))):
        return None
    if any(q.get('quoteConflict') or q.get('opportunityExcludedReason') == 'conflictingQuotes' for q in (sale, buy)):
        return None
    if any(x.get('productType') != 'card' for x in (card, sale, buy)): return None
    if sale['store'] == buy['store'] or not sale['verified'] or not buy['verified']: return None
    if not sale.get('scryfallId') or sale['language'] not in ('EN', 'JP'): return None
    if sale['finish'] not in SUPPORTED_TREATMENTS: return None
    if sale['finish'] not in ('foil', 'nonfoil') and any(
            not x.get('treatmentEvidence') or x['treatmentEvidence'].get('treatment') != sale['finish']
            for x in (sale, buy)): return None
    if any(sale.get(k) != buy.get(k) for k in ('language', 'finish', 'scryfallId')): return None
    if {sale['store'], buy['store']} == {'ck', 'hareruya'} and any(q.get('sldExactEvidence') for q in (sale, buy)):
        if not all(q.get('sldExactEvidence') for q in (sale, buy)): return None
        left, right = sale['sldExactEvidence'], buy['sldExactEvidence']
        if any(left.get(k) != right.get(k) for k in ('scryfallId', 'finish', 'sourceRow', 'ckSource')): return None
    if {sale['store'], buy['store']} == {'ck', 'hareruya'} and any(q.get('eventEvidence') for q in (sale, buy)):
        if not all(q.get('eventEvidence') for q in (sale, buy)): return None
        if any(sale['eventEvidence'].get(k) != buy['eventEvidence'].get(k)
               for k in ('scryfallId', 'finish', 'hareruya', 'ck')): return None
    if any(q.get('promoEvidence') for q in (sale, buy)):
        if not all(q.get('promoEvidence') for q in (sale, buy)): return None
        if any(sale['promoEvidence'].get(k) != buy['promoEvidence'].get(k)
               for k in ('promoType', 'scryfallId', 'finish')): return None
    if any(q.get('categoryEvidence') for q in (sale, buy)):
        if not all(q.get('categoryEvidence') for q in (sale, buy)): return None
        if any(sale['categoryEvidence'].get(k) != buy['categoryEvidence'].get(k)
               for k in ('category', 'scryfallId', 'finish')): return None
    range_grade = sale['condition'] == 'NM_RANGE' and sale['store'] == 'cardrush' and sale.get('retailSource') is True and sale.get('conditionRaw') == 'NM～NM-'
    if (sale['condition'] != 'NM' and not range_grade) or buy['condition'] != 'NM': return None
    if ck_hareruya_near_cost:
        if not ck_hareruya_price_eligible(sale['priceJpy'], buy['priceJpy']): return None
    elif sale['priceJpy'] <= 0 or buy['priceJpy'] <= sale['priceJpy']: return None
    reasons = []
    for label, offer in [('售价', sale), ('回收价', buy)]:
        hours = 6 if offer['store'] == 'ck' else 24
        if not quote_fresh(offer, at, hours): reasons.append(label + '需重新核价')
        if offer.get('failed'): reasons.append(label + '采集异常')
    if stock_state(sale) == 'unknown': reasons.append('库存待确认')
    elif stock_state(sale) == 'out_of_stock': reasons.append('当前缺货')
    if sale['condition'] == 'NM_RANGE': reasons.append('销售品相为 NM～NM-，回收需验品')
    if sale.get('retailSource') and sale.get('taxIncluded') is not True: reasons.append('售价税费需核对')
    if buy.get('quantity') == 0: return None
    if not fx_fresh and (sale['store'] == 'ck' or buy['store'] == 'ck'): reasons.append('汇率需更新')
    offer_id = card['key'] + '|' + sale['store'] + '|' + buy['store']
    if sale.get('retailSource'): offer_id += '|' + sale['sourceProductId']
    return {'id': offer_id,
            **{field: card.get(field) for field in CARD_FIELDS}, 'sale': sale, 'buy': buy,
            **({'anniversaryEvidence': card['anniversaryEvidence']} if card.get('anniversaryEvidence') else {}),
            **({'namedProductEvidence': card['namedProductEvidence']} if card.get('namedProductEvidence') else {}),
            **({'eventEvidence': card['eventEvidence']} if card.get('eventEvidence') else {}),
            **({'numberedProductEvidence': card['numberedProductEvidence']} if card.get('numberedProductEvidence') else {}),
            **({'catalogProductEvidence': card['catalogProductEvidence']} if card.get('catalogProductEvidence') else {}),
            **({'sldExactEvidence': card['sldExactEvidence']} if card.get('sldExactEvidence') else {}),
            'grossJpy': round(buy['priceJpy'] - sale['priceJpy'], 2),
            'status': 'recentInStock' if not reasons else 'review', 'reasons': reasons}


def condition(raw, default='unknown'):
    text = str(raw or '').strip(' 〔〕[]【】').upper()
    if not text: return default
    if text in ('NM', 'M', 'MINT', 'NEAR MINT'): return 'NM'
    if text in ('NM-', 'EX+', 'EX', 'SP', 'MP', 'LP', 'PLD', 'HP', 'PLAYED'): return 'PLD'
    if text in ('PR', 'POOR', 'DAMAGED', 'DMG') or '傷' in text: return 'DAMAGED'
    if 'SIGNED' in text or 'サイン' in text: return 'SIGNED'
    return 'unknown'


def product_classification(row):
    """Prefer structured product type; require packaging phrases in fallback.

    A card named Booster Tutor or Teferi's Puzzle Box is not packaging.
    Neither a standalone BOX/promo marker nor the Japanese character 箱 is
    sufficient evidence of a sealed product.
    """
    declared = row.get('productType')
    title = str(row.get('rawName') or row.get('name') or row.get('nameJa') or '')
    box_prefix = bool(re.match(r'^\s*(?:【[^】]*】\s*)*\d+\s*BOX\b', title, re.I))
    if declared in ('card', 'sealed'):
        if declared == 'sealed' and box_prefix: return 'sealed', 'box', 'Explicit BOX quantity prefix in source product name'
        return declared, row.get('unit') or ('card' if declared == 'card' else 'product'), 'Explicit source product type'
    if row.get('is_box') is True: return 'sealed', 'box', 'Explicit source is_box=true'
    if box_prefix: return 'sealed', 'box', 'Explicit BOX quantity prefix in source product name'
    category = str(row.get('product_category') or row.get('category') or '').strip().lower()
    if category in ('sealed', 'booster box', 'booster pack'):
        return 'sealed', {'booster box': 'box', 'booster pack': 'pack'}.get(category, 'product'), 'Explicit source product category'
    text = ' '.join(str(row.get(k) or '') for k in ('rawName', 'name', 'nameJa'))
    # Edition/promo annotations describe a single card's provenance, not the
    # sale unit. Keep packaging phrases in the actual product title only.
    text = re.sub(r'【[^】]*】', '', text)
    text = re.sub(r'(?:ブースター[・\s]*)?(?:BOX|ボックス)(?:購入)?特典|\bbooster\s+box\s+promo\b', '', text, flags=re.I)
    if re.search(r'(?:ブースター|スターター|ディスプレイ)[・\s]*(?:BOX|ボックス|箱)|\b(?:booster|display|starter)\s+box(?:es)?\b', text, re.I):
        return 'sealed', 'box', 'Explicit booster/display box expression in source product name'
    if re.search(r'ブースター[・\s]*パック|\bbooster\s+pack(?:s)?\b', text, re.I):
        return 'sealed', 'pack', 'Explicit booster pack expression in source product name'
    if re.search(r'[（(]1\s*パック[)）]', text) and 'ブースター' in text:
        return 'sealed', 'pack', 'Explicit one-pack booster quantity in source product name'
    if re.search(r'構築済みデッキ|スターター[・\s]*(?:キット|セット|パック)|統率者デッキ[「『]|プレリリース[・\s]*(?:パック|キット)|\b(?:starter|commander)\s+deck\b', text, re.I):
        return 'sealed', 'product', 'Explicit packaged deck/kit expression in source product name'
    if re.search(r'《[^》]*\bBundle\b[^》]*》', text, re.I) and re.search(r'英語版|日本語版', text):
        return 'sealed', 'product', 'Explicit packaged Bundle title with edition language'
    return 'card', 'card', 'Source single-card listing; no explicit packaging expression'


def packaging_languages(text):
    named = {'英語版': 'EN', '日本語版': 'JP', 'フランス語版': 'FR', 'ドイツ語版': 'DE',
             'イタリア語版': 'IT', 'スペイン語版': 'ES', 'ポルトガル語版': 'PT', 'ロシア語版': 'RU',
             '韓国語版': 'KO', '中国語版': 'ZH', '簡体字中国語版': 'ZH-CN', '繁体字中国語版': 'ZH-TW',
             '中国語簡体字版': 'ZH-CN', '中国語繁体字版': 'ZH-TW', 'ファイレクシア語版': 'PHY'}
    codes = {'EN': 'EN', 'JP': 'JP', 'JA': 'JP', 'FR': 'FR', 'DE': 'DE', 'IT': 'IT', 'ES': 'ES',
             'PT': 'PT', 'RU': 'RU', 'KO': 'KO', 'KR': 'KO', 'ZH': 'ZH', 'CN': 'ZH-CN', 'TW': 'ZH-TW', 'PHY': 'PHY'}
    pattern = '|'.join(re.escape(k) for k in sorted(named, key=len, reverse=True))
    langs = {named[m.group()] for m in re.finditer(pattern, text)}
    langs.update(codes[m.group(1).upper()] for m in re.finditer(r'【(' + '|'.join(codes) + r')】', text, re.I))
    # Unsupported explicit language text must not inherit a stale JP search
    # locale. Recognized language phrases are removed before this check.
    unsupported = bool(re.search(r'[一-鿿ァ-ヶー]+語版', re.sub(pattern, '', text)))
    return langs, unsupported


def normalize(row):
    result = dict(row)
    kind, unit, evidence = product_classification(result)
    result['productType'] = kind; result['unit'] = unit
    result.setdefault('productTypeEvidence', evidence)
    result.setdefault('condition', 'NM' if result['productType'] == 'card' else 'unknown')
    result.setdefault('conditionRaw', '')
    result.setdefault('sourceProductId', str(result.get('id') or result.get('productId') or ''))
    result['sourceProductId'] = str(result['sourceProductId'])
    result.setdefault('language', 'unknown'); result.setdefault('foil', None)
    result.setdefault('finish', 'not_applicable' if result['productType'] == 'sealed' else ('unknown' if result['foil'] is None else 'foil' if result['foil'] else 'nonfoil'))
    if result['finish'] not in ('foil', 'nonfoil'): result['foil'] = None
    result.setdefault('matchStatus', 'unmatched')
    if kind == 'sealed':
        result.update(condition='unknown', finish='unknown', foil=None, identityResolved=False, matchStatus='sealedProduct')
        if result.get('scryfallId'): result['sourceScryfallId'] = result.pop('scryfallId')
        text = ' '.join(str(result.get(k) or '') for k in ('rawName', 'name', 'nameJa'))
        langs, unsupported = packaging_languages(text)
        if (langs or unsupported) and result.get('languageStatus') != 'conflictingSourceLanguages':
            result.setdefault('sourceLanguage', result['language'])
            if len(langs) == 1 and not unsupported:
                result['language'] = next(iter(langs)); result['languageStatus'] = 'explicitPackagingLanguage'
            else:
                result['language'] = 'unknown'
                result['languageStatus'] = 'unsupportedPackagingLanguage' if unsupported else 'conflictingPackagingLanguage'
    return result


def positive_price(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def source_name_keys(value):
    """Read explicit source wrappers/split separators, never a positional alias."""
    text = str(value or '')
    wrapped = re.search(r'《([^》]+)》', text)
    if wrapped:
        text = re.split(r'(?<!/)/(?!/)', wrapped[1], maxsplit=1)[-1]
    return {name_key(text), name_key(text.replace('+', ' // '))} - {''}


def chinese_name_index(ck_cards):
    by_name = defaultdict(set); by_print_name = defaultdict(set)
    for row in ck_cards:
        if not row.get('name') or not row.get('cn'): continue
        name = name_key(row['name'])
        by_name[name].add(row['cn'])
        if row.get('scryfallId'): by_print_name[(row['scryfallId'], name)].add(row['cn'])
    return by_name, by_print_name


def trusted_chinese_name(row, indexes):
    """CN is a name-bound display label, not a product-position/number join."""
    by_name, by_print_name = indexes
    name = name_key(row.get('name'))
    exact = by_print_name.get((row.get('scryfallId'), name), set())
    if len(exact) == 1: return next(iter(exact)), 'ckExactPrintName'
    candidates = by_name.get(name, set())
    if len(candidates) == 1: return next(iter(candidates)), 'ckExactName'
    return '', 'unavailable'


def identity_references(ck_cards, catalog_path, needed, source_rows=(), foil_split_proofs=None):
    references = {}
    event_catalog = EventCatalog()
    event_claim_index = event_ck_index(ck_cards)
    sld_exact_records = []
    treatment_sids = set()
    promo_prints = defaultdict(set)
    promo_groups = defaultdict(dict)
    category_groups = defaultdict(dict)
    directory_groups = defaultdict(dict)
    thirtieth_groups = defaultdict(dict)
    numbered_product_groups = defaultdict(list)
    promo_number_groups = defaultdict(list)
    catalog_product_groups = defaultdict(list)
    named_product_groups = defaultdict(dict)
    named_list_groups = defaultdict(dict)
    ampersand_groups = defaultdict(dict)
    directory_sids = set()
    official_set_names = set()
    named_treatment_groups = defaultdict(set)
    for row in ck_cards:
        sid = row.get('scryfallId')
        if sid and row.get('name'):
            references.setdefault(sid, {'name': row['name'], 'names': set()})['names'].update(source_name_keys(row['name']))
            if ck_treatment(row) is None or re.search(r'\brainbow\s+foil\b', row.get('variation', ''), re.I):
                treatment_sids.add(sid)
    # Only source rows whose names actually need a paired official alias can
    # add a non-SL target. The bulk reader still verifies oracle and physical
    # printing evidence and buffers these few targets, never the whole archive.
    alias_targets = set()
    for row in source_rows:
        if row.get('catalogCategoryEvidence'):
            directory_sids.add(row.get('scryfallId'))
        if row.get('identityResolved') and row.get('finish') in SUPPORTED_TREATMENTS - {'foil', 'nonfoil'}:
            treatment_sids.add(row.get('scryfallId'))
        ref = references.get(row.get('scryfallId'))
        if row.get('identityResolved') and ref and not (source_name_keys(row.get('name')) & ref['names']):
            code = str(row.get('set') or '').lower()
            if code: alias_targets.add((code, ref['name']))
    if catalog_path.exists():
        for card in with_secret_lair_aliases(read_cards(catalog_path), alias_targets=alias_targets):
            event_catalog.add(card)
            if card.get('set') == 'sld' and card.get('lang') == 'en':
                sld_exact_records.append(card)
            if card.get('set') and card.get('set_name'):
                official_set_names.add((card['set'], card['set_name']))
            for treatment in STRICT_NAMED_TREATMENTS:
                if official_treatment_supported(card, treatment):
                    named_treatment_groups[(card['set'], number(card.get('collector_number')), treatment)].add(card['id'])
            if card.get('lang') == 'en' and card.get('set') in TARGET_SETS:
                for name in card_name_keys(card):
                    category_groups[(card['set'], name)][card['id']] = card
            if card.get('lang') == 'en' and card.get('set') in DIRECTORY_TARGET_SETS:
                for name in card_name_keys(card):
                    directory_groups[(card['set'], name)][card['id']] = card
            if card.get('lang') == 'en' and card.get('set') in THIRTIETH_SETS:
                for name in card_name_keys(card):
                    thirtieth_groups[(card['set'], name)][card['id']] = card
            if card.get('lang') == 'en' and card.get('set')=='pafr':
                ampersand_groups[ampersand_number_group(card.get('collector_number'))][card['id']] = card
            if card.get('lang') == 'en' and card.get('set') in NUMBERED_PRODUCT_SETS:
                numbered_product_groups[card['set']].append(card)
            if card.get('lang') == 'en' and card.get('set') in CK_SET_SUFFIX_SETS:
                promo_number_groups[(card['set'], number(card['collector_number']))].append(card)
            if card.get('lang') == 'en' and card.get('set') in CATALOG_PRODUCT_SETS:
                catalog_product_groups[card['set']].append(card)
            if card.get('lang') == 'en' and card.get('set') in NAMED_PRODUCT_SETS:
                for name in card_name_keys(card):
                    named_product_groups[(card['set'], name)][card['id']] = card
            if card.get('lang') == 'en' and card.get('set') == 'plst' and str(card.get('collector_number', '')).split('-', 1)[0].lower() in NAMED_PRODUCT_SETS:
                named_list_groups[card['collector_number']][card['id']] = card
            if card.get('lang') == 'en' and re.fullmatch(r'p[a-z0-9]{2,5}', str(card.get('set') or '')):
                for name in card_name_keys(card):
                    promo_groups[(card['set'], name)][card['id']] = card
                for finish in card.get('finishes') or []:
                    promo_prints[(card['set'], number(card.get('collector_number')),
                                  name_key(card.get('name')), finish)].add(card['id'])
            if card['id'] in needed:
                references[card['id']] = {'name': card['name'], 'names': card_name_keys(card)}
                if card['id'] in directory_sids:
                    references[card['id']]['catalogCategoryRequired'] = True
                if card.get('set') == 'sld' and 'rainbowfoil' in (card.get('promo_types') or []):
                    references[card['id']]['rainbowPrint'] = {k: card.get(k) for k in
                        ('id', 'name', 'set', 'collector_number', 'lang', 'finishes', 'promo_types')}
                if sld_star_target(card):
                    references[card['id']]['sldStarPrint'] = {k: card.get(k) for k in
                        ('id', 'name', 'set', 'collector_number', 'lang', 'finishes', 'promo_types')}
                if card.get('set') == '40k' and 'surgefoil' in (card.get('promo_types') or []):
                    references[card['id']]['surgePrint'] = {k: card.get(k) for k in
                        ('id', 'name', 'set', 'collector_number', 'lang', 'finishes', 'promo_types')}
                if event_official_required(card) or card['id'] in directory_sids or card['id'] in treatment_sids or card.get('set') in TARGET_SETS | THIRTIETH_SETS | NAMED_PRODUCT_SETS | CATALOG_PRODUCT_SETS or set(card.get('promo_types') or []) & {'planeswalkerdeck', 'prerelease', 'promopack'}:
                    references[card['id']]['treatmentPrint'] = {k: card.get(k) for k in
                        ('id', 'name', 'set', 'set_name', 'collector_number', 'lang', 'finishes', 'promo_types',
                         'oversized', 'printed_name', 'flavor_name', 'card_faces', 'layout', 'type_line', 'attraction_lights', 'secretLairAliasEvidence',
                         'digital', 'frame', 'frame_effects', 'border_color', 'full_art', 'textless', 'oracle_id', 'illustration_id', 'watermark')}
                token_evidence = token_print_evidence(card)
                if token_evidence:
                    references[card['id']]['tokenEvidence'] = token_evidence
                literals = [value for value in official_variation_aliases(card) if SPECIAL.search(value)]
                if literals: references[card['id']]['variationAliases'] = literals
    if catalog_path.exists(): event_catalog.finish()
    set_names = build_category_set_names({'set': code, 'set_name': name} for code, name in official_set_names)
    for group in category_groups.values():
        for sid, card in group.items():
            group[sid] = with_category_set_name(card, set_names)
    for sid, reference in references.items():
        if reference.get('treatmentPrint'):
            reference['treatmentPrint'] = with_category_set_name(reference['treatmentPrint'], set_names)
        exact = reference.get('treatmentPrint') or {}
        if event_official_required(exact):
            reference['_eventCatalog'] = event_catalog
            reference['_eventCKClaims'] = event_ck_claims(exact, event_claim_index)
        if numbered_product_official_required(exact):
            reference['numberedProductCandidates'] = list(numbered_product_groups[exact['set']])
        if exact.get('set') in CK_SET_SUFFIX_SETS:
            exact['hareruyaPromoNumberCandidates'] = {'complete': True,
                'cards': list(promo_number_groups[(exact['set'], number(exact['collector_number']))])}
        if exact.get('set') in CATALOG_PRODUCT_SETS:
            reference['catalogProductCandidates'] = list(catalog_product_groups[exact['set']])
        if exact.get('set') in NAMED_PRODUCT_SETS:
            candidates = {}
            for name in card_name_keys(exact):
                candidates.update(named_product_groups[(exact['set'], name)])
            reference['namedProductCandidates'] = list((ampersand_groups[ampersand_number_group(exact.get('collector_number'))] if exact.get('set')=='pafr' else candidates).values())
            collector = exact['set'].upper() + '-' + exact['collector_number']
            reference['namedOtherProductCandidates'] = list(named_list_groups[collector].values())
        if exact.get('set') in THIRTIETH_SETS:
            candidates = {}
            for name in card_name_keys(exact):
                candidates.update(thirtieth_groups[(exact['set'], name)])
            reference['anniversaryCandidates'] = list(candidates.values())
        if reference.get('catalogCategoryRequired'):
            candidates = {}
            for name in card_name_keys(exact):
                candidates.update(directory_groups[(exact['set'], name)])
            reference['catalogCategoryCandidates'] = list(candidates.values())
        for treatment in STRICT_NAMED_TREATMENTS:
            if official_treatment_supported(exact, treatment):
                reference['namedTreatmentUnique'] = {'complete': True, 'treatment': treatment,
                    'method': 'completeOfficialNumberTreatmentGroup',
                    'matchingIds': sorted(named_treatment_groups[(exact['set'], number(exact['collector_number']), treatment)])}
        if exact.get('set') in TARGET_SETS:
            candidates = {}
            for name in card_name_keys(exact):
                candidates.update(category_groups[(exact['set'], name)])
            reference['categoryCandidates'] = list(candidates.values())
        if set(exact.get('promo_types') or []) & {'prerelease', 'promopack'}:
            candidates = {}
            for name in card_name_keys(exact):
                candidates.update(promo_groups[(exact['set'], name)])
            reference['promoCandidates'] = list(candidates.values())
            reference['promoUnique'] = all(promo_prints[(exact['set'], number(exact['collector_number']),
                name_key(exact['name']), finish)] == {sid} for finish in exact.get('finishes') or [])
    sld_exact_proofs = build_sld_exact_proofs(sld_exact_records)
    claims = defaultdict(list)
    for current_ck in ck_cards:
        for sid, status in sld_exact_ck_claims(current_ck, sld_exact_proofs):
            claims[sid].append((current_ck, status))
    for sid, proof in sld_exact_proofs.items():
        if sid not in references:
            continue
        references[sid]['sldExactProof'] = proof
        references[sid]['treatmentPrint'] = proof['targetIdentity']
        # One exact SKU per physical finish; unresolved claims block every finish.
        by_finish = defaultdict(list)
        if all(status == 'target' for _, status in claims[sid]):
            for claimed, _ in claims[sid]:
                by_finish[sld_exact_finish(claimed, proof)].append(claimed)
        references[sid]['sldExactCurrentCKByFinish'] = {
            finish: candidates[0] for finish, candidates in by_finish.items()
            if finish is not None and len(candidates) == 1}

    for proof in (foil_split_proofs or {}).values():
        target = proof['targetIdentity']
        if proof['method'] == RAINBOW_METHOD and target['id'] in references:
            references[target['id']]['rainbowSplitProof'] = proof
        elif proof['method'] == SURGE_METHOD and target['id'] in references:
            references[target['id']]['surgeSplitProof'] = proof
        elif proof['method'] == SLD_STAR_METHOD and target['id'] in references:
            references[target['id']]['sldStarSplitProof'] = proof
    return references


def name_matches_identity(row, references):
    ref = references.get(row.get('scryfallId'))
    anniversary = row.get('anniversaryEvidence')
    if anniversary and row.get('name') == (anniversary.get('hareruya') or {}).get('name'):
        return bool(ref and name_key(thirtieth_name_row(anniversary['hareruya'])['name']) in ref['names'])
    category = row.get('categoryEvidence')
    if category and row.get('name') == (category.get('hareruya') or {}).get('name'):
        return bool(ref and name_key(category_name_row(category['hareruya'])['name']) in ref['names'])
    return not ref or bool(source_name_keys(row.get('name')) & ref['names'])


def treatment_matches_identity(row, references):
    """Special treatments require source labels and an official physical print."""
    finish = row.get('finish')
    anniversary = row.get('anniversaryEvidence')
    ref = references.get(row.get('scryfallId'), {})
    exact = ref.get('treatmentPrint')
    event = row.get('eventEvidence')
    if event:
        current_source = row.get('_eventSource')
        current_claims = ref.get('_eventCKClaims')
        matches = [c for c in current_claims or [] if c.get('sku') == (event.get('ck') or {}).get('sku')]
        catalog = ref.get('_eventCatalog')
        return bool(row.get('store') in ('hareruya', 'ck') and exact and current_source and catalog
            and len(matches) == 1
            and revalidate_event_evidence(event, exact, catalog.group(current_source), current_claims, current_source, matches[0])
            and event['scryfallId'] == row.get('scryfallId') and event['finish'] == finish
            and str(row.get('set') or '').lower() == exact['set']
            and event_number(row.get('collectorNumber')) == event_number(exact['collector_number'])
            and str(row.get('sourceProductId')) == str(current_source['productId'] if row['store']=='hareruya' else matches[0]['sku']))
    if row.get('store') == 'hareruya' and (event_official_required(exact) or event_source_required(row)):
        return False
    numbered = row.get('numberedProductEvidence')
    if numbered:
        return bool(exact and revalidate_numbered_product_evidence(numbered, exact, ref.get('numberedProductCandidates'))
                    and numbered['scryfallId'] == row.get('scryfallId') and numbered['finish'] == finish
                    and str(row.get('set') or '').lower() == exact['set']
                    and number(row.get('collectorNumber')) == number(exact['collector_number']))
    if row.get('store') == 'hareruya' and (numbered_product_official_required(exact) or numbered_product_source_scope(row)):
        return False
    product = row.get('catalogProductEvidence')
    if product:
        return bool(exact and revalidate_catalog_product_evidence(product, exact, ref.get('catalogProductCandidates'))
                    and product['scryfallId'] == row.get('scryfallId') and product['finish'] == finish
                    and str(row.get('set') or '').lower() == exact['set']
                    and catalog_product_number(row.get('collectorNumber'), exact['set']) == catalog_product_number(exact['collector_number'], exact['set']))
    if row.get('store') == 'hareruya' and (catalog_product_official_required(exact) or catalog_product_source_scope(row)
            or str(row.get('set') or '').lower() in CATALOG_PRODUCT_SETS):
        return False
    sld_exact = row.get('sldExactEvidence')
    current_sld = ref.get('sldExactProof')
    if sld_exact:
        return bool(row.get('store') in ('ck', 'hareruya') and current_sld
                    and revalidate_sld_exact_evidence(sld_exact, current_sld,
                        row.get('_sldExactSource'), ref.get('sldExactCurrentCKByFinish', {}).get(finish))
                    and sld_exact['scryfallId'] == row.get('scryfallId')
                    and finish == sld_exact.get('finish')
                    and str(row.get('set') or '').lower() == 'sld'
                    and sld_product_number(row.get('collectorNumber')) == sld_product_number(current_sld['targetIdentity']['collector_number']))
    if row.get('store') == 'hareruya' and (current_sld or sld_product_evidence_required(row)):
        return False
    named = row.get('namedProductEvidence')
    if named:
        return bool(exact and revalidate_named_evidence(named, exact, ref.get('namedProductCandidates'))
                    and named['scryfallId'] == row.get('scryfallId') and named['finish'] == finish
                    and str(row.get('set') or '').lower() == exact['set']
                    and named_number(row.get('collectorNumber'), exact['set']) == named_number(exact['collector_number'], exact['set']))
    if row.get('store') == 'hareruya' and (named_official_required(exact) or named_source_scope(row)):
        return False
    if anniversary:
        return bool(exact and revalidate_thirtieth_evidence(anniversary, exact, ref.get('anniversaryCandidates'))
                    and anniversary['scryfallId'] == row.get('scryfallId') and finish == 'nonfoil'
                    and str(row.get('set') or '').lower() == exact['set']
                    and number(row.get('collectorNumber')) == number(exact['collector_number']))
    if row.get('store') == 'hareruya' and (thirtieth_official_required(exact) or
            (str(row.get('set') or '').lower() in THIRTIETH_SETS and not exact)):
        return False
    directory = row.get('catalogCategoryEvidence')
    if directory:
        ref = references.get(row.get('scryfallId'), {})
        exact = ref.get('treatmentPrint')
        return bool(exact and revalidate_catalog_category_evidence(directory, exact, ref.get('catalogCategoryCandidates'))
                    and directory['scryfallId'] == row.get('scryfallId') and directory['finish'] == finish
                    and str(row.get('set') or '').lower() == exact['set']
                    and number(row.get('collectorNumber')) == number(exact['collector_number']))
    if row.get('store') == 'hareruya' and catalog_category_required(row):
        return False
    category = row.get('categoryEvidence')
    if category:
        ref = references.get(row.get('scryfallId'), {})
        exact = ref.get('treatmentPrint')
        return bool(exact and revalidate_category_evidence(category, exact, ref.get('categoryCandidates'))
                    and category['scryfallId'] == row.get('scryfallId') and category['finish'] == finish
                    and str(row.get('set') or '').lower() == exact['set']
                    and category_number(row.get('collectorNumber'), exact['set']) == category_number(exact['collector_number'], exact['set']))
    if row.get('store') == 'hareruya' and finish in ('foil', 'nonfoil'):
        current_print = references.get(row.get('scryfallId'), {}).get('treatmentPrint') or {}
        # Canonicalizing the stored set cannot erase the required category
        # proof. The independently loaded physical edition is authoritative.
        if row.get('rawSet') in CATEGORIES or current_print.get('set') in TARGET_SETS:
            return False
    rainbow = row.get('hareruyaIdentityRepairEvidence')
    if rainbow:
        star = (rainbow.get('proof') or {}).get('method') == SLD_STAR_METHOD
        surge = (rainbow.get('proof') or {}).get('method') == SURGE_METHOD
        current = references.get(row.get('scryfallId'), {}).get('sldStarSplitProof' if star else 'surgeSplitProof' if surge else 'rainbowSplitProof')
        revalidate = revalidate_hareruya_sld_star_evidence if star else revalidate_hareruya_surge_evidence if surge else revalidate_hareruya_rainbow_evidence
        return bool(current and revalidate(rainbow, current)
                    and rainbow['scryfallId'] == row.get('scryfallId') and finish == (current['finish'] if star else 'surgefoil' if surge else 'foil')
                    and str(row.get('set') or '').lower() == current['targetIdentity']['set']
                    and number(row.get('collectorNumber')) == number(current['targetIdentity']['collector_number']))
    # A forged generic-foil flag cannot erase the independent actual galaxy /
    # etched / dossier identity or replace its complete numbered-pair proof.
    if row.get('store') == 'hareruya' and references.get(row.get('scryfallId'), {}).get('sldStarPrint'):
        return False
    rainbow_print = (references.get(row.get('scryfallId'), {}).get('rainbowPrint')
                     or references.get(row.get('scryfallId'), {}).get('surgePrint'))
    if row.get('store') == 'hareruya' and rainbow_print:
        expected = (rainbow_print['set'], number(rainbow_print['collector_number']), finish)
        # A saved catalog cannot turn the original numeric title into N★ just
        # by keeping the target SID and removing its repair evidence. Recheck
        # the current source title against the independent official printing.
        source = {**row, 'set': row.get('rawSet') or str(row.get('set') or '').upper()}
        if (str(row.get('set') or '').lower() != expected[0]
                or number(row.get('collectorNumber')) != expected[1]
                or scryfall_finish(finish) not in (rainbow_print.get('finishes') or [])
                or rainbow_print.get('lang') != 'en'
                or hareruya_identity(source) != (expected, '')):
            return False
    promo = row.get('promoEvidence')
    exact = references.get(row.get('scryfallId'), {}).get('treatmentPrint')
    if (row.get('store') == 'hareruya' and exact
            and set(exact.get('promo_types') or []) & {'prerelease', 'promopack'} and not promo):
        return False
    if promo:
        exact = references.get(row.get('scryfallId'), {}).get('treatmentPrint')
        return bool(exact and references.get(row.get('scryfallId'), {}).get('promoUnique') is True
                    and revalidate_promo_evidence(promo, exact, references[row['scryfallId']].get('promoCandidates'))
                    and promo['scryfallId'] == row.get('scryfallId')
                    and promo['finish'] == finish
                    and exact['set'] == str(row.get('set') or '').lower()
                    and number(exact['collector_number']) == number(row.get('collectorNumber')))
    if finish in ('foil', 'nonfoil'):
        return True
    proof = row.get('treatmentEvidence') or {}
    exact = references.get(row.get('scryfallId'), {}).get('treatmentPrint')
    title = proof.get('hareruyaTitle', '')
    categories = re.findall(r'\[([^\]]+)\]', title)
    if len(categories) != 1:
        return False
    title_identity, title_reason = hareruya_identity({
        'name': row.get('name'), 'language': 'EN', 'set': categories[0],
        'collectorNumber': row.get('collectorNumber'), 'foil': finish != 'nonfoil', 'variation': title})
    expected = (str(row.get('set', '')).lower(), number(row.get('collectorNumber')), finish)
    ck_source = proof.get('ckSourceFields')
    if finish in STRICT_NAMED_TREATMENTS:
        group = references.get(row.get('scryfallId'), {}).get('namedTreatmentUnique') or {}
        if (group.get('matchingIds') != [row.get('scryfallId')] or group.get('treatment') != finish
                or proof.get('officialIdentityGroup') != group):
            return False
        if (not isinstance(ck_source, dict) or ck_source.get('sku') != proof.get('ckSku')
                or ck_source.get('scryfallId') != row.get('scryfallId')
                or ck_source.get('variation') != proof.get('ckVariation')
                or ck_source.get('scryfallSet') != expected[0]
                or number(ck_source.get('collectorNumber')) != expected[1]
                or not exact or name_key(ck_source.get('name')) not in card_name_keys(exact)
                or (ck_source.get('ckName') and name_key(ck_source['ckName']) not in card_name_keys(exact))):
            return False
        if finish == 'silverfoil' and exact.get('set') == 'dbl' and proof.get('officialProductEvidence') != dbl_product_evidence(exact):
            return False
    return bool(finish in SUPPORTED_TREATMENTS and exact
        and not title_reason and title_identity == expected
        and proof.get('treatment') == finish
        and proof.get('scryfallId') == row.get('scryfallId') == exact.get('id')
        and str(row.get('set', '')).lower() == exact.get('set')
        and number(row.get('collectorNumber')) == number(exact.get('collector_number'))
        and row.get('language') == 'EN' and proof.get('ckSku')
        and proof.get('officialFinish') == scryfall_finish(finish)
        and official_treatment_supported(exact, finish)
        and hareruya_treatment(proof.get('hareruyaTitle', '')) == finish
        and ck_treatment(ck_source or {'scryfallId': row['scryfallId'], 'foil': True,
                         'variation': proof.get('ckVariation', '')}, exact) == finish)


def bigweb_indexes(cards, aliases):
    """Remember uniqueness across the entire catalog, including JP-only art.

    The regular index uses English canonical cards. Counting only that index
    would incorrectly make WAR Karn unique while omitting Japanese art #1★.
    """
    unique = {}
    def remembering():
        for card in cards:
            names = {card.get('name')} | {f.get('name') for f in card.get('card_faces') or []}
            for name in names:
                if not name or not card.get('set'): continue
                identity = (card['set'], name_key(name))
                if identity not in unique:
                    images = card.get('image_uris') or (card.get('card_faces') or [{}])[0].get('image_uris') or {}
                    unique[identity] = {k: card.get(k) for k in ('id', 'name', 'set', 'collector_number', 'finishes', 'lang', 'oversized')}
                    unique[identity]['image'] = images.get('normal')
                elif unique[identity] and unique[identity]['id'] != card.get('id'):
                    unique[identity] = None
            yield card
    index = index_prints(remembering(), aliases)
    return index, unique


def resolve_bigweb(row, index, unique):
    """Allow missing numbers only for a proven unique ordinary printing.

    A bare numeric comment may corroborate that unique printing, but it never
    chooses between variants. Mixed text, alternate-set suffixes and special
    treatments retain their source-specific identity for review.
    """
    if row['productType'] == 'sealed': return {**row, 'matchStatus': 'sealedProduct'}
    if row['finish'] not in ('foil', 'nonfoil'):
        return {**row, 'matchStatus': 'specialFinish' if row['finish'] != 'unknown' else 'finishUnspecified'}
    raw_set = str(row.get('rawSet') or row.get('set') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9]{2,6}', raw_set): return {**row, 'matchStatus': 'variantUnverified'}
    code = ALIASES.get(raw_set, raw_set.lower())
    context = ' '.join(str(row.get(k) or '') for k in ('rawName', 'variant', 'comment', 'description'))
    if SPECIAL.search(context): return {**row, 'matchStatus': 'specialFinish'}
    if row.get('collectorNumber'):
        return resolve({**row, 'rawSet': raw_set}, index)
    comment = str(row.get('comment') or '').strip()
    if (comment and not re.fullmatch(r'\d+[a-zA-Z★]?', comment)) or row.get('description') or row.get('variant'):
        return {**row, 'matchStatus': 'variantUnverified'}
    card = unique.get((code, name_key(row.get('name') or '')))
    if not card or card.get('oversized'): return {**row, 'matchStatus': 'numberMissing'}
    if row['language'] not in ('EN', 'JP') or (card.get('lang') != 'en' and not (card.get('lang') == 'ja' and row['language'] == 'JP')):
        return {**row, 'matchStatus': 'languageUnverified'}
    if row['finish'] not in (card.get('finishes') or []): return {**row, 'matchStatus': 'finishMismatch'}
    if comment and number(comment) != number(card.get('collector_number')):
        return {**row, 'matchStatus': 'commentNumberMismatch'}
    return {**row, 'set': code, 'scryfallId': card['id'], 'name': card['name'],
            'collectorNumber': card['collector_number'], 'sourceImage': row.get('sourceImage') or row.get('image'),
            'image': card.get('image') or row.get('image'), 'matchStatus': 'verified',
            'matchEvidence': 'Exact official set/name/finish; only one printing across the complete available catalog, including all catalog languages; comment not used to disambiguate'}


def current_special_source_matches(row, evidence):
    """Bind a saved treatment proof to the current source on both trade sides."""
    return bool(evidence and evidence.get('finish') in SUPPORTED_TREATMENTS - {'foil', 'nonfoil'}
        and evidence.get('treatmentEvidence')
        and evidence['treatmentEvidence'].get('hareruyaTitle') == row.get('variation')
        and hareruya_identity(row) == ((str(evidence.get('set', '')).lower(),
                                       number(evidence.get('collectorNumber')), evidence['finish']), ''))


def current_promo_source_matches(row, evidence):
    promo = (evidence or {}).get('promoEvidence')
    # Bind the current shop record here; the complete current official archive
    # is loaded later. Older saved projections omit face names and cannot be
    # used as their own authority for validating double-faced products.
    return bool(isinstance(promo, dict) and isinstance(promo.get('hareruya'), dict)
                and {k: row.get(k) for k in PROMO_SOURCE_FIELDS} == promo['hareruya']
                and evidence.get('scryfallId') and evidence.get('scryfallId') == promo.get('scryfallId')
                and evidence.get('finish') in ('foil', 'nonfoil') and evidence.get('finish') == promo.get('finish'))


def current_category_source_matches(row, evidence):
    saved = (evidence or {}).get('categoryEvidence')
    return bool(saved and category_descriptor(row)
                and {k: row.get(k) for k in CATEGORY_SOURCE_FIELDS} == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_catalog_category_source_matches(row, evidence):
    saved = (evidence or {}).get('catalogCategoryEvidence')
    return bool(saved and catalog_category_descriptor(row)
                and directory_source_identity(row) == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_thirtieth_source_matches(row, evidence):
    saved = (evidence or {}).get('anniversaryEvidence')
    return bool(saved and thirtieth_descriptor(row)
                and thirtieth_source_identity(row) == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_event_source_matches(row, evidence):
    saved = (evidence or {}).get('eventEvidence')
    return bool(saved and event_descriptor(row) and event_source_identity(row) == saved.get('hareruya')
        and saved.get('scryfallId') == evidence.get('scryfallId') and saved.get('finish') == evidence.get('finish'))


def current_numbered_product_source_matches(row, evidence):
    saved = (evidence or {}).get('numberedProductEvidence')
    return bool(saved and numbered_product_descriptor(row) and numbered_product_source_identity(row) == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_catalog_product_source_matches(row, evidence):
    saved = (evidence or {}).get('catalogProductEvidence')
    return bool(saved and catalog_product_descriptor(row) and catalog_product_source_identity(row) == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_named_source_matches(row, evidence):
    saved = (evidence or {}).get('namedProductEvidence')
    return bool(saved and named_descriptor(row) and named_source_identity(row) == saved.get('hareruya')
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_sld_exact_source_matches(row, evidence):
    saved = (evidence or {}).get('sldExactEvidence')
    if not isinstance(saved, dict):
        return False
    current = {k: row.get(k) for k in sld_exact_source_fields(saved)}
    return bool(current == saved.get('sourceRow')
                and sld_exact_source_evidence(row, saved.get('proof'))
                and saved.get('scryfallId') == evidence.get('scryfallId')
                and saved.get('finish') == evidence.get('finish'))


def current_rainbow_source_matches(row, evidence):
    saved = (evidence or {}).get('hareruyaIdentityRepairEvidence')
    star = ((saved or {}).get('proof') or {}).get('method') == SLD_STAR_METHOD
    surge = ((saved or {}).get('proof') or {}).get('method') == SURGE_METHOD
    rebuild = hareruya_sld_star_evidence if star else hareruya_surge_evidence if surge else hareruya_rainbow_evidence
    return bool(isinstance(saved, dict)
                and {k: row.get(k) for k in RAINBOW_SOURCE_FIELDS} == saved.get('sourceRow')
                and rebuild(row, saved.get('proof')) == saved
                and evidence.get('scryfallId') == saved.get('scryfallId')
                and evidence.get('finish') == (saved['proof']['finish'] if star else 'surgefoil' if surge else 'foil'))


def rainbow_source_evidence_required(row, evidence):
    if not evidence:
        return False
    if evidence.get('hareruyaIdentityRepairEvidence') or (evidence.get('ckIdentityRepairEvidence') or {}).get('method') in (RAINBOW_METHOD, SURGE_METHOD, SLD_STAR_METHOD):
        return True
    if str(evidence.get('set') or '').lower() == 'sld' and re.fullmatch(r'\d+[★*]', str(evidence.get('collectorNumber') or '')):
        expected = (('sld', number(evidence['collectorNumber']), evidence.get('finish')), '')
        return hareruya_identity(row) != expected
    if str(evidence.get('set') or '').lower() == '40k' and evidence.get('finish') == 'surgefoil':
        expected = (('40k', number(evidence['collectorNumber']), 'surgefoil'), '')
        return hareruya_identity(row) != expected
    return False


def complete_promo_evidence(row, references):
    evidence = row.get('promoEvidence')
    exact = references.get(row.get('scryfallId'), {}).get('treatmentPrint')
    if not evidence or not exact or not treatment_matches_identity(row, references): return None
    return promo_pair_evidence(evidence['hareruya'], evidence['ck'], exact,
                               references[row['scryfallId']].get('promoCandidates'))


def raw_records(hr, cr, matched, compare, catalog, extra):
    """Exactly one row per positive source product/language, before enrichment."""
    proof = {str(x['productId']): x for x in catalog['items'] if x['matchStatus'] == 'verified'}
    old_hr = defaultdict(list)
    for row in compare['items']:
        pid = re.search(r'/detail/(\d+)', row.get('hareruyaUrl', ''))
        if pid: old_hr[(pid[1], row['language'])].append(row)
    matched_cr = defaultdict(list)
    for row in matched['items']:
        matched_cr[(str(row.get('ochaProductId')), row.get('cardRushName'), row.get('language'))].append(row)
    for row in hr['items']:
        price = (row.get('buy') or {}).get(row['language'])
        if not price or price <= 0: continue
        pid = str(row['productId']); evidence = proof.get(pid) if row['language'] == 'EN' else None
        base = normalize({**row, 'store': 'hareruya', 'sourceProductId': pid, 'buyJpy': price,
                          'rawSet': row.get('set'), 'capturedAt': row.get('buyCapturedAt') or row.get('capturedAt'),
                          'sourceUrl': row.get('buyUrl'), 'conditionBasis': 'Official standard buylist baseline',
                          'failed': bool(row.get('captureError'))})
        if base['productType'] == 'sealed':
            yield base
            continue
        if '【アルターネイト版】' in row.get('variation', ''):
            base.update(variant='Alternate Fourth Edition', matchStatus='variantUnverified', identityResolved=False)
            yield base
            continue
        if current_event_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'eventEvidence')})
            base['_eventSource'] = event_source_identity(row)
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_numbered_product_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'numberedProductEvidence')})
            if evidence.get('treatmentEvidence'): base['treatmentEvidence'] = evidence['treatmentEvidence']
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_catalog_product_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'catalogProductEvidence')})
            if evidence.get('treatmentEvidence'): base['treatmentEvidence'] = evidence['treatmentEvidence']
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_named_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'namedProductEvidence')})
            if evidence.get('treatmentEvidence'): base['treatmentEvidence'] = evidence['treatmentEvidence']
            base.update(foil=evidence['finish'] != 'nonfoil', matchStatus='verified', identityResolved=True)
        elif current_thirtieth_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'anniversaryEvidence')})
            base.update(foil=False, matchStatus='verified', identityResolved=True)
        elif current_catalog_category_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'catalogCategoryEvidence')})
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_category_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'categoryEvidence')})
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_sld_exact_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'sldExactEvidence')})
            base['_sldExactSource'] = {k: row.get(k) for k in sld_exact_source_fields(evidence['sldExactEvidence'])}
            if evidence.get('treatmentEvidence'): base['treatmentEvidence'] = evidence['treatmentEvidence']
            base.update(foil=evidence['finish'] != 'nonfoil', matchStatus='verified', identityResolved=True)
        elif current_rainbow_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'hareruyaIdentityRepairEvidence')})
            if evidence.get('treatmentEvidence'): base['treatmentEvidence'] = evidence['treatmentEvidence']
            base.update(foil=True, matchStatus='verified', identityResolved=True)
        elif current_promo_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'promoEvidence')})
            base.update(foil=evidence['finish'] == 'foil', matchStatus='verified', identityResolved=True)
        elif current_special_source_matches(row, evidence):
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber', 'finish', 'treatmentEvidence')})
            base.update(foil=None, matchStatus='verified', identityResolved=True)
        elif evidence and not evidence.get('eventEvidence') and not event_source_required(row) and not evidence.get('sldExactEvidence') and not evidence.get('numberedProductEvidence') and not numbered_product_source_scope(row) and not evidence.get('catalogProductEvidence') and not catalog_product_source_scope(row) and not evidence.get('namedProductEvidence') and not named_source_scope(row) and not evidence.get('anniversaryEvidence') and not thirtieth_descriptor(row) and not catalog_category_required(row) and not evidence.get('promoEvidence') and not evidence.get('categoryEvidence') and row.get('set') not in CATEGORIES and not rainbow_source_evidence_required(row, evidence) and row.get('foil') is not None and evidence['finish'] == base['finish']:
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber') if evidence.get(k)})
            base.update(matchStatus='verified', identityResolved=True)
        else:
            # The historical comparison provides a display identity only. Its
            # unknown-finish inference is deliberately not imported.
            candidates = old_hr.get((pid, row['language']), [])
            if len(candidates) == 1 and row.get('foil') is not None and candidates[0].get('foil') == row['foil']:
                base.update({k: candidates[0].get(k) for k in ('scryfallId', 'set', 'collectorNumber')})
                base.update(matchStatus='sourceMatchedUnverified', identityResolved=True)
            else: base['matchStatus'] = 'finishUnspecified' if row.get('foil') is None else 'identityUnverified'
        if evidence and evidence.get('quoteConflict'):
            base['quoteConflict'] = evidence['quoteConflict']
            base['opportunityExcludedReason'] = 'conflictingQuotes'
        yield base
    for row in cr['items']:
        if not row.get('amount') or row['amount'] <= 0: continue
        num, finish, ja, en, _ = parse_name(row.get('name', ''))
        signed = bool(re.search(r'signed|signature|サイン', row.get('name', '') + ' ' + row.get('condition', ''), re.I))
        language = {'日本語': 'JP', '英語': 'EN', 'イタリア語': 'IT'}.get(row.get('language'), 'unknown')
        base = normalize({'store': 'cardrush', 'sourceProductId': str(row['id']), 'name': en, 'nameJa': ja,
                          'rawName': row.get('name'), 'rawSet': row.get('pack_code'), 'set': set_code(row.get('pack_code')) or row.get('pack_code', ''),
                          'collectorNumber': num or '', 'language': language, 'foil': finish == 'foil' if finish != 'etched' else None,
                          'finish': finish, 'condition': 'SIGNED' if signed else condition(row.get('condition'), 'NM'), 'conditionRaw': row.get('condition', ''),
                          'conditionBasis': 'Explicit source condition' if row.get('condition') else 'Official standard buylist baseline',
                          'buyJpy': row['amount'], 'capturedAt': cr['meta'].get('collectedAt'), 'sourceUpdatedAt': row.get('updated_at'),
                          'sourceUrl': 'https://cardrush.media/mtg/buying_prices?name=' + quote_plus(row.get('name', '')),
                          'image': (row.get('ocha_product') or {}).get('image_source', ''), 'ochaProductId': row.get('mtg_ocha_product_id')})
        if base['productType'] == 'sealed':
            yield base
            continue
        candidates = matched_cr.get((str(row.get('mtg_ocha_product_id')), row.get('name'), row.get('language')), [])
        identities = {(x.get('scryfallId'), x.get('foil')) for x in candidates}
        special = bool(SPECIAL.search(row.get('name', '') + ' ' + str(row.get('extra_difference') or '')))
        if len(identities) == 1 and finish in ('foil', 'nonfoil') and not special:
            source = candidates[0]
            base.update({k: source[k] for k in ('scryfallId', 'set', 'collectorNumber')})
            base.update(matchStatus='verified', identityResolved=True)
        else: base['matchStatus'] = 'specialFinish' if finish == 'etched' or special else 'identityUnverified'
        yield base
    failed_stores = {s['id'] for s in extra.get('stores', []) if s.get('error') or s.get('status') in ('retained', 'unavailable', 'blocked', 'reviewRequired')}
    for row in extra['items']:
        if row.get('buyJpy', 0) > 0:
            base = normalize(row)
            if row.get('store') in failed_stores: base['failed'] = True
            base['identityResolved'] = base['matchStatus'] == 'verified'
            yield base


def make_offer(card, store, price, captured, url, verified=True, quantity=None, currency='JPY', original=None, failed=False, source=None):
    source = normalize(source or card)
    qid = ':'.join(str(x) for x in (store, source['sourceProductId'], source['language'], source['condition'], source['finish']))
    return {'id': qid, 'store': store, 'priceJpy': round(float(price), 4), 'currency': currency,
            'originalPrice': float(original if original is not None else price), 'capturedAt': captured,
            'url': url, 'verified': bool(verified), 'quantity': quantity, 'failed': failed,
            **{k: source.get(k) for k in ('productType', 'condition', 'conditionRaw', 'conditionBasis', 'finish', 'foil', 'unit', 'sourceProductId', 'matchStatus', 'sourceUpdatedAt', 'image', 'rawName', 'rawSet', 'sourceSha256', 'finishEvidence', 'matchEvidence', 'treatmentEvidence', 'variant', 'comment', 'quantityMeaning')},
            **{k: source[k] for k in ('sourceFile', 'sourcePage', 'sourceRow', 'sourceCol', 'sourceDocumentDate', 'sourceUpdatedAtRaw', 'perCustomerLimit') if source.get(k) is not None},
            **{k: source[k] for k in ('retailSource', 'stockStatus', 'stockEvidence', 'taxIncluded', 'priceEvidence') if k in source},
            **{k: source[k] for k in ('sourceCollectorNumber', 'sourceScryfallSet', 'ckIdentityRepairEvidence', 'promoEvidence', 'categoryEvidence', 'hareruyaIdentityRepairEvidence', 'catalogCategoryEvidence', 'anniversaryEvidence', 'namedProductEvidence', 'catalogProductEvidence', 'numberedProductEvidence', 'sldExactEvidence', 'eventEvidence', 'quoteConflict', 'opportunityExcludedReason') if source.get(k) is not None},
            'sourceImage': source.get('sourceImage') or source.get('image'),
            'sourceName': source.get('sourceName') or source.get('name'),
            'sourceCn': source.get('sourceCn', source.get('cn')),
            'sourceScryfallId': source.get('sourceScryfallId'),
            'productTypeEvidence': source.get('productTypeEvidence'),
            'sourceLanguage': source.get('sourceLanguage'), 'languageStatus': source.get('languageStatus'),
            'scryfallId': card.get('scryfallId'), 'language': source['language']}


def pages_bigweb_snapshot(input_dir, snapshot, progress, partial):
    # Only the in-repository Pages build uses the reviewed public fallback.
    # Never shadow a server's own snapshot, refresh progress or quarantine.
    if partial or snapshot or progress or Path(input_dir).resolve() != ROOT:
        return partial
    path = ROOT / "japan-bigweb-reviewed.json.gz"
    return path if path.is_file() else None


def validated_partial(path):
    data = read(str(path))
    meta = data.get('meta', {})
    if (meta.get('complete') is not False or meta.get('coverage') != 'verifiedPartialDirectory'
            or meta.get('rowsValidated') is not True or not meta.get('snapshotId')
            or meta.get('completedAt') or not isinstance(data.get('items'), list)):
        raise ValueError('BIGWEB partial snapshot requires validated rows and explicit incomplete coverage')
    identifiers = set()
    for row in data['items']:
        identifier = str(row.get('sourceProductId') or row.get('id') or '')
        if (not identifier or identifier in identifiers or not row.get('capturedAt')
                or not row.get('sourceUrl') or not re.fullmatch('[a-f0-9]{64}', row.get('sourceSha256', ''))):
            raise ValueError('BIGWEB partial row is duplicated or lacks source evidence')
        identifiers.add(identifier)
    return data


def require_thirtieth_catalog_evidence(catalog_items, by_product, references):
    """Reject an older identity snapshot before this runtime writes any output.

    Retro/token source admission and its matching runtime must be published
    together. A stale catalog cannot silently downgrade previously verified
    prints while an atomic publisher treats the build as successful.
    """
    missing = []
    for proof in catalog_items:
        if proof.get('matchStatus') != 'verified' or proof.get('language') != 'EN':
            continue
        if proof.get('anniversaryEvidence'):
            continue
        source = by_product.get((str(proof.get('productId')), 'EN')) or {}
        exact = (references.get(proof.get('scryfallId')) or {}).get('treatmentPrint') or {}
        if thirtieth_official_required(exact) or thirtieth_descriptor(source):
            missing.append(str(proof.get('productId')))
    if missing:
        raise ValueError('30A source/runtime mismatch: verified catalog requires anniversaryEvidence; '
                         'rebuild source identities before publication: ' + ','.join(sorted(missing)))


def require_event_catalog_evidence(catalog_items, by_product, references):
    missing = []
    for proof in catalog_items:
        source = by_product.get((str(proof.get('productId')), 'EN')) or {}
        exact = references.get(proof.get('scryfallId'), {}).get('treatmentPrint')
        if event_source_required(source) or event_official_required(exact):
            if not current_event_source_matches(source, proof): missing.append(str(proof.get('productId')))
    if missing: raise ValueError('Event source/runtime mismatch; rebuild source identities before publication: ' + ','.join(sorted(missing)))


def require_numbered_product_evidence(catalog_items, by_product, references):
    missing = []
    for proof in catalog_items:
        if proof.get('matchStatus') != 'verified' or proof.get('language') != 'EN': continue
        source = by_product.get((str(proof.get('productId')), 'EN')) or {}
        exact = (references.get(proof.get('scryfallId')) or {}).get('treatmentPrint') or {}
        if numbered_product_source_scope(source) or numbered_product_official_required(exact):
            if not current_numbered_product_source_matches(source, proof): missing.append(str(proof.get('productId')))
    if missing:
        raise ValueError('Numbered-product source/runtime mismatch: current numberedProductEvidence required; '
                         'rebuild source identities before publication: ' + ','.join(sorted(missing)))


def require_catalog_product_evidence(catalog_items, by_product, references):
    missing = []
    for proof in catalog_items:
        if proof.get('matchStatus') != 'verified' or proof.get('language') != 'EN': continue
        source = by_product.get((str(proof.get('productId')), 'EN')) or {}
        exact = (references.get(proof.get('scryfallId')) or {}).get('treatmentPrint') or {}
        if (catalog_product_source_scope(source) or catalog_product_official_required(exact)
                or str(proof.get('set') or '').lower() in CATALOG_PRODUCT_SETS):
            if not current_catalog_product_source_matches(source, proof): missing.append(str(proof.get('productId')))
    if missing:
        raise ValueError('Catalog-product source/runtime mismatch: current catalogProductEvidence required; '
                         'rebuild source identities before publication: ' + ','.join(sorted(missing)))


def require_named_catalog_evidence(catalog_items, by_product, references):
    """Do not publish an old EVG misbinding with the correcting runtime."""
    missing = []
    for proof in catalog_items:
        if proof.get('matchStatus') != 'verified' or proof.get('language') != 'EN': continue
        source = by_product.get((str(proof.get('productId')), 'EN')) or {}
        exact = (references.get(proof.get('scryfallId')) or {}).get('treatmentPrint') or {}
        if (named_source_scope(source) or named_official_required(exact)
                or str(proof.get('set') or '').lower() in NAMED_PRODUCT_SETS-{'pafr'}):
            if not current_named_source_matches(source, proof): missing.append(str(proof.get('productId')))
    if missing:
        raise ValueError('Named-product source/runtime mismatch: current namedProductEvidence required; '
                         'rebuild source identities before publication: ' + ','.join(sorted(missing)))


def build(input_dir=None, output_dir=None, bigweb_snapshot=None, bigweb_progress=None, catalog_path=None,
          bigweb_partial=None, shops_snapshot=None, retail_snapshots=None, cardrush_status=None,
          opportunity_cache=None):
    arguments=(input_dir,output_dir,bigweb_snapshot,bigweb_progress,catalog_path,
               bigweb_partial,shops_snapshot,retail_snapshots,cardrush_status)
    if opportunity_cache:
        from ck_opportunity_reprice import CacheWriter
        with CacheWriter(opportunity_cache) as writer:
            return _build(*arguments,cache_writer=writer)
    return _build(*arguments)


def _build(input_dir=None, output_dir=None, bigweb_snapshot=None, bigweb_progress=None, catalog_path=None,
           bigweb_partial=None, shops_snapshot=None, retail_snapshots=None, cardrush_status=None,
           cache_writer=None):
    input_dir = Path(input_dir or ROOT); output_dir = Path(output_dir or input_dir)
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    load = lambda name, default=None: read(name, input_dir, default)
    profile('start')
    compare = load('cardrush_hareruya_compare.json.gz')
    extra = read(str(shops_snapshot)) if shops_snapshot else load('japan_shops_extra.json.gz')
    if len({s['id'] for s in extra['stores']}) != len(extra['stores']):
        raise ValueError('Duplicate Japanese shop identity')
    hr = load('hareruya_prices_light.json.gz'); cr = load('cardrush_buylist_raw.json.gz'); matched = load('cardrush_buylist_matched.json.gz')
    catalog = load('hareruya_opportunity_catalog.json.gz'); fx = load('hareruya_ck_fx.json')
    hr = restore_authoritative_titles(hr, input_dir / 'hareruya_prices.json')
    retained_titles = {str(row['productId']): row.get('hareruyaVariation') for row in catalog['items']}
    hr['items'] = [repair_stored_title_names(row, retained_titles.get(str(row['productId']))) for row in hr['items']]
    del retained_titles
    bigweb = read(str(bigweb_snapshot), default={'meta': {}, 'stores': [], 'items': []}) if bigweb_snapshot else {'meta': {}, 'stores': [], 'items': []}
    if bigweb['items'] and not (bigweb.get('meta', {}).get('completedAt') and (bigweb['meta'].get('complete') is True or bigweb['meta'].get('coverage') == 'completePublicDirectory')):
        raise ValueError('BIGWEB publication requires an explicitly completed directory snapshot')
    if bigweb_partial:
        if bigweb_snapshot: raise ValueError('Choose one BIGWEB complete or partial snapshot')
        bigweb = validated_partial(bigweb_partial)
    progress = read(str(bigweb_progress), default={}) if bigweb_progress else {}
    quarantine = set()
    if progress.get('publishedSnapshotId') and progress.get('publishedSnapshotId') == bigweb.get('meta', {}).get('snapshotId'):
        quarantine = {str(x) for x in progress.get('quarantineProductIds', [])}
    profile('raw_inputs_loaded', hr=len(hr['items']), cr=len(cr['items']), catalog=len(catalog['items']), bigweb=len(bigweb['items']))
    records = list(raw_records(hr, cr, matched, compare, catalog, extra))
    # Source rows have now become independent normalized records. Release the
    # redundant raw dictionaries before adding the full retail catalogs.
    cr_item_count = len(cr.pop('items'))
    extra.pop('items')
    del matched, compare
    bigweb_item_count = len(bigweb['items'])
    bigweb_nonpositive = sum(not positive_price(r.get('buyJpy')) for r in bigweb['items'])
    profile('buy_records_normalized', records=len(records))
    retail_records, retail_stores = load_snapshots(retail_snapshots)
    profile('retail_records_loaded', records=len(retail_records))
    path = Path(catalog_path or input_dir / '.cache/hareruya-scryfall/default.jsonl.gz')
    if bigweb['items'] or any(r['store'] in ('bigweb_online', 'toretoku') for r in retail_records):
        aliases = defaultdict(set)
        for r in hr['items']:
            if r.get('name') and r.get('nameJa'): aliases[name_key(r['name'])].add(name_key(r['nameJa']))
        index, unique = bigweb_indexes(read_cards(path), aliases) if path.exists() else ({}, {})
        profile('bigweb_index_ready')
        for source in bigweb['items']:
            if str(source.get('sourceProductId') or source.get('id')) in quarantine: continue
            if not positive_price(source.get('buyJpy')): continue
            row = normalize({**source, 'store': 'bigweb_online'})
            row = normalize(resolve_bigweb(row, index, unique))
            row['identityResolved'] = row['matchStatus'] == 'verified'; records.append(row)
        bigweb.pop('items')
        for source in retail_records:
            if source['store'] not in ('bigweb_online', 'toretoku'): continue
            row = normalize(source)
            if source['store'] == 'bigweb_online': row = normalize(resolve_bigweb(row, index, unique))
            elif row['finish'] in ('foil', 'nonfoil') and row['language'] in ('EN', 'JP'):
                row = normalize(resolve(row, index))
            else: row['matchStatus'] = 'unsupportedRetailIdentity'
            source.update(row, identityResolved=row['matchStatus'] == 'verified')
        profile('bigweb_identity_resolved', buy_records=len(records))
        del index, unique, aliases
    retail_records = [r for r in retail_records if r['store'] != 'cardrush'] + resolve_cardrush([r for r in retail_records if r['store'] == 'cardrush'], path)
    profile('retail_identity_resolved', retail_records=len(retail_records))
    # Count the actual build inputs before releasing them. These are source
    # records, not a claim of source completeness or profitable print matches.
    coverage_diagnostics = {
        'hareruyaRows': len(hr['items']),
        'hareruyaEnglishRows': sum(r.get('language') == 'EN' for r in hr['items']),
        'hareruyaPositiveBuyRows': sum(positive_price((r.get('buy') or {}).get(r.get('language'))) for r in hr['items']),
        'hareruyaVerifiedEnglishRows': sum(r.get('language') == 'EN' and r.get('matchStatus') == 'verified' for r in catalog['items']),
        'hareruyaNmRetailRows': sum(positive_price(((r.get('sale') or {}).get(r.get('language')) or {}).get('NM')) for r in hr['items']),
        'hareruyaCatalogCoverage': hr.get('meta', {}).get('catalogCoverage'),
    }
    hr_item_count = len(hr['items'])
    catalog_items = [proof for proof in catalog['items'] if proof['matchStatus'] == 'verified' and proof.get('language') == 'EN']
    needed_products = {str(proof['productId']) for proof in catalog_items}
    # Retain only Hareruya source rows that can participate in the exact EN
    # retail join. Identical last-row semantics to the prior full by_product.
    by_product = {(str(x['productId']), x['language']): x for x in hr.pop('items')
                  if x['language'] == 'EN' and str(x['productId']) in needed_products}
    del catalog, needed_products
    profile('before_ck_stream')
    ck = read_ck_snapshot(input_dir / 'data.json.gz')
    cache_state = None
    if cache_writer:
        from ck_opportunity_reprice import VERSION, identity_key, identity_digest, engine_digest
        ck_keys = [identity_key(row) for row in ck['cards']]
        cache_state = {'version': VERSION, 'ckIdentity': identity_digest(ck_keys)}
    coverage_diagnostics.update(ckFullRows=len(ck['cards']), ckMissingIdentity=sum(not r.get('scryfallId') or r.get('foil') is None for r in ck['cards']))
    # Old CK foil SKUs can retain the nonfoil SID after the reference catalog
    # splits a star-number foil into its own physical printing. Use the same
    # complete-catalog proof as the Hareruya join; never strip stars globally.
    foil_split_proofs = {}
    if path.exists():
        digest = hashlib.sha256()
        with path.open('rb') as catalog_stream:
            for chunk in iter(lambda: catalog_stream.read(1024 * 1024), b''):
                digest.update(chunk)
        foil_split_proofs = build_ck_foil_split_proofs(read_cards(path), source='sha256:' + digest.hexdigest())
    ck['cards'] = [repair_ck_foil_split(row, foil_split_proofs) for row in ck['cards']]
    if cache_state is not None:
        ck_row_keys = {id(row): digest for row, digest in zip(ck['cards'], ck_keys)}
    profile('after_ck_stream', cards=len(ck['cards']))
    needed = {r.get('scryfallId') for r in chain(records, retail_records) if r.get('identityResolved')} | {r.get('scryfallId') for r in ck['cards']}
    references = identity_references(ck['cards'], path, needed, chain(records, retail_records), foil_split_proofs=foil_split_proofs)
    require_thirtieth_catalog_evidence(catalog_items, by_product, references)
    require_event_catalog_evidence(catalog_items, by_product, references)
    require_numbered_product_evidence(catalog_items, by_product, references)
    require_catalog_product_evidence(catalog_items, by_product, references)
    require_named_catalog_evidence(catalog_items, by_product, references)
    cn_indexes = chinese_name_index(ck['cards'])
    del needed
    profile('references_ready', references=len(references))
    # Explicit packaging language can correct old search-locale labels. If
    # that would collapse distinct source rows, retain original labels and
    # mark them for review rather than merging their prices.
    def language_key(row):
        return tuple(row.get(k) for k in ('store', 'sourceProductId', 'language', 'condition', 'finish'))
    explicit = {'explicitPackagingLanguage', 'unsupportedPackagingLanguage', 'conflictingPackagingLanguage'}
    candidates = {language_key(row) for row in records if row.get('languageStatus') in explicit}
    language_groups = defaultdict(list)
    if candidates:
        for row in records:
            key_value = language_key(row)
            if key_value in candidates: language_groups[key_value].append(row)
    for group in language_groups.values():
        if len(group) > 1:
            for row in group:
                row['language'] = row.get('sourceLanguage', row['language'])
                row['languageStatus'] = 'conflictingSourceLanguages'
    del language_groups, candidates
    profile('language_collisions_resolved')
    identity_mismatches = 0; cn_corrected = 0; cn_omitted = 0
    for row in chain(records, retail_records):
        row.setdefault('sourceName', row.get('name')); row['sourceCn'] = row.get('cn')
        if row.get('identityResolved') and (not name_matches_identity(row, references)
                or not treatment_matches_identity(row, references)):
            row['sourceScryfallId'] = row.pop('scryfallId', None)
            row.update(identityResolved=False, matchStatus='identityNameMismatch')
            identity_mismatches += 1
        elif row.get('identityResolved') and row.get('promoEvidence'):
            row['promoEvidence'] = complete_promo_evidence(row, references)
        elif row.get('identityResolved') and row.get('hareruyaIdentityRepairEvidence'):
            saved = row['hareruyaIdentityRepairEvidence']
            star = saved['proof']['method'] == SLD_STAR_METHOD
            surge = saved['proof']['method'] == SURGE_METHOD
            current = references[row['scryfallId']]['sldStarSplitProof' if star else 'surgeSplitProof' if surge else 'rainbowSplitProof']
            rebuild = hareruya_sld_star_evidence if star else hareruya_surge_evidence if surge else hareruya_rainbow_evidence
            row['hareruyaIdentityRepairEvidence'] = rebuild(saved['sourceRow'], current)
    usd_jpy = float(fx['rates']['JPY']); jpy_cny = float(hr['meta']['jpyCny'])
    cards = {}; buys = defaultdict(list); sales = defaultdict(list); quote_ids = set()
    def add_card(row, identity):
        if identity not in cards:
            cards[identity] = {field: row.get(field) for field in CARD_FIELDS}
            reference = references.get(row.get('scryfallId'))
            if reference and name_matches_identity(row, references): cards[identity]['name'] = reference['name']
            cards[identity]['cn'], cards[identity]['cnSource'] = trusted_chinese_name(cards[identity], cn_indexes)
            cards[identity].update(key=identity, quotes=[])
        if row.get('promoEvidence') and treatment_matches_identity(row, references):
            cards[identity]['promoEvidence'] = row['promoEvidence']
        if row.get('categoryEvidence') and treatment_matches_identity(row, references):
            cards[identity]['categoryEvidence'] = row['categoryEvidence']
        if row.get('catalogCategoryEvidence') and treatment_matches_identity(row, references):
            cards[identity]['catalogCategoryEvidence'] = row['catalogCategoryEvidence']
        if row.get('anniversaryEvidence') and treatment_matches_identity(row, references):
            cards[identity]['anniversaryEvidence'] = row['anniversaryEvidence']
        if row.get('eventEvidence') and treatment_matches_identity(row, references):
            cards[identity]['eventEvidence'] = row['eventEvidence']
            cards[identity]['_eventSource'] = row['_eventSource']
        if row.get('numberedProductEvidence') and treatment_matches_identity(row, references):
            cards[identity]['numberedProductEvidence'] = row['numberedProductEvidence']
        if row.get('catalogProductEvidence') and treatment_matches_identity(row, references):
            cards[identity]['catalogProductEvidence'] = row['catalogProductEvidence']
        if row.get('sldExactEvidence') and treatment_matches_identity(row, references):
            cards[identity]['sldExactEvidence'] = row['sldExactEvidence']
            cards[identity]['_sldExactSource'] = row['_sldExactSource']
        if row.get('namedProductEvidence') and treatment_matches_identity(row, references):
            cards[identity]['namedProductEvidence'] = row['namedProductEvidence']
        if row.get('hareruyaIdentityRepairEvidence') and treatment_matches_identity(row, references):
            cards[identity]['hareruyaIdentityRepairEvidence'] = row['hareruyaIdentityRepairEvidence']
        return cards[identity]
    record_store_counts = Counter(row['store'] for row in records)
    # Each normalized row is now used once, as the permanent offer/card graph
    # grows. Drop references to consumed records instead of retaining both.
    for position, row in enumerate(records):
        records[position] = None
        if row.get('identityResolved') and row.get('scryfallId') and row.get('finish') in SUPPORTED_TREATMENTS and row['productType'] == 'card':
            identity = key(row['scryfallId'], row['foil'], row['language'], row['finish'])
        else: identity = ':'.join(str(row.get(k, '')) for k in ('store', 'sourceProductId', 'language', 'condition', 'finish'))
        card = add_card(row, identity)
        if row.get('cn') and row['cn'] != card.get('cn'):
            if card.get('cn'): cn_corrected += 1
            else: cn_omitted += 1
        quote = make_offer(card, row['store'], row['buyJpy'], row.get('capturedAt'), row.get('sourceUrl'),
                           row['matchStatus'] == 'verified', row.get('quantity'), failed=bool(row.get('failed')), source=row)
        if quote['id'] in quote_ids: raise ValueError('Duplicate source quote ID: ' + quote['id'])
        quote_ids.add(quote['id']); card['quotes'].append(quote)
        if quote['verified'] and quote['condition'] == 'NM': buys[identity].append(quote)
    del records
    profile('buy_quote_graph_ready', cards=len(cards), quote_ids=len(quote_ids))
    # Preserve every listing but do not calculate spreads from conflicting NM
    # quotations for the same store and canonical printing.
    conflicts = 0
    for identity, offers in list(buys.items()):
        grouped = defaultdict(list)
        for q in offers: grouped[q['store']].append(q)
        valid = []
        for group in grouped.values():
            if len({q['priceJpy'] for q in group}) != 1:
                conflicts += 1
                for q in group: q['opportunityExcludedReason'] = 'conflictingQuotes'
            else: valid.append(group[0])
        buys[identity] = valid
    for proof in catalog_items:
        pid = str(proof['productId']); row = by_product.get((pid, 'EN'), {})
        price = row.get('sale', {}).get('EN', {}).get('NM')
        if not price or row.get('retailVerified') is not True: continue
        if normalize(row)['productType'] != 'card': continue
        if proof.get('promoEvidence') and not current_promo_source_matches(row, proof): continue
        if proof.get('anniversaryEvidence') and not current_thirtieth_source_matches(row, proof): continue
        if (proof.get('eventEvidence') or event_source_required(row)) and not current_event_source_matches(row, proof): continue
        if (proof.get('numberedProductEvidence') or numbered_product_source_scope(row)) and not current_numbered_product_source_matches(row, proof): continue
        if (proof.get('catalogProductEvidence') or catalog_product_source_scope(row)) and not current_catalog_product_source_matches(row, proof): continue
        if proof.get('sldExactEvidence') and not current_sld_exact_source_matches(row, proof): continue
        if proof.get('namedProductEvidence') and not current_named_source_matches(row, proof): continue
        if (catalog_category_required(row) or proof.get('catalogCategoryEvidence')) and not current_catalog_category_source_matches(row, proof): continue
        if (proof.get('categoryEvidence') or row.get('set') in CATEGORIES) and proof['finish'] in ('foil', 'nonfoil') and not current_category_source_matches(row, proof): continue
        if not proof.get('sldExactEvidence') and rainbow_source_evidence_required(row, proof) and not current_rainbow_source_matches(row, proof): continue
        if proof['finish'] not in ('foil', 'nonfoil') and not (current_special_source_matches(row, proof) or current_rainbow_source_matches(row, proof) or current_named_source_matches(row, proof) or current_sld_exact_source_matches(row, proof)): continue
        if not name_matches_identity(proof, references) or not name_matches_identity({**row, 'scryfallId': proof['scryfallId'],
                'categoryEvidence': proof.get('categoryEvidence'), 'anniversaryEvidence': proof.get('anniversaryEvidence')}, references): continue
        current_proof = {**proof, 'store': 'hareruya', 'rawSet': row.get('set'),
                         'variation': row.get('variation'), 'language': row.get('language'),
                         '_eventSource': event_source_identity(row),
                         'sourceProductId': pid,
                         '_sldExactSource': {k: row.get(k) for k in sld_exact_source_fields(proof.get('sldExactEvidence'))}}
        if not treatment_matches_identity(current_proof, references): continue
        identity = key(proof['scryfallId'], proof['finish'] == 'foil', 'EN', proof['finish'])
        source = normalize({**current_proof, 'sourceProductId': pid, 'sourceCn': row.get('cn'), 'foil': proof['finish'] == 'foil', 'condition': 'NM', 'conditionBasis': 'Explicit NM retail table'})
        if source.get('promoEvidence'): source['promoEvidence'] = complete_promo_evidence(source, references)
        card = add_card(source, identity)
        sales[identity].append(make_offer(card, 'hareruya', price, row.get('saleCapturedAt'), row.get('saleUrl'),
                            quantity=(row.get('saleStock') or {}).get('EN', {}).get('NM'), failed=bool(row.get('saleCaptureError')), source=source))
    del catalog_items, by_product
    retail_count = len(retail_records)
    retail_matched = sum(r.get('identityResolved', False) for r in retail_records)
    retail_summaries = {sid: retail_summary(source, [r for r in retail_records if r['store'] == sid])
                        for sid, source in retail_stores.items()}
    for position, row in enumerate(retail_records):
        retail_records[position] = None
        if (not row.get('identityResolved') or row.get('productType') != 'card'
                or row.get('finish') not in ('foil', 'nonfoil') or row.get('language') not in ('EN', 'JP')
                or row.get('condition') not in ('NM', 'NM_RANGE')): continue
        identity = key(row['scryfallId'], row['finish'] == 'foil', row['language'])
        card = add_card(row, identity)
        sales[identity].append(make_offer(card, row['store'], row['saleJpy'], row['capturedAt'], row['sourceUrl'],
                                          quantity=row.get('quantity'), failed=row.get('failed', False), source=row))
    del retail_records
    profile('retail_quote_graph_ready', cards=len(cards))
    recent_ck = read_ck_snapshot(input_dir / 'hareruya_ck_retail.json.gz', {'meta': {}, 'cards': []})
    if cache_state is not None:
        recent_keys = [identity_key(row) for row in recent_ck['cards']]
        cache_state['recentIdentity'] = identity_digest(recent_keys)
    recent_ck['cards'] = [repair_ck_foil_split(row, foil_split_proofs) for row in recent_ck['cards']]
    if cache_state is not None:
        recent_row_keys = {id(row): digest for row, digest in zip(recent_ck['cards'], recent_keys)}
    del foil_split_proofs
    profile('recent_ck_streamed', cards=len(recent_ck['cards']))
    recent_skus = defaultdict(list)
    for row in recent_ck['cards']: recent_skus[row['sku']].append(row)
    ck_index = defaultdict(list)
    unknown_ck_finishes = set()
    event_physical = event_physical_index(ref.get('treatmentPrint') for ref in references.values())
    numbered_claims = numbered_ck_claim_index(ck['cards'], (ref.get('treatmentPrint') for ref in references.values()))
    catalog_claims = catalog_product_physical_index(ref.get('treatmentPrint') for ref in references.values())
    named_claims = named_physical_index(ref.get('treatmentPrint') for ref in references.values())
    sld_exact_proofs = {sid: ref['sldExactProof'] for sid, ref in references.items() if ref.get('sldExactProof')}
    for recent_row in recent_ck['cards']:
        unknown_ck_finishes.update(exact['id'] for exact in event_conflicting_claims(recent_row, event_physical))
        for sid, status in sld_exact_ck_claims(recent_row, sld_exact_proofs):
            finish = sld_exact_finish(recent_row, sld_exact_proofs[sid])
            full = references[sid].get('sldExactCurrentCKByFinish', {}).get(finish)
            if status == 'unknown' or not full or recent_row.get('sku') != full.get('sku'):
                unknown_ck_finishes.add(sid)
    for row in ck['cards']:
        ref = references.get(row.get('scryfallId'), {})
        unknown_ck_finishes.update(sid for sid, status in sld_exact_ck_claims(row, sld_exact_proofs) if status == 'unknown')
        if not row.get('scryfallId') or NON_ENGLISH.search(row.get('edition', '') + ' ' + row.get('variation', '')): continue
        if proven_other_list_product(row, ref.get('treatmentPrint'), ref.get('namedOtherProductCandidates')): continue
        unknown_ck_finishes.update(exact['id'] for exact in event_conflicting_claims(row, event_physical))
        unknown_ck_finishes.update(exact['id'] for exact in numbered_ck_conflicting_claims(row, numbered_claims))
        unknown_ck_finishes.update(exact['id'] for exact in catalog_product_conflicting_claims(row, catalog_claims))
        unknown_ck_finishes.update(exact['id'] for exact in named_conflicting_claims(row, named_claims))
        if not (event_official_required(ref.get('treatmentPrint')) or named_official_required(ref.get('treatmentPrint')) or catalog_product_official_required(ref.get('treatmentPrint'))) and ck_print_number_conflict(row, ref.get('treatmentPrint')): continue
        treatment = ck_finish_from_reference(row, ref)
        if treatment not in SUPPORTED_TREATMENTS:
            unknown_ck_finishes.add(row['scryfallId'])
            continue
        if treatment not in ('foil', 'nonfoil'):
            exact = ref.get('treatmentPrint')
            if not ref.get('sldExactProof') and not official_treatment_supported(exact, treatment): continue
            if row.get('scryfallSet') and str(row['scryfallSet']).lower() != exact['set']: continue
            if row.get('collectorNumber') and number(row['collectorNumber']) != number(exact['collector_number']): continue
        if not name_matches_identity(row, references): continue
        identity = key(row['scryfallId'], row['foil'], 'EN', treatment)
        if identity in cards: ck_index[identity].append(row)
    for identity, rows in ck_index.items():
        if len(rows) != 1: continue
        row = rows[0]; card = cards[identity]; recent_rows = recent_skus.get(row['sku'], [])
        # A contradictory boolean cannot narrow an unresolved rival's finish.
        if row['scryfallId'] in unknown_ck_finishes:
            continue
        row, observed, source_time = newer_ck_quote(row, ck['meta'], recent_rows[0] if len(recent_rows) == 1 else None,
                                                 recent_ck['meta'], references.get(row['scryfallId']))
        source = normalize({**card, 'sourceProductId': row['sku'], 'condition': 'NM', 'matchStatus': 'verified', 'conditionBasis': 'Explicit CK NM retail / standard buylist'})
        exact = references.get(row['scryfallId'], {}).get('treatmentPrint') or {}
        if card.get('eventEvidence'):
            event_ref = references[row['scryfallId']]
            current_event = event_pair_evidence(card['_eventSource'], row, exact,
                event_ref['_eventCatalog'].group(card['_eventSource']), event_ref['_eventCKClaims'])
            if not current_event: continue
            source['eventEvidence'] = current_event
            source['_eventSource'] = card['_eventSource']
        if card.get('numberedProductEvidence'):
            current_numbered = numbered_product_pair_evidence(card['numberedProductEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('numberedProductCandidates'))
            if not current_numbered: continue
            source['numberedProductEvidence'] = current_numbered
        if card.get('catalogProductEvidence'):
            current_product = catalog_product_pair_evidence(card['catalogProductEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('catalogProductCandidates'))
            if not current_product: continue
            source['catalogProductEvidence'] = current_product
        if card.get('sldExactEvidence'):
            current_sld = sld_exact_pair_evidence(card['_sldExactSource'], row, references[row['scryfallId']].get('sldExactProof'))
            if not current_sld: continue
            source['sldExactEvidence'] = current_sld
            source['_sldExactSource'] = card['_sldExactSource']
        if card.get('namedProductEvidence'):
            current_named = named_pair_evidence(card['namedProductEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('namedProductCandidates'))
            if not current_named: continue
            source['namedProductEvidence'] = current_named
        if card.get('anniversaryEvidence'):
            current_anniversary = thirtieth_pair_evidence(card['anniversaryEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('anniversaryCandidates'))
            if not current_anniversary: continue
            source['anniversaryEvidence'] = current_anniversary
        if card.get('catalogCategoryEvidence'):
            current_directory = catalog_category_pair_evidence(card['catalogCategoryEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('catalogCategoryCandidates'))
            if not current_directory: continue
            source['catalogCategoryEvidence'] = current_directory
        if card.get('categoryEvidence'):
            current_category = category_pair_evidence(card['categoryEvidence']['hareruya'], row, exact,
                references[row['scryfallId']].get('categoryCandidates'))
            if not current_category: continue
            source['categoryEvidence'] = current_category
        if not source.get('eventEvidence') and set(exact.get('promo_types') or []) & {'prerelease', 'promopack'}:
            if not card.get('promoEvidence'): continue
            current_promo = promo_pair_evidence(card['promoEvidence']['hareruya'], row, exact,
                                               references[row['scryfallId']].get('promoCandidates'))
            if not current_promo: continue
            source['promoEvidence'] = current_promo
        if row.get('ckIdentityRepairEvidence'):
            source.update({k: row[k] for k in ('sourceScryfallId', 'sourceCollectorNumber',
                'sourceScryfallSet', 'ckIdentityRepairEvidence') if k in row})
        if card['finish'] not in ('foil', 'nonfoil'):
            source['treatmentEvidence'] = {**card['treatmentEvidence'], 'ckSku': row['sku'], 'ckVariation': row.get('variation', '')}
            if card['finish'] in STRICT_NAMED_TREATMENTS:
                source['treatmentEvidence']['ckSourceFields'] = {k: row.get(k) for k in
                    ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'edition', 'foil', 'variation')}
        if cache_state is not None:
            recent_row = recent_rows[0] if len(recent_rows) == 1 else None
            recent_key = (recent_row_keys[id(recent_row)] if recent_ck_compatible(
                rows[0], recent_row, references.get(rows[0]['scryfallId'])) else None)
            cache_writer.add_template({'fullKey': ck_row_keys[id(rows[0])], 'recentKey': recent_key,
                'card': {k: v for k, v in card.items() if k != 'quotes' and not k.startswith('_')},
                'offer': make_offer(card, 'ck', 1, observed, row['ckUrl'], quantity=1,
                                    currency='USD', original=1, source=source),
                'sales': list(sales.get(identity, [])), 'buys': list(buys.get(identity, []))})
        conditions = row.get('conditions', {}); cost = float(conditions.get('nm_price') or 0)
        if cost > 0:
            sales[identity].append({**make_offer(card, 'ck', cost * usd_jpy, observed, row['ckUrl'], quantity=conditions.get('nm_qty'), currency='USD', original=cost, source=source), 'sourceTimeRaw': source_time})
        if row.get('cashUsd', 0) > 0 and row.get('qtyBuying', 0) > 0:
            buys[identity].append({**make_offer(card, 'ck', row['cashUsd'] * usd_jpy, observed, row['ckUrl'], quantity=row['qtyBuying'], currency='USD', original=row['cashUsd'], source=source), 'sourceTimeRaw': source_time})
    del ck_index, unknown_ck_finishes, recent_skus, references, cn_indexes
    ck.pop('cards'); recent_ck.pop('cards')
    profile('ck_join_ready', cards=len(cards))
    opportunities = []
    ck_hareruya_comparisons = []
    for identity, offers in sales.items():
        sellers = defaultdict(list)
        for q in offers: sellers[q['store']].append(q)
        for group in sellers.values():
            # Each new retail SKU is independently quoted. Do not silently drop
            # known-stock SKUs because another condition range shares a print.
            if len(group) != 1 and not all(q.get('retailSource') for q in group): continue
            for sale in group:
                for buy in buys.get(identity, []):
                    result = opportunity(cards[identity], sale, buy, at, fresh(fx.get('sourceAt'), at, 72))
                    if result: opportunities.append(result)
                    comparison = ck_hareruya_comparison(cards[identity], sale, buy, at, fresh(fx.get('sourceAt'), at, 72))
                    if comparison: ck_hareruya_comparisons.append(comparison)
                    if result and cache_state is not None and sale['store'] != 'ck' and buy['store'] != 'ck':
                        cache_writer.add_static({'card': {k: v for k, v in cards[identity].items()
                            if k != 'quotes' and not k.startswith('_')}, 'sale': sale, 'buy': buy})
    opportunities.sort(key=lambda x: -x['grossJpy'])
    ck_hareruya_comparisons.sort(key=lambda x: -x['grossJpy'])
    profile('opportunities_ready', opportunities=len(opportunities))
    for published_card in cards.values():
        published_card.pop('_sldExactSource', None)
        published_card.pop('_eventSource', None)
    rows = sorted((c for c in cards.values() if c['quotes']), key=lambda x: x['key'])
    del cards, buys, sales
    for card in rows:
        if len({q['condition'] for q in card['quotes']}) > 1: card['condition'] = 'mixed'
        card['matchStatus'] = 'verified' if any(q['verified'] for q in card['quotes']) else card['matchStatus']
    sources = [
        {'id': 'hareruya', 'name': '晴屋', **hareruya_coverage_metadata(hr['meta'], at), 'catalogItems': hr_item_count, 'url': 'https://www.hareruyamtg.com/ja/purchase/', 'capturedAt': hr['meta'].get('lastSuccessfulAt'), 'exclusions': {'nonPositivePrice': hr_item_count - record_store_counts['hareruya']}},
        {'id': 'cardrush', 'name': 'Card Rush', 'status': 'ok', 'coverageStatus': 'snapshotComplete', 'catalogItems': cr_item_count, 'coverage': '公开清单全部正价；未核对版本也保留展示', 'url': 'https://cardrush.media/mtg/buying_prices', 'capturedAt': cr['meta'].get('collectedAt'), 'exclusions': {'nonPositivePrice': cr_item_count - record_store_counts['cardrush']}},
        *[dict(x) for x in extra['stores']], *[dict(x) for x in bigweb.get('stores', [])],
    ]
    if not any(s['id'] == 'dorasuta' for s in sources):
        sources.append({'id': 'dorasuta', 'name': '龙星 Dragon Star', 'status': 'unavailable', 'coverageStatus': 'unavailable', 'coverage': '接口返回 HTTP 403，尚未接入', 'url': 'https://buy.dorasuta.jp/mtg/product-list', 'rows': 0})
    if progress or bigweb_snapshot or bigweb_partial:
        bw = next((x for x in sources if x['id'] == 'bigweb_online'), None)
        if bw is None:
            bw = {'id': 'bigweb_online', 'name': 'BIGWEB', 'status': 'collecting', 'coverageStatus': 'collecting', 'coverage': '公开在线回收目录，已核实记录分批发布', 'url': 'https://www.bigweb.co.jp/ja/purchase/mtg'}; sources.append(bw)
        bw['progress'] = progress
        if bigweb_item_count:
            bm = bigweb.get('meta', {})
            bw['coverageStatus'] = 'snapshotComplete' if bm.get('complete') is True or bm.get('coverage') == 'completePublicDirectory' else 'partial'
            bw['snapshotId'] = bm.get('snapshotId'); bw['completedAt'] = bm.get('completedAt')
            bw['catalogItems'] = bm.get('totalCatalogItems', bm.get('reportedItems', bigweb_item_count))
            bw['exclusions'] = dict(bm.get('exclusions') or {'nonPositivePrice': bigweb_nonpositive})
            if quarantine: bw['exclusions']['refreshQuarantined'] = len(quarantine)
            if bigweb_partial:
                bw.update(status='partial', coverageStatus='partial', coverage='已核实的公开回收报价；全目录扫描及缺口核对仍在进行',
                          capturedAt=bm.get('capturedAt') or bm.get('generatedAt'),
                          catalogCoverage={k: bm.get(k) for k in ('reportedItems', 'observedItems', 'scanFinished', 'duplicateItems', 'conflictingItems', 'missingItems', 'reconciliation')})
                if bm.get('scanFinished'):
                    bw['coverage'] = '已扫描所有初始公开分页；计数、重复与冲突核对结果另列，不代表全目录完整'
                elif bm.get('reviewedPagesSubset') is True:
                    bw['coverage'] = '仅含已核验的部分公开报价，非完整目录；报价时间见各条记录'
                    bw['catalogCoverage']['reviewedPagesSubset'] = True
    next(x for x in sources if x['id'] == 'cardrush').update(source_health(cr['meta'], read(str(cardrush_status)) if cardrush_status else load('cardrush_buylist_status.json', default={}), datetime.fromisoformat(at)))
    all_quotes = defaultdict(list)
    for card in rows:
        for q in card['quotes']: all_quotes[q['store']].append(q)
    for source in sources:
        quotes = all_quotes[source['id']]
        source.update(displayQuotes=len(quotes), validQuotes=len(quotes), verifiedQuotes=sum(q['verified'] for q in quotes),
                      recentQuotes=sum(quote_fresh(q, at) for q in quotes), cardQuotes=sum(q['productType'] == 'card' for q in quotes),
                      sealedQuotes=sum(q['productType'] == 'sealed' for q in quotes), uniquePrints=len({(q['scryfallId'], q['language'], q['finish']) for q in quotes if q['verified']}))
        source.setdefault('catalogItems', len({q['sourceProductId'] for q in quotes})); source.setdefault('exclusions', {})
        source.setdefault('coverageStatus', 'curated' if source['id'] in ('bigmagic', 'toretoku') else 'partial')
        source['matchReasons'] = dict(Counter(q['matchStatus'] for q in quotes))
    del all_quotes
    for sid, source in retail_stores.items():
        registered = next((s for s in sources if s['id'] == sid), None)
        if registered is None:
            registered = {'id': sid, 'name': source['name'], 'url': source['url'], 'status': 'retailOnly',
                          'coverageStatus': 'retailOnly', 'coverage': '已接入售价；尚无回收目录', 'displayQuotes': 0,
                          'validQuotes': 0, 'cardQuotes': 0, 'sealedQuotes': 0, 'verifiedQuotes': 0}
            sources.append(registered)
        registered['retail'] = retail_summaries[sid]
    meta = {'schemaVersion': 2, 'generatedAt': at, 'rows': len(rows), 'validQuotes': len(quote_ids), 'opportunities': len(opportunities), 'conflictingQuotesExcluded': conflicts,
            'usdJpy': usd_jpy, 'jpyCny': jpy_cny, 'fxSourceAt': fx.get('sourceAt'), 'fxSource': 'https://open.er-api.com/v6/latest/USD',
            'ckObservedAt': ck['meta']['generatedAt'], 'ckSourceTimeRaw': ck['meta'].get('cardKingdomCreatedAt'),
            'ckRecentObservedAt': recent_ck['meta'].get('capturedAt'), 'ckRecentSourceTimeRaw': recent_ck['meta'].get('sourceCreatedAtRaw'),
            'scope': 'All positive source quotes displayed; spreads require exact printing, same language/finish, card product, NM buy grade, and NM sale grade or explicitly reviewed Card Rush NM-to-NM-minus range.',
            'retailSources': ['ck', 'hareruya'] + sorted(retail_stores), 'buySources': ['ck'] + [s['id'] for s in sources if s['displayQuotes']],
            'additionalRetailQuotes': retail_count,
            'additionalRetailMatched': retail_matched, 'coverageDiagnostics': coverage_diagnostics}
    meta.update(bigwebSnapshotId=bigweb.get('meta', {}).get('snapshotId'), bigwebCompletedAt=bigweb.get('meta', {}).get('completedAt'))
    meta.update(ckHareruyaComparisonMinRatio=CK_HARERUYA_COMPARISON_MIN_RATIO,
                ckHareruyaComparisonRows=len(ck_hareruya_comparisons))
    meta.update(bigwebCoverage=bigweb.get('meta', {}).get('coverage'), bigwebComplete=bool(bigweb.get('meta', {}).get('complete') is True or bigweb.get('meta', {}).get('coverage') == 'completePublicDirectory'))
    meta.update(identityNameMismatchesExcluded=identity_mismatches, sourceCnCorrected=cn_corrected, sourceCnOmitted=cn_omitted)
    shards = []
    for source in sources:
        for product_type in ('card', 'sealed'):
            selected = ({**card, 'quotes': [q for q in card['quotes'] if q['store'] == source['id'] and q['productType'] == product_type]}
                        for card in rows if card['productType'] == product_type and any(q['store'] == source['id'] for q in card['quotes']))
            pending = output_dir / 'japan-data' / 'pending.json.gz'
            row_count, quote_count = write_items(pending.name, selected, pending.parent)
            if not row_count:
                pending.unlink()
                continue
            digestor = hashlib.sha256()
            with pending.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''): digestor.update(chunk)
            digest = digestor.hexdigest(); size = pending.stat().st_size
            name = f"japan-data/{source['id']}-{product_type}-{digest[:16]}.json.gz"
            path = output_dir / name; path.parent.mkdir(parents=True, exist_ok=True)
            pending.replace(path)
            shards.append({'store': source['id'], 'productType': product_type, 'url': name, 'sha256': digest,
                           'bytes': size, 'rows': row_count, 'quotes': quote_count})
    profile('shards_written', shards=len(shards))
    manifest = {'schemaVersion': 2, 'meta': meta, 'stores': sources, 'shards': shards}
    write('japan-market.json.gz', {'meta': meta, 'stores': sources, 'items': rows}, output_dir)
    write('japan-opportunities.json.gz', {'meta': meta, 'stores': sources, 'items': opportunities,
          'ckHareruyaComparisons': ck_hareruya_comparisons}, output_dir)
    write('japan-sources.json', {'meta': meta, 'stores': sources}, output_dir)
    write('japan-market-manifest.json', manifest, output_dir)
    if cache_state is not None:
        cache_state.update(meta=dict(meta), stores=sources, engineSha256=engine_digest(Path(__file__).parent))
        cache_writer.finish(cache_state)
        profile('opportunity_cache_written', templates=cache_writer.templates)
    current = {s['url'] for s in shards}
    for path in (output_dir / 'japan-data').glob('*.json.gz'):
        if re.fullmatch(r'[a-z0-9_]+-(?:card|sealed)-[a-f0-9]{16}\.json\.gz', path.name) and str(path.relative_to(output_dir)) not in current:
            path.unlink()
    profile('complete', rows=len(rows))
    print(json.dumps({'meta': meta, 'stores': sources, 'shards': shards}, ensure_ascii=False))
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cardrush-status', type=Path)
    parser.add_argument('--input-dir', type=Path, default=ROOT)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--bigweb-snapshot', type=Path)
    parser.add_argument('--bigweb-progress', type=Path)
    parser.add_argument('--bigweb-partial', type=Path)
    parser.add_argument('--shops-snapshot', type=Path)
    parser.add_argument('--catalog', type=Path)
    parser.add_argument('--retail-snapshot', action='append', type=Path, default=[])
    parser.add_argument('--opportunity-cache', type=Path)
    args = parser.parse_args()
    args.bigweb_partial = pages_bigweb_snapshot(args.input_dir, args.bigweb_snapshot,
                                               args.bigweb_progress, args.bigweb_partial)
    build(args.input_dir, args.output_dir, args.bigweb_snapshot, args.bigweb_progress, args.catalog,
          args.bigweb_partial, args.shops_snapshot, args.retail_snapshot, args.cardrush_status,
          args.opportunity_cache)

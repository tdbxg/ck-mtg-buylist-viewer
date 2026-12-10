"""Pinned directory identities, complete official groups and current shop rows."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as star_fixture
import hareruya_catalog_category_identity as directory_identity
from hareruya_capture import Document, listing_rows
from hareruya_catalog_category_identity import (PAGES, PAGES_SHA256, canonical_bytes, SOURCE_FIELDS,
    catalog_category_descriptor, catalog_category_pair_evidence, revalidate_catalog_category_evidence,
    physical_candidates, unique_catalog_category_print, ck_catalog_category_matches)
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog, build_feed
from build_japan_market import restore_authoritative_titles
from build_hareruya_frontend_payload import trim_item

AT = '2026-12-10T04:56:33+00:00'
PRODUCTS = ('70095', '22924', '23374')


def example(product='70095'):
    values = json.loads((Path(__file__).parent / 'fixtures/hareruya_catalog_category_real.json').read_text())
    return copy.deepcopy(next(r for r in values if r['productId'] == product))


class DirectoryIdentityTests(unittest.TestCase):
    def test_all_pinned_rows_reproduce_complete_hash_checked_official_html(self):
        self.assertEqual(hashlib.sha256(canonical_bytes(PAGES)).hexdigest(), PAGES_SHA256)
        paths = Path(__file__).parent / 'fixtures/hareruya_catalog_category_pages'
        bodies = {hashlib.sha256(body).hexdigest(): body for path in paths.glob('*.gz') for body in [gzip.decompress(path.read_bytes())]}
        self.assertEqual(len(bodies), 3)
        for page in PAGES:
            body = bodies[page['bodySha256']]; html = body.decode(); doc = Document(html).root
            self.assertEqual(next(doc.find_all(lambda n: n.tag == 'title')).text(), page['pageTitle'])
            selected = [{'value': o.attrs['value'], 'name': o.text()}
                        for s in doc.find_all(lambda n: n.tag == 'select' and n.attrs.get('name') == 'cardset')
                        for o in s.find_all(lambda n: n.tag == 'option' and 'selected' in n.attrs)]
            langs = [n.attrs.get('value') for n in doc.find_all(lambda n: n.tag == 'input' and n.attrs.get('name') == 'language[]' and 'checked' in n.attrs)]
            self.assertEqual(selected, [page['selectedCategory']]); self.assertEqual(langs, ['2'])
            self.assertEqual([{k: r.get(k) for k in SOURCE_FIELDS} for r in listing_rows(html)], page['products'])

    def test_real_two_series_and_explicit_foil_preserve_original_source_fields(self):
        for product in PRODUCTS:
            ex = example(product); before = copy.deepcopy(ex)
            row, ck, exact, group = (ex[k] for k in ('source', 'ck', 'official', 'officialCandidates'))
            proof = catalog_category_pair_evidence(row, ck, exact, group)
            self.assertIsNotNone(proof)
            self.assertEqual(proof['finish'], 'foil' if row['foil'] else 'nonfoil')
            self.assertEqual(proof['hareruya']['set'], row['set'])
            self.assertTrue(revalidate_catalog_category_evidence(proof, exact, group, row, ck))
            self.assertIsNone(catalog_category_pair_evidence(row, ck, exact))
            self.assertFalse(revalidate_catalog_category_evidence(proof, exact))
            self.assertEqual(ex, before)

    def test_unknown_product_scope_title_language_or_directory_evidence_rejects(self):
        for product in PRODUCTS:
            row = example(product)['source']
            for change in ({'productId': '999999999'}, {'set': 'CMA'}, {'language': 'JP'},
                           {'name': 'Another Card'}, {'collectorNumber': '1'}, {'foil': not row['foil']},
                           {'variation': row['variation'] + ' Unknown'}):
                self.assertIsNone(catalog_category_descriptor({**row, **change}))
            evidence = row['identityEvidence']
            for change in ({'title': 'Other'}, {'language': 'JP'}, {'kind': 'officialDetail'},
                           {'url': evidence['url'].replace('?lang=EN', '?lang=JP')},
                           {'listingUrl': evidence['listingUrl'].replace('cardset=', 'wrongset=')},
                           {'listingUrl': evidence['listingUrl'] + '&cardset=169'},
                           {'listingUrl': evidence['listingUrl'] + '&name=Other'},
                           {'listingUrl': evidence['listingUrl'].replace('https:', 'http:')},
                           {'listingUrl': evidence['listingUrl'].replace('www.hareruyamtg.com', 'example.test')}):
                self.assertIsNone(catalog_category_descriptor({**row, 'identityEvidence': {**evidence, **change}}))

    def test_three_basic_land_variants_remain_ambiguous(self):
        for product in ('70090', '70092', '70093'):
            ex = example(product)
            self.assertGreater(len(physical_candidates(ex['source'], ex['officialCandidates'])), 1)
            self.assertIsNone(unique_catalog_category_print(ex['source'], ex['officialCandidates']))

    def test_unknown_physical_rival_is_counted_and_current_official_metadata_required(self):
        for product in PRODUCTS:
            ex = example(product); row, exact = ex['source'], ex['official']
            for change in ({'promo_types': ['unknown']}, {'illustration_id': 'other'}, {'digital': None},
                           {'collector_number': '999'}):
                self.assertIsNone(unique_catalog_category_print(row, [exact, {**exact, **change, 'id': 'rival'}]))
            for change in ({'digital': None}, {'digital': True}, {'set_name': 'Other Set'},
                           {'promo_types': ['galaxyfoil']}, {'oversized': True}, {'lang': 'ja'},
                           {'finishes': ['etched']}, {'layout': 'token'}):
                self.assertIsNone(unique_catalog_category_print(row, [{**exact, **change}]))

    def test_current_ck_edition_finish_name_and_same_print_required(self):
        for product in PRODUCTS:
            ex = example(product); ck, exact = ex['ck'], ex['official']
            for change in ({'sku': ''}, {'ckName': ''}, {'ckName': 'Other'}, {'name': 'Other'},
                           {'foil': not ck['foil']}, {'variation': 'Galaxy Foil'}, {'variation': 'Unknown'},
                           {'edition': 'Japanese'}, {'scryfallId': 'other'}, {'scryfallSet': 'other'},
                           {'collectorNumber': '999'}):
                self.assertFalse(ck_catalog_category_matches({**ck, **change}, exact))


class DirectoryMarketTests(unittest.TestCase):
    render = star_fixture.SLDStarPipelineTests.render

    def fixture(self, product='70095'):
        ex = example(product); row, ck, official = ex['source'], ex['ck'], ex['officialCandidates']
        row.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                   saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        hr = {'meta': {'jpyCny': 0.05, 'generatedAt': AT, 'items': 1}, 'items': [row]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'fixed-official-fixture', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified', catalog['items'][0])
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail,
                     'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official

    def test_both_directions_preserve_quotes_stock_time_and_original_set(self):
        for product in PRODUCTS:
            data, official = self.fixture(product); before = copy.deepcopy((data, official))
            rows, quotes = self.render(data, official)
            self.assertEqual(len(rows), 2); self.assertTrue(all(q['verified'] for q in quotes))
            forward = next(r for r in rows if r['sale']['store'] == 'ck')
            reverse = next(r for r in rows if r['sale']['store'] == 'hareruya')
            self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20, 3))
            self.assertEqual((forward['buy']['priceJpy'], reverse['sale']['priceJpy']), (8000, 10))
            for route in rows:
                for q in (route['sale'], route['buy']):
                    self.assertEqual(q['capturedAt'], AT)
                    self.assertEqual(q['catalogCategoryEvidence']['hareruya']['set'], example(product)['rawSet'])
            self.assertEqual((data, official), before)

    def test_missing_proof_or_current_source_conflict_never_uses_generic_fallback(self):
        for product in PRODUCTS:
            for mode in ('missing_proof', 'canonical_set', 'canonical_set_title', 'source_evidence',
                         'source_title', 'source_name', 'source_foil', 'source_language', 'no_official',
                         'official_rival', 'wrong_directory_proof', 'wrong_official_proof'):
                with self.subTest(product=product, mode=mode):
                    data, official = self.fixture(product); saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    row = data['hareruya_prices_light.json.gz']['items'][0]
                    if mode in ('missing_proof', 'canonical_set', 'canonical_set_title'):
                        saved.pop('catalogCategoryEvidence')
                        if mode != 'missing_proof':
                            oldset = row['set']; row.update(set=saved['set'], collectorNumber=saved['collectorNumber'])
                            if mode == 'canonical_set_title': row['variation'] = row['variation'].replace(oldset, saved['set'])
                    elif mode == 'source_evidence': row['identityEvidence']['listingUrl'] += '&cardset=999'
                    elif mode == 'source_title': row['variation'] += ' Unknown'
                    elif mode == 'source_name': row['name'] = 'Other'
                    elif mode == 'source_foil': row['foil'] = not row['foil']
                    elif mode == 'source_language': row['language'] = 'JP'
                    elif mode == 'no_official': official.clear()
                    elif mode == 'official_rival': official.append({**official[0], 'id': 'rival', 'promo_types': ['unknown']})
                    elif mode == 'wrong_directory_proof': saved['catalogCategoryEvidence']['directoryProof']['page']['bodySha256'] = '0' * 64
                    elif mode == 'wrong_official_proof': saved['catalogCategoryEvidence']['official']['set_name'] = 'Other'
                    if mode in ('canonical_set', 'canonical_set_title') and product in ('22924', '23374'):
                        # CMA is now bound to the actual Commander's Arsenal
                        # directory; rewriting the source label cannot bypass
                        # its stricter current-product publication gate.
                        with self.assertRaisesRegex(ValueError, 'Catalog-product source/runtime mismatch'):
                            self.render(data, official)
                    else:
                        rows, quotes = self.render(data, official)
                        self.assertEqual(rows, []); self.assertFalse(any(q['verified'] for q in quotes))

    def test_current_ck_conflicts_block_routes_and_recent_conflicts_keep_old_quotes(self):
        for product in PRODUCTS:
            for changes in ({'ckName': 'Other'}, {'name': 'Other'}, {'variation': 'Unknown'}, {'foil': not example(product)['ck']['foil']}):
                data, official = self.fixture(product)
                for name in ('data.json.gz', 'hareruya_ck_retail.json.gz'): data[name]['cards'][0].update(changes)
                self.assertEqual(self.render(data, official)[0], [])
                data, official = self.fixture(product)
                recent = data['hareruya_ck_retail.json.gz']; recent['meta']['capturedAt'] = '2026-12-10T05:00:00+00:00'
                recent['cards'][0].update(conditions={'nm_price': 22, 'nm_qty': 8}, cashUsd=120, **changes)
                routes, _ = self.render(data, official)
                forward = next(r for r in routes if r['sale']['store'] == 'ck')
                reverse = next(r for r in routes if r['sale']['store'] == 'hareruya')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20, 3))
                self.assertEqual(reverse['buy']['originalPrice'], 100)
                self.assertEqual(forward['sale']['capturedAt'], AT)

    def test_compact_runtime_restores_only_missing_same_snapshot_directory_evidence(self):
        data, official = self.fixture(); raw = data['hareruya_prices_light.json.gz']
        light = {'meta': copy.deepcopy(raw['meta']), 'items': [trim_item(raw['items'][0])]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'raw.json'; path.write_text(json.dumps(raw))
            restored = restore_authoritative_titles(light, path)
            self.assertEqual(restored['items'][0]['identityEvidence'], raw['items'][0]['identityEvidence'])
            data['hareruya_prices_light.json.gz'] = restored
            self.assertEqual(len(self.render(data, official)[0]), 2)
            for evidence in ({}, None, {**raw['items'][0]['identityEvidence'], 'listingUrl': 'https://example.test/'}):
                bad = copy.deepcopy(light); bad['items'][0]['identityEvidence'] = evidence
                out = restore_authoritative_titles(bad, path)
                self.assertEqual(out['items'][0]['identityEvidence'], evidence)
                data['hareruya_prices_light.json.gz'] = out
                self.assertEqual(self.render(data, official)[0], [])
            for change in ({'name': 'Other'}, {'set': 'OTHER'}, {'collectorNumber': '999'},
                           {'foil': True}, {'buy': {'EN': 7999}}, {'buyCapturedAt': '2026-12-01T00:00:00Z'},
                           {'variation': 'Another current title'}):
                bad = copy.deepcopy(light); bad['items'][0].update(change)
                out = restore_authoritative_titles(bad, path)
                self.assertNotIn('identityEvidence', out['items'][0])
            changed = copy.deepcopy(raw); changed['meta']['generatedAt'] = '2026-12-09T00:00:00Z'; path.write_text(json.dumps(changed))
            with self.assertRaises(ValueError): restore_authoritative_titles(light, path)


class DirectoryConflictTests(unittest.TestCase):
    render = star_fixture.SLDStarPipelineTests.render

    def fixture(self, same_price=False, stock=3, invalid_source=False):
        ex = example('23779'); row, ck = ex['source'], ex['ck']
        # Two explicitly synthetic products from the SAME proven directory.
        # Real PID 22906 is Commander's Arsenal, a different physical printing,
        # so it must no longer serve as a same-print duplicate of PID 23779.
        canonical = copy.deepcopy(row)
        canonical['productId'] = '99923779'
        canonical['identityEvidence']['url'] = 'https://www.hareruyamtg.com/ja/purchase/detail/99923779?lang=EN'
        binding = copy.deepcopy(directory_identity._bindings()['23779'])
        binding['product'] = {k: canonical.get(k) for k in SOURCE_FIELDS}
        synthetic_binding = patch.dict(directory_identity._bindings(), {'99923779': binding})
        synthetic_binding.start(); self.addCleanup(synthetic_binding.stop)
        for field in ('saleUrl', 'buyUrl'):
            if canonical.get(field): canonical[field] = canonical[field].replace('/23779', '/99923779')
        for r, price in ((row, 8000), (canonical, 8000 if same_price else 9000)):
            r.update(buy={'EN': price}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                     saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        if invalid_source: row['identityEvidence']['listingUrl'] += '&name=Other'
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': stock}, cashUsd=100, qtyBuying=4)
        hr = {'meta': {'jpyCny': 0.05, 'generatedAt': AT, 'items': 2}, 'items': [row, canonical]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        official = ex['officialCandidates']
        resolutions, identities = build_proofs(iter(official), hr, AT, 'fixed-full-official', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        feed = build_feed(hr, retail, fx, identities, {}, AT, resolutions=resolutions)
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail,
                     'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official, feed

    def test_distinct_proven_quotes_keep_identity_and_all_source_values_but_no_routes(self):
        data, official, feed = self.fixture(); original = copy.deepcopy((data, official))
        saved = data['hareruya_opportunity_catalog.json.gz']['items']
        self.assertTrue(all(r['matchStatus'] == 'verified' for r in saved))
        self.assertEqual({r['hareruyaBuyJpy'] for r in saved}, {8000, 9000})
        self.assertTrue(all(r['quoteConflict'] and r['opportunityExcludedReason'] == 'conflictingQuotes' for r in saved))
        self.assertTrue(all(r['currentComparison'] is False and r['reverseCurrent'] is False
                            and r['reverseEligible'] is False for r in saved))
        self.assertEqual(feed['items'], [])
        rows, quotes = self.render(data, official)
        self.assertEqual(rows, [])
        self.assertEqual(len(quotes), 2)
        self.assertTrue(all(q['verified'] for q in quotes))
        self.assertTrue(all(q['opportunityExcludedReason'] == 'conflictingQuotes' for q in quotes))
        self.assertEqual({q['originalPrice'] for q in quotes}, {8000, 9000})
        self.assertEqual({q['capturedAt'] for q in quotes}, {AT})
        self.assertEqual((data, official), original)

    def test_missing_or_zero_stock_cannot_release_either_conflicting_direction(self):
        for stock in (0, None):
            data, official, feed = self.fixture(stock=stock)
            self.assertTrue(all(r.get('quoteConflict') for r in data['hareruya_opportunity_catalog.json.gz']['items']))
            self.assertEqual(feed['items'], [])
            self.assertEqual(self.render(data, official)[0], [])

    def test_equal_prices_keep_prior_ambiguity_rule(self):
        data, official, feed = self.fixture(same_price=True)
        self.assertTrue(all(r['matchStatus'] == 'ambiguousHareruya' for r in data['hareruya_opportunity_catalog.json.gz']['items']))
        self.assertEqual(feed['items'], [])
        rows, quotes = self.render(data, official)
        self.assertEqual(rows, []); self.assertFalse(any(q['verified'] for q in quotes))

    def test_bad_directory_evidence_cannot_borrow_valid_group_members_identity(self):
        data, official, _ = self.fixture(invalid_source=True)
        saved = {r['productId']: r for r in data['hareruya_opportunity_catalog.json.gz']['items']}
        self.assertNotEqual(saved['23779']['matchStatus'], 'verified')
        self.assertEqual(saved['99923779']['matchStatus'], 'verified')
        self.assertFalse(any(r.get('quoteConflict') for r in saved.values()))
        data, official, _ = self.fixture()
        bound = next(r for r in data['hareruya_opportunity_catalog.json.gz']['items'] if r['productId'] == '23779')
        bound['catalogCategoryEvidence']['directoryProof']['page']['bodySha256'] = '0' * 64
        _, quotes = self.render(data, official)
        self.assertFalse(next(q for q in quotes if q['sourceProductId'] == '23779')['verified'])


if __name__ == '__main__': unittest.main()

"""Full source/catalog/cloud joins for the recovered physical print groups."""
import copy
import unittest

import test_hareruya_promo_identity as promo_fixture
import test_market_promo_identity as market_fixture
from hareruya_promo_identity import (promo_pair_evidence, revalidate_promo_evidence,
    official_promo_type, promo_resolution_key, resolve_hareruya_promo)
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog, hareruya_identity
from print_treatments import ck_treatment, official_treatment_supported

AT = promo_fixture.AT


class ExpandedPromoTests(promo_fixture.PromoIdentityTests):
    def make_pre(self, numberless=False):
        self.row['set'] = 'DSK-PRE'
        self.row['variation'] = self.row['variation'].replace('[DSK]', '[DSK-PRE]')
        self.exact['promo_types'].append('setpromo')
        if numberless:
            self.row['collectorNumber'] = ''
            self.row['variation'] = self.row['variation'].replace('(042)', '')

    def test_numbered_pre_alias_and_setpromo_reach_catalog_without_rewriting_source(self):
        self.make_pre()
        catalog, feed, _ = self.pipeline()
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(feed['items'][0]['promoEvidence']['hareruya']['set'], 'DSK-PRE')
        self.assertIsNone(official_promo_type({**self.exact, 'promo_types': ['prerelease', 'setpromo']}, 'foil'))

    def test_numberless_pre_requires_independent_complete_unique_group(self):
        self.make_pre(numberless=True)
        self.assertIsNone(promo_pair_evidence(self.row, self.ck, self.exact))
        catalog, _, identities = self.pipeline()
        evidence = catalog['items'][0]['promoEvidence']
        self.assertFalse(revalidate_promo_evidence(evidence, evidence['official']))
        self.assertTrue(revalidate_promo_evidence(evidence, self.exact, [self.exact]))
        rival = {**self.exact, 'id': 'other-prerelease', 'collector_number': '420s'}
        self.assertFalse(revalidate_promo_evidence(evidence, self.exact, [self.exact, rival]))
        self.assertEqual(resolve_hareruya_promo(self.row, self.resolution([self.exact, rival]), AT)[1], 'ambiguousPrint')
        self.assertEqual(catalog['items'][0]['promoEvidence']['hareruya']['collectorNumber'], '')

    def test_explicit_p_suffix_is_used_once_for_each_actual_finish(self):
        self.row.update(set='NCC', collectorNumber='42p',
            variation=self.row['variation'].replace('[DSK]', '[NCC]').replace('(042)', '(042p)').replace('■プレリリース■', '■プロモスタンプ付■'))
        self.exact.update(set='pncc', collector_number='42p', finishes=['foil', 'nonfoil'], promo_types=['promopack', 'stamped'])
        self.ck.update(scryfallSet='pncc', collectorNumber='42p', variation='Promo Pack')
        catalog, _, _ = self.pipeline()
        self.assertEqual(catalog['items'][0]['collectorNumber'], '42p')
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')


class ExpandedPromoCloudTests(market_fixture.PromoMarketTests):
    def test_numberless_pre_cloud_rechecks_current_group_and_both_shop_sources(self):
        data, official = self.fixture()
        raw = data['hareruya_prices_light.json.gz']['items'][0]
        raw.update(set='DSK-PRE', collectorNumber='',
                   variation=raw['variation'].replace('[DSK]', '[DSK-PRE]').replace('(042)', ''))
        official[0]['promo_types'].append('setpromo')
        evidence = promo_pair_evidence(raw, data['data.json.gz']['cards'][0], official[0], official)
        data['hareruya_opportunity_catalog.json.gz']['items'][0]['promoEvidence'] = evidence
        rows = self.routes(data, official)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['sale']['quantity'], 3)
        self.assertEqual(rows[0]['buy']['capturedAt'], '2026-12-04T00:00:00Z')
        self.assertEqual(self.routes(data, official + [{**official[0], 'id': 'rival', 'collector_number': '420s'}]), [])
        raw['variation'] += ' Signed'
        self.assertEqual(self.routes(data, official), [])


class NamedFinishCloudTests(market_fixture.PromoMarketTests):
    def named_fixture(self, treatment):
        data, official = self.fixture()
        row = data['hareruya_prices_light.json.gz']['items'][0]
        ck = data['data.json.gz']['cards'][0]
        exact = official[0]
        if treatment == 'silverfoil':
            raw_set, code, cn, tag, variation, edition, types = 'DBL-MID', 'dbl', '42', '銀幕・Foil', '', 'Innistrad: Double Feature', []
        else:
            raw_set, code, cn, tag, variation, edition, types = 'M3C', 'm3c', '42', 'リップル・Foil', 'Ripple Foil', 'Modern Horizons 3 Commander', ['ripplefoil']
        row.update(set=raw_set, collectorNumber=cn,
                   variation=f'【EN】【{tag}】({cn})《眼魔/Abhorrent Oculus》[{raw_set}] 青R')
        exact.update(set=code, collector_number=cn, finishes=['nonfoil', 'foil'], promo_types=types)
        ck.update(scryfallSet=code, collectorNumber=cn, variation=variation, edition=edition)
        data['hareruya_ck_retail.json.gz']['cards'][0].update({k: ck[k] for k in
            ('scryfallSet', 'collectorNumber', 'variation', 'edition')})
        hr = {'items': [row]}
        resolutions, identities = build_proofs(official, hr, AT, 'test-complete', AT)
        catalog = build_catalog(hr, {'meta': {'capturedAt': AT}, 'cards': [ck]},
                                {'rates': {'JPY': 160}, 'sourceAt': AT}, identities, {}, AT, resolutions)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(catalog['items'][0]['finish'], treatment)
        data['hareruya_opportunity_catalog.json.gz'] = catalog
        return data, official

    def test_named_finishes_survive_catalog_and_cloud_without_price_or_date_changes(self):
        for finish in ('ripplefoil', 'silverfoil'):
            data, official = self.named_fixture(finish)
            rows = self.routes(data, official)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['finish'], finish)
            self.assertEqual((rows[0]['sale']['originalPrice'], rows[0]['sale']['quantity']), (22, 3))
            self.assertEqual(rows[0]['buy']['capturedAt'], '2026-12-04T00:00:00Z')
            self.assertEqual(rows[0]['sale']['capturedAt'], '2026-12-04T01:00:00Z')

    def test_dbl_product_rule_does_not_classify_another_set_or_variant(self):
        data, official = self.named_fixture('silverfoil')
        ck = data['data.json.gz']['cards'][0]
        self.assertEqual(ck_treatment(ck, official[0]), 'silverfoil')
        self.assertFalse(official_treatment_supported(official[0], 'foil'))
        for change in ({'set': 'mid'}, {'collector_number': '535'}, {'promo_types': ['prerelease']}, {'oversized': True}):
            self.assertFalse(official_treatment_supported({**official[0], **change}, 'silverfoil'))
        for mode in ('wrong_edition', 'ordinary_ck', 'wrong_title', 'missing_proof', 'wrong_number'):
            current, cards = self.named_fixture('silverfoil')
            raw = current['hareruya_prices_light.json.gz']['items'][0]
            if mode == 'wrong_edition': current['data.json.gz']['cards'][0]['edition'] = 'Innistrad: Midnight Hunt'
            elif mode == 'ordinary_ck': current['data.json.gz']['cards'][0]['foil'] = False
            elif mode == 'wrong_title': raw['variation'] = raw['variation'].replace('銀幕・Foil', 'Foil')
            elif mode == 'missing_proof': current['hareruya_opportunity_catalog.json.gz']['items'][0].pop('treatmentEvidence')
            elif mode == 'wrong_number': raw['collectorNumber'] = '43'
            self.assertEqual(self.routes(current, cards), [])

    def test_ripple_requires_named_ck_label_and_official_treatment(self):
        for mode in ('ordinary_ck', 'no_official_treatment', 'source_mixed'):
            data, official = self.named_fixture('ripplefoil')
            if mode == 'ordinary_ck': data['data.json.gz']['cards'][0]['variation'] = 'Foil'
            elif mode == 'no_official_treatment': official[0]['promo_types'] = []
            else: data['hareruya_prices_light.json.gz']['items'][0]['variation'] += ' Serialized 1/100'
            self.assertEqual(self.routes(data, official), [])

    def test_current_named_finish_ck_names_cannot_inherit_saved_source_proof(self):
        for finish in ('silverfoil', 'ripplefoil'):
            for field in ('name', 'ckName'):
                data, official = self.named_fixture(finish)
                data['data.json.gz']['cards'][0][field] = 'Different Card'
                self.assertEqual(self.routes(data, official), [])

    def test_full_current_catalog_competitor_blocks_named_finish_even_with_different_name(self):
        for finish in ('silverfoil', 'ripplefoil'):
            data, official = self.named_fixture(finish)
            rival = {**official[0], 'id': 'another-same-number-print', 'name': 'Different Card'}
            self.assertEqual(self.routes(data, official + [rival]), [])
            raw = data['hareruya_prices_light.json.gz']
            resolutions, identities = build_proofs(official + [rival], raw, AT, 'complete-with-rival', AT)
            catalog = build_catalog(raw, {'meta': {'capturedAt': AT}, 'cards': data['data.json.gz']['cards']},
                                    {'rates': {'JPY': 160}, 'sourceAt': AT}, identities, {}, AT, resolutions)
            self.assertEqual(catalog['items'][0]['matchStatus'], 'identityMismatch')

    def test_conflicting_recent_names_do_not_refresh_price_stock_or_buy_price(self):
        for finish in ('silverfoil', 'ripplefoil'):
            for field in ('name', 'ckName'):
                data, official = self.named_fixture(finish)
                raw = data['hareruya_prices_light.json.gz']['items'][0]
                raw.update(sale={'EN': {'NM': 1}}, saleStock={'EN': {'NM': 2}}, retailVerified=True,
                           saleCapturedAt='2026-12-04T00:00:00Z', saleUrl='https://www.hareruyamtg.com/ja/products/detail/167243')
                data['data.json.gz']['cards'][0].update(cashUsd=10, qtyBuying=2)
                recent = data['hareruya_ck_retail.json.gz']['cards'][0]
                recent.update(cashUsd=100, qtyBuying=9)
                recent[field] = 'Different Card'
                rows = self.render(data, official)
                forward = next(r for r in rows if r['sale']['store']=='ck' and r['buy']['store']=='hareruya')
                reverse = next(r for r in rows if r['sale']['store']=='hareruya' and r['buy']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20,1))
                self.assertEqual((reverse['buy']['originalPrice'], reverse['buy']['quantity']), (10,2))
                self.assertEqual(forward['sale']['capturedAt'], data['data.json.gz']['meta']['generatedAt'])
                self.assertEqual(reverse['buy']['capturedAt'], data['data.json.gz']['meta']['generatedAt'])


if __name__ == '__main__':
    unittest.main()

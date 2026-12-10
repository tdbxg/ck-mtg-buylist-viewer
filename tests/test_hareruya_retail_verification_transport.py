"""An old observed sale must retain its independently verified retail identity."""
import unittest
import test_hareruya_opportunities as fixtures
AT = fixtures.AT
from build_hareruya_opportunities import build_catalog


class RetailVerificationTransportTests(unittest.TestCase):
    def fixture(self):
        example = fixtures.OpportunityTests()
        example.setUp()
        example.h['items'][0].update(
            sale={'EN': {'NM': 100}}, saleStock={'EN': {'NM': 3}},
            saleCapturedAt='2026-10-01T00:00:00+00:00',
            retailVerified=True, saleCaptureError='latest refresh failed')
        example.ck['cards'][0]['qtyBuying'] = 2
        return example

    def test_old_verified_sale_survives_without_claiming_recent_comparison(self):
        f = self.fixture()
        row = build_catalog(f.h, f.ck, f.fx, f.ids, {}, AT)['items'][0]
        self.assertTrue(row['retailVerified'])
        self.assertFalse(row['reverseCurrent'])
        self.assertTrue(row['saleCaptureError'])
        self.assertEqual(row['saleCapturedAt'], '2026-10-01T00:00:00+00:00')
        self.assertEqual((row['hareruyaSaleJpy'], row['hareruyaNmQty']), (100, 3))

    def test_positive_sale_and_stock_cannot_invent_retail_verification(self):
        for proof in (False, None, 'true', 1):
            with self.subTest(proof=proof):
                f = self.fixture()
                f.h['items'][0]['retailVerified'] = proof
                row = build_catalog(f.h, f.ck, f.fx, f.ids, {}, AT)['items'][0]
                self.assertFalse(row['retailVerified'])


if __name__ == '__main__':
    unittest.main()

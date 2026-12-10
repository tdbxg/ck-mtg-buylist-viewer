"""Near-cost comparisons remain separate from strictly positive opportunities."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import build_japan_market as market
from ck_opportunity_reprice import reprice
import test_ck_opportunity_reprice as fixtures

def rows(value,field):
    return Counter(__import__('json').dumps(row,sort_keys=True,ensure_ascii=False) for row in value[field])

class CkHareruyaComparisonTests(unittest.TestCase):
    def fixture(self,root):
        runner=fixtures.CkRepriceTests()
        value=runner.fixture(root)
        value['hareruya_prices_light.json.gz']['items'][1]['buy']['EN']=1425
        value['hareruya_ck_fx.json'].update(sourceAt=fixtures.AT)
        for name,item in value.items():market.write(name,item,root)
        return runner,value

    def test_fast_and_full_keep_profit_even_and_five_percent_loss_but_exclude_lower(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);runner,source=self.fixture(root);cache=root/'cache.sqlite3'
            runner.build(root,root/'initial',cache)
            for cost,stock,expected,gross in [(10,0,1,-75),(9.5,3,1,0),(9,2,1,75),
                                               (10.00001,None,0,None),(0,2,0,None)]:
                with self.subTest(cost=cost,stock=stock):
                    source['data.json.gz']['cards'][0]['conditions']={'nm_price':cost,'nm_qty':stock}
                    market.write('data.json.gz',source['data.json.gz'],root)
                    reprice(cache,root,root/'fast.json.gz',at=fixtures.AT)
                    runner.build(root,root/'full')
                    fast=fixtures.load(root/'fast.json.gz');full=fixtures.load(root/'full/japan-opportunities.json.gz')
                    self.assertEqual(rows(fast,'items'),rows(full,'items'))
                    self.assertEqual(rows(fast,'ckHareruyaComparisons'),rows(full,'ckHareruyaComparisons'))
                    comparisons=fast['ckHareruyaComparisons'];self.assertEqual(len(comparisons),expected)
                    self.assertEqual(fast['meta']['ckHareruyaComparisonMinRatio'],0.95)
                    self.assertEqual(fast['meta']['ckHareruyaComparisonRows'],expected)
                    self.assertTrue(all(row['grossJpy']>0 for row in fast['items']))
                    if comparisons:
                        row=comparisons[0];self.assertEqual(row['grossJpy'],gross)
                        self.assertEqual(row['sale']['quantity'],stock)
                        self.assertEqual((row['sale']['store'],row['buy']['store']),('ck','hareruya'))

    def test_old_recent_quote_does_not_replace_new_full_price_stock_or_time(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);runner,source=self.fixture(root);cache=root/'cache.sqlite3'
            full=source['data.json.gz'];full['meta']['generatedAt']='2026-12-10T18:49:14+00:00'
            full['cards'][0]['conditions']={'nm_price':10,'nm_qty':3}
            recent={'meta':{'capturedAt':'2026-12-10T15:10:18+00:00','sourceCreatedAtRaw':'old-clock'},
                    'cards':[deepcopy(full['cards'][0])]}
            recent['cards'][0]['conditions']={'nm_price':0.01,'nm_qty':999}
            market.write('data.json.gz',full,root);market.write('hareruya_ck_retail.json.gz',recent,root)
            runner.build(root,root/'full',cache);reprice(cache,root,root/'fast.json.gz',at=fixtures.AT)
            for path in [root/'full/japan-opportunities.json.gz',root/'fast.json.gz']:
                quote=fixtures.load(path)['ckHareruyaComparisons'][0]['sale']
                self.assertEqual(quote['originalPrice'],10)
                self.assertEqual(quote['quantity'],3)
                self.assertEqual(quote['capturedAt'],full['meta']['generatedAt'])
                self.assertEqual(quote['sourceTimeRaw'],'source-clock')

    def test_ratio_boundary_uses_decimal_prices_and_keeps_original_identity_checks(self):
        self.assertTrue(market.ck_hareruya_price_eligible(100.1,95.095))
        self.assertFalse(market.ck_hareruya_price_eligible(100.1,95.0949))
        self.assertFalse(market.ck_hareruya_price_eligible(0,1))
        self.assertFalse(market.ck_hareruya_price_eligible(1,float('nan')))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);runner,source=self.fixture(root)
            source['data.json.gz']['cards'][0]['conditions']={'nm_price':10,'nm_qty':1}
            market.write('data.json.gz',source['data.json.gz'],root);runner.build(root,root/'full')
            row=fixtures.load(root/'full/japan-opportunities.json.gz')['ckHareruyaComparisons'][0]
            card={**row,'key':'exact|0|EN'}
            for side,field,value in [('sale','language','JP'),('sale','condition','PLD'),
                                     ('sale','store','cardrush'),('buy','store','bigweb_online'),
                                     ('buy','finish','foil'),('buy','scryfallId','other'),
                                     ('buy','verified',False),('buy','quoteConflict',True)]:
                altered=deepcopy(row);altered[side][field]=value
                self.assertIsNone(market.ck_hareruya_comparison(card,altered['sale'],altered['buy'],fixtures.AT,True))

if __name__=='__main__':unittest.main()

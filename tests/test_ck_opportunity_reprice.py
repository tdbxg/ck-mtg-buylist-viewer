import contextlib
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import build_japan_market as market
from ck_opportunity_reprice import IdentityChanged, reprice
import test_japan_market_builder as fixtures

AT='2026-12-11T00:00:00+00:00'
class Clock(datetime):
    @classmethod
    def now(cls,tz=None): return cls.fromisoformat(AT)

def load(path):
    with gzip.open(path,'rt') as stream: return json.load(stream)
def routes(data):
    return Counter(json.dumps(row,sort_keys=True,ensure_ascii=False) for row in data['items'])

class CkRepriceTests(unittest.TestCase):
    def fixture(self,root):
        fixture=fixtures.LosslessBuilderTests().fixture()
        fixture['data.json.gz']={'meta':{'generatedAt':AT,'cardKingdomCreatedAt':'source-clock'},'cards':[
            {'sku':'ABC-2','scryfallId':'exact','name':'Known','foil':False,
             'conditions':{'nm_price':0,'nm_qty':0},'cashUsd':0,'qtyBuying':0,
             'ckUrl':'https://example.test/known'}]}
        fixture['hareruya_prices_light.json.gz']['items'][1].update(sale={'EN':{'NM':100}},saleCapturedAt=AT,
            saleStock={'EN':{'NM':2}},saleUrl='https://example.test/shop')
        for name,value in fixture.items(): market.write(name,value,root)
        return fixture

    def build(self,root,output,cache=None):
        with patch.object(market,'datetime',Clock),contextlib.redirect_stdout(io.StringIO()):
            market.build(root,output,opportunity_cache=cache)

    def test_price_and_stock_changes_match_full_build_including_new_positive_routes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);fixture=self.fixture(root);cache=root/'private/cache.json.gz'
            self.build(root,root/'before',cache)
            self.assertFalse(any(q['sale']['store']=='ck' for q in load(root/'before/japan-opportunities.json.gz')['items']))
            for cost,stock,buy,quantity in [(1,2,3,4),(2,0,0,0),(0,None,5,1),(10,1,1,0)]:
                fixture['data.json.gz']['cards'][0].update(conditions={'nm_price':cost,'nm_qty':stock},cashUsd=buy,qtyBuying=quantity)
                market.write('data.json.gz',fixture['data.json.gz'],root)
                with patch.object(market,'identity_references',side_effect=AssertionError('Must reuse verified identity')):
                    reprice(cache,root,root/'fast.json.gz',at=AT)
                self.build(root,root/'full')
                self.assertEqual(routes(load(root/'fast.json.gz')),routes(load(root/'full/japan-opportunities.json.gz')))

    def test_changed_identity_or_duplicate_claim_requires_full_rebuild(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);fixture=self.fixture(root);cache=root/'private/cache.json.gz'
            self.build(root,root/'before',cache)
            original=deepcopy(fixture['data.json.gz'])
            for field,value in [('foil',True),('scryfallId','different'),('name','Other'),('edition','Japanese')]:
                changed=deepcopy(original);changed['cards'][0][field]=value;market.write('data.json.gz',changed,root)
                with self.assertRaises(IdentityChanged): reprice(cache,root,root/'fast.json.gz',at=AT)
            changed=deepcopy(original);changed['cards'].append(deepcopy(changed['cards'][0]));market.write('data.json.gz',changed,root)
            with self.assertRaises(IdentityChanged): reprice(cache,root,root/'fast.json.gz',at=AT)

    def test_recent_quote_prices_and_later_full_batch_keep_the_same_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);fixture=self.fixture(root);cache=root/'private/cache.sqlite3'
            recent={'meta':{'capturedAt':'2026-12-11T01:00:00+00:00','sourceCreatedAtRaw':'recent-clock'},
                    'cards':[deepcopy(fixture['data.json.gz']['cards'][0])]}
            recent['cards'][0]['conditions']={'nm_price':4,'nm_qty':1}
            market.write('hareruya_ck_retail.json.gz',recent,root);self.build(root,root/'before',cache)
            for full_at,cost in [(AT,0.5),('2026-12-11T02:00:00+00:00',0.25)]:
                recent['cards'][0]['conditions']={'nm_price':cost,'nm_qty':0}
                fixture['data.json.gz']['meta']['generatedAt']=full_at
                fixture['data.json.gz']['cards'][0]['conditions']={'nm_price':1,'nm_qty':3}
                market.write('data.json.gz',fixture['data.json.gz'],root);market.write('hareruya_ck_retail.json.gz',recent,root)
                reprice(cache,root,root/'fast.json.gz',at=AT);self.build(root,root/'full')
                self.assertEqual(routes(load(root/'fast.json.gz')),routes(load(root/'full/japan-opportunities.json.gz')))

    def test_recent_conflicting_name_is_never_used_just_because_the_price_changed(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);fixture=self.fixture(root);cache=root/'private/cache.sqlite3'
            recent={'meta':{'capturedAt':'2026-12-11T01:00:00+00:00'},'cards':[deepcopy(fixture['data.json.gz']['cards'][0])]}
            recent['cards'][0].update(name='Different',conditions={'nm_price':4,'nm_qty':1})
            market.write('hareruya_ck_retail.json.gz',recent,root);self.build(root,root/'before',cache)
            recent['cards'][0]['conditions']={'nm_price':0.01,'nm_qty':10}
            market.write('hareruya_ck_retail.json.gz',recent,root)
            reprice(cache,root,root/'fast.json.gz',at=AT);self.build(root,root/'full')
            self.assertEqual(routes(load(root/'fast.json.gz')),routes(load(root/'full/japan-opportunities.json.gz')))


if __name__=='__main__': unittest.main()

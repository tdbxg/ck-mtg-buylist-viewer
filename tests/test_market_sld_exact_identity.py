import copy, json, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
import test_japan_market_builder as market_fixture
import test_market_foil_split as render_fixture
FIXTURE=json.loads((ROOT/'tests/fixtures/hareruya_sld_exact_real.json').read_text())
AT='2026-12-10T11:55:06+00:00'

class Integration(unittest.TestCase):
    render=render_fixture.FoilSplitMarketTests.render
    def fixture(self,record):
        row,ck,official=copy.deepcopy((record['source'],record['ck'],record['officialGroup']))
        row.update(buy={'EN':8000},buyCapturedAt=AT,buyStatus='available',
                   sale={'EN':{'NM':10}},saleStock={'EN':{'NM':2}},retailVerified=True,
                   saleCapturedAt=AT)
        ck.update(conditions={'nm_price':'20.00','nm_qty':3},cashUsd=100,qtyBuying=4)
        hr={'meta':{'jpyCny':0.05},'items':[row]};retail={'meta':{'capturedAt':AT},'cards':[ck]}
        resolution,identities=build_proofs(iter(official),hr,AT,'official-complete',AT)
        fx={'base_code':'USD','rates':{'JPY':160},'sourceAt':AT}
        catalog=build_catalog(hr,retail,fx,identities,{},AT,resolution)
        self.assertEqual(catalog['items'][0]['matchStatus'],'verified',record['productId'])
        self.assertTrue(catalog['items'][0].get('sldExactEvidence'),record['productId'])
        data=market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz':hr,'hareruya_opportunity_catalog.json.gz':catalog,
                     'hareruya_ck_retail.json.gz':retail,'data.json.gz':{'meta':{'generatedAt':AT},'cards':[copy.deepcopy(ck)]},'hareruya_ck_fx.json':fx})
        return data,official
    def routes(self,data,official):
        return [r for r in self.render(data,official) if {r['sale']['store'],r['buy']['store']}=={'ck','hareruya'}]
    def test_real_all_23_both_directions(self):
        for record in FIXTURE['records']:
            with self.subTest(pid=record['productId']):
                data,official=self.fixture(record);before=copy.deepcopy(data)
                routes=self.routes(data,official)
                self.assertEqual(len(routes),2)
                for r in routes:
                    self.assertEqual(r['sale']['capturedAt'],AT);self.assertEqual(r['buy']['capturedAt'],AT)
                    self.assertTrue(r['sale'].get('sldExactEvidence'));self.assertTrue(r['buy'].get('sldExactEvidence'))
                self.assertEqual(data,before)
    def test_actual_current_proof_gates(self):
        for record in FIXTURE['records']:
            for mode in ('missingproof','rawnumber','rawname','rawfinish','ckname','ckfinish','ckrival','recentrival','ckwrongset','rawcanonicalwithoutproof','officialrival','noofficial'):
                with self.subTest(pid=record['productId'],mode=mode):
                    data,official=self.fixture(record)
                    if mode=='missingproof':data['hareruya_opportunity_catalog.json.gz']['items'][0].pop('sldExactEvidence')
                    if mode=='rawnumber':data['hareruya_prices_light.json.gz']['items'][0]['collectorNumber']='9999'
                    if mode=='rawname':data['hareruya_prices_light.json.gz']['items'][0]['name']='Another Card'
                    if mode=='rawfinish':data['hareruya_prices_light.json.gz']['items'][0]['variation']+=' Cosmic'
                    if mode in ('ckname','ckfinish'):
                        for key in ('data.json.gz','hareruya_ck_retail.json.gz'):
                            data[key]['cards'][0]['ckName' if mode=='ckname' else 'variation']='Unknown'
                    if mode=='ckrival':data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0],'sku':'unknown-rival','scryfallId':'some-known-other-id'})
                    if mode=='recentrival':data['hareruya_ck_retail.json.gz']['cards'].append({**data['hareruya_ck_retail.json.gz']['cards'][0],'sku':'unknown-recent-rival','scryfallId':'some-known-other-id'})
                    if mode=='ckwrongset':data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0],'sku':'unknown-wrong-set','scryfallSet':'other'})
                    if mode=='rawcanonicalwithoutproof':
                        cat=data['hareruya_opportunity_catalog.json.gz']['items'][0];cat.pop('sldExactEvidence');data['hareruya_prices_light.json.gz']['items'][0]['collectorNumber']=cat['collectorNumber']
                    if mode=='officialrival':official.append({**official[-1],'id':'other-official-id','illustration_id':'different-art'})
                    if mode=='noofficial':official=[]
                    self.assertEqual(self.routes(data,official),[])

if __name__=='__main__':unittest.main()

"""Real fixed category records, complete official groups, and strict negative cases."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import hareruya_named_product_identity as identity
from build_hareruya_opportunities import card_name_keys,name_key
FIXTURE=json.loads((Path(__file__).parent/'fixtures/hareruya_duel_ampersand_real.json').read_text())

def candidates(ex):
    return [c for c in FIXTURE['official'] if c['set']==ex['official']['set'] and name_key(ex['source']['name']) in card_name_keys(c)]

class DuelAmpersandIdentity(unittest.TestCase):
    def test_all_real_candidates_require_complete_current_source_official_and_ck(self):
        for ex in FIXTURE['positive']:
            row,ck,exact=ex['source'],ex['ck'],ex['official'];group=candidates(ex)
            with self.subTest(product=row['productId']):
                proof=identity.named_pair_evidence(row,ck,exact,group)
                self.assertIsNotNone(proof)
                self.assertTrue(identity.revalidate_named_evidence(proof,exact,group,row=row,card=ck))
                self.assertIsNone(identity.named_pair_evidence(row,ck,exact))
    def test_unknown_physical_rivals_cannot_be_filtered_to_false_uniqueness(self):
        for ex in FIXTURE['positive']:
            row,ck,exact=ex['source'],ex['ck'],ex['official'];group=candidates(ex)
            for change in ({'id':'other'}, {'id':'other','digital':None,'illustration_id':'other'}):
                self.assertIsNone(identity.named_pair_evidence(row,ck,exact,group+[{**exact,**change}]))
            if exact['set']=='pafr':
                for change in ({'id':'other','collector_number':exact['collector_number'][:-1]+'†'}, {'id':'other','promo_types':['instore']}, {'id':'other','promo_types':None}):
                    self.assertIsNone(identity.named_pair_evidence(row,ck,exact,group+[{**exact,**change}]))
    def test_current_source_and_full_ck_fields_are_bound(self):
        for ex in FIXTURE['positive']:
            row,ck,exact=ex['source'],ex['ck'],ex['official'];group=candidates(ex)
            for field,value in [('name','Other'),('variation',row['variation']+' Unknown'),('language','JP'),('set',exact['set']),('foil',not row['foil'])]:
                self.assertIsNone(identity.named_pair_evidence({**row,field:value},ck,exact,group),(row['productId'],field))
            for field,value in [('name','Other'),('ckName',''),('variation',str(ck.get('variation') or '')+' Unknown'),('edition','Duel Decks: Anthology'),('collectorNumber','99999'),('scryfallId','other'),('foil',not ck['foil'])]:
                self.assertIsNone(identity.named_pair_evidence(row,{**ck,field:value},exact,group),(row['productId'],field))
            for field,value in [('listingUrl',row['identityEvidence']['listingUrl']+'&language%5B%5D=1'),('kind','officialDetail'),('title','Other')]:
                bad=copy.deepcopy(row);bad['identityEvidence'][field]=value
                self.assertIsNone(identity.named_pair_evidence(bad,ck,exact,group))
    def test_ampersand_explicit_event_and_numeric_source_not_an_ordinary_promo(self):
        for ex in (x for x in FIXTURE['positive'] if x['official']['set']=='pafr'):
            row,ck,exact=ex['source'],ex['ck'],ex['official'];group=candidates(ex)
            for change in ({'promo_types':['prerelease','datestamped']}, {'promo_types':['embossed','instore','serialized']}, {'finishes':['foil','nonfoil']}, {'collector_number':exact['collector_number'][:-1]+'p'}, {'frame_effects':['showcase']}, {'layout':'token'}, {'digital':None}, {'oversized':None}):
                other={**exact,**change};changed=[other if c['id']==exact['id'] else c for c in group]
                self.assertIsNone(identity.named_pair_evidence(row,ck,other,changed))
            for title in (row['variation'].replace('■アンパサンド■',''),row['variation'].replace('【Foil】',''),row['variation'].replace('■アンパサンド■','■アンパサンド■■アンパサンド■')):
                other=copy.deepcopy(row);other['variation']=other['identityEvidence']['title']=title
                self.assertIsNone(identity.named_pair_evidence(other,ck,exact,group))
    def test_existing_pafr_prerelease_and_pack_promos_are_not_new_named_targets(self):
        for c in FIXTURE['official']:
            if c['set']=='pafr' and set(c.get('promo_types') or []) & {'prerelease','promopack'}:
                self.assertFalse(identity.named_official_required(c))
        self.assertTrue(all(identity.named_official_required(ex['official']) for ex in FIXTURE['positive']))

if __name__=='__main__':unittest.main()

import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
AT='2026-12-10T09:37:03+00:00'

class DuelAmpersandPipeline(unittest.TestCase):
    render=pipeline_fixture.SLDStarPipelineTests.render
    def fixture(self,index=0):
        e=copy.deepcopy(FIXTURE['positive'][index]);r,c=e['source'],e['ck']
        official=copy.deepcopy(FIXTURE['official'])
        r.update(buy={'EN':8000},buyCapturedAt=AT,buyStatus='available',sale={'EN':{'NM':10}},saleStock={'EN':{'NM':2}},retailVerified=True,saleCapturedAt=AT)
        c.update(conditions={'nm_price':'20.00','nm_qty':3},cashUsd=100,qtyBuying=4)
        hr={'meta':{'items':1,'generatedAt':AT,'jpyCny':0.05},'items':[r]};ck={'meta':{'capturedAt':AT},'cards':[c]}
        fx={'base_code':'USD','rates':{'JPY':160},'sourceAt':AT}
        data=market_fixture.LosslessBuilderTests().fixture();data.update({'hareruya_prices_light.json.gz':hr,'hareruya_ck_retail.json.gz':ck,'data.json.gz':{'meta':{'generatedAt':AT},'cards':[copy.deepcopy(c)]},'hareruya_ck_fx.json':fx})
        self.rebuild(data,official)
        return data,official
    def rebuild(self,data,official):
        hr=data['hareruya_prices_light.json.gz'];ck=data['hareruya_ck_retail.json.gz']
        res,ids=build_proofs(iter(official),hr,AT,'complete-real-fixture',AT)
        data['hareruya_opportunity_catalog.json.gz']=build_catalog(hr,ck,data['hareruya_ck_fx.json'],ids,{},AT,res)
    def selected(self):
        by={}
        for i,e in enumerate(FIXTURE['positive']):
            by.setdefault((e['official']['set'],e['source']['foil'],e['official']['layout']),i)
        return list(by.values())
    def test_real_all_candidates_source_and_market_both_directions(self):
        for i,ex in enumerate(FIXTURE['positive']):
            with self.subTest(pid=ex['source']['productId']):
                data,official=self.fixture(i);cat=data['hareruya_opportunity_catalog.json.gz']['items'][0]
                self.assertEqual(cat['matchStatus'],'verified',cat)
                routes,quotes=self.render(data,official);self.assertEqual(len(routes),2)
                self.assertTrue(all(q['verified'] for q in quotes))
                self.assertTrue(all(r[s].get('namedProductEvidence') for r in routes for s in ('sale','buy')))
                forward=next(r for r in routes if r['sale']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity'],forward['sale']['capturedAt']),(20,3,AT))
                self.assertEqual((forward['buy']['originalPrice'],forward['buy']['capturedAt']),(8000,AT))
    def test_missing_or_changed_current_proof_cannot_fallback_to_generic(self):
        for i in self.selected():
            for mode in ('missing','canonical','canonical_title','wrong_source','wrong_ck','no_official','wrong_saved'):
                with self.subTest(i=i,mode=mode):
                    data,official=self.fixture(i);cat=data['hareruya_opportunity_catalog.json.gz']['items'][0];src=data['hareruya_prices_light.json.gz']['items'][0]
                    if mode in ('missing','canonical','canonical_title'):
                        cat.pop('namedProductEvidence')
                        if mode!='missing':src.update(set=cat['set'],collectorNumber=cat['collectorNumber'])
                        if mode=='canonical_title':
                            src['variation']=src['variation'].replace('['+FIXTURE['positive'][i]['source']['set']+']','['+cat['set']+']').replace('■アンパサンド■','')
                        with self.assertRaisesRegex(ValueError,'Named-product source/runtime mismatch'):self.render(data,official)
                        continue
                    if mode=='wrong_source':
                        src['variation']+=' Unknown'
                        with self.assertRaisesRegex(ValueError,'Named-product source/runtime mismatch'):self.render(data,official)
                        continue
                    if mode=='wrong_ck':
                        for f in ('data.json.gz','hareruya_ck_retail.json.gz'):data[f]['cards'][0]['variation']='Unknown'
                    elif mode=='no_official':official.clear()
                    else:cat['namedProductEvidence']['official']['frame']='unknown'
                    routes,quotes=self.render(data,official);self.assertEqual(routes,[])
                    if mode!='wrong_ck':self.assertFalse(any(q['verified'] for q in quotes))
    def test_full_numeric_ampersand_group_includes_differently_named_unknown_rival(self):
        i=next(i for i,e in enumerate(FIXTURE['positive']) if e['official']['set']=='pafr')
        for mutation in ({'name':'Other'}, {'name':'Other','collector_number':'1†'}, {'name':'Other','promo_types':None}):
            data,official=self.fixture(i);e=FIXTURE['positive'][i]['official']
            if 'collector_number' in mutation:mutation={**mutation,'collector_number':identity.ampersand_number_group(e['collector_number'])+'†'}
            official.append({**e,'id':'rival',**mutation})
            routes,quotes=self.render(data,official);self.assertEqual(routes,[]);self.assertFalse(any(q['verified'] for q in quotes))
            self.rebuild(data,official);self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'],'verified')
    def test_unknown_ck_competitors_and_wrong_recent_identity_do_not_replace_quotes(self):
        for i in self.selected():
            for mode in ('unknown_variation','missing_number','wrong_number','wrong_set','explicit_wrong_number'):
                data,official=self.fixture(i)
                rival=copy.deepcopy(data['data.json.gz']['cards'][0]);rival.update(sku='unknown-rival',conditions={'nm_price':0.01,'nm_qty':999},cashUsd=9999)
                if mode=='unknown_variation':rival['variation']='Unknown'
                elif mode=='missing_number':rival['collectorNumber']=''
                elif mode=='wrong_number':rival['collectorNumber']='999999'
                elif mode=='wrong_set':rival['scryfallSet']='OTHER'
                else:rival['variation']='999999 - Foil'
                for f in ('data.json.gz','hareruya_ck_retail.json.gz'):data[f]['cards'].append(copy.deepcopy(rival))
                routes,_=self.render(data,official);self.assertEqual(routes,[],(i,mode,'market'))
                self.rebuild(data,official);self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'],'verified',(i,mode,'source'))
            for field,value in [('name','Other'),('ckName','Other'),('edition','Duel Decks: Anthology'),('variation','Unknown'),('collectorNumber','999')]:
                data,official=self.fixture(i);recent=data['hareruya_ck_retail.json.gz'];recent['meta']['capturedAt']='2026-12-10T09:38:00+00:00'
                recent['cards'][0].update({field:value,'conditions':{'nm_price':22,'nm_qty':9},'cashUsd':120})
                routes,_=self.render(data,official);forward=next(r for r in routes if r['sale']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity'],forward['sale']['capturedAt']),(20,3,AT))

    def test_compact_source_preserves_same_sid_competitors_with_inconsistent_metadata(self):
        from build_hareruya_opportunities import compact_retail,hareruya_identity
        for i in self.selected():
            data,official=self.fixture(i);hr=data['hareruya_prices_light.json.gz'];ck=data['data.json.gz']['cards'][0]
            res,ids=build_proofs(iter(official),hr,AT,'complete-real-fixture',AT)
            requested={hareruya_identity(hr['items'][0],res,AT)[0]}
            for mutation in ({'scryfallSet':'OTHER'},{'collectorNumber':''},{'collectorNumber':'999999'}):
                rival={**ck,**mutation,'sku':'unknown-rival'};metadata={'cards':[ck,rival]}
                rows=[]
                for c in metadata['cards']:
                    rows.append({'sku':c['sku'],'scryfall_id':c['scryfallId'],'name':c['name'],'is_foil':c['foil'],'condition_values':c['conditions'],'price_buy':'100','qty_buying':4,'variation':c['variation'],'edition':c['edition'],'url':c['ckUrl']})
                raw={'meta':{'base_url':'https://www.cardkingdom.com/'},'data':rows}
                compact=compact_retail(raw,metadata,requested,AT,identities=ids)
                self.assertEqual({c['sku'] for c in compact['cards']},{ck['sku'],'unknown-rival'},(i,mutation))

    def test_known_other_official_sid_cannot_hide_raw_print_competition(self):
        for code in ('pafr','ddg'):
            i=next(i for i,e in enumerate(FIXTURE['positive']) if e['official']['set']==code)
            data,official=self.fixture(i);e=FIXTURE['positive'][i]
            other=next(c for c in official if c['set']==code and c['id']!=e['official']['id'] and c['name']!=e['official']['name'] and (code!='pafr' or c['collector_number'].endswith('a')))
            for sid in (other['id'],'not-in-official'):
                data,official=self.fixture(i);rival=copy.deepcopy(data['data.json.gz']['cards'][0]);rival.update(sku='known-other-print-rival',scryfallId=sid)
                for file in ('data.json.gz','hareruya_ck_retail.json.gz'):data[file]['cards'].append(copy.deepcopy(rival))
                routes,_=self.render(data,official);self.assertEqual(routes,[],(code,sid))
                self.rebuild(data,official);self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'],'verified')

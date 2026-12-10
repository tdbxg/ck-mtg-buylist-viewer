import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from hareruya_named_product_identity import (named_descriptor,named_pair_evidence,
    revalidate_named_evidence,unique_named_print,ck_named_matches)
FIXTURE=json.loads((Path(__file__).parent/'fixtures/hareruya_named_product_real.json').read_text())
class NamedProducts(unittest.TestCase):
    def test_real_named_products_require_complete_current_pair(self):
        for ex in FIXTURE['positive']:
            with self.subTest(pid=ex['source']['productId']):
                p=named_pair_evidence(ex['source'],ex['ck'],ex['official'],ex['candidates'])
                self.assertIsNotNone(p);self.assertEqual(p['finish'],ex['expectedFinish'])
                self.assertTrue(revalidate_named_evidence(p,ex['official'],ex['candidates'],row=ex['source'],card=ex['ck']))
                self.assertIsNone(named_pair_evidence(ex['source'],ex['ck'],ex['official']))
                self.assertFalse(revalidate_named_evidence(p,ex['official']))
    def test_incomplete_unknown_and_quarantined_sources_stay_pending(self):
        for source in FIXTURE['pending']:
            if source['productId'] in ('52418','52430','137742'):continue # Complete group will reject the distinct meld/token relation.
            self.assertIsNone(named_descriptor(source),source['productId'])
    def test_current_source_and_ck_identity_changes_are_rejected(self):
        for ex in FIXTURE['positive']:
            source=ex['source'];ck=ex['ck'];exact=ex['official'];cards=ex['candidates']
            for field,val in [('name','Other'),('variation',source['variation']+' Unknown'),('set','SLD'),('language','JP'),('foil',not source['foil'])]:
                with self.subTest(pid=source['productId'],side='source',field=field):
                    self.assertIsNone(named_pair_evidence({**source,field:val},ck,exact,cards))
            for field,val in [('name','Other'),('ckName','Other'),('variation',(ck.get('variation') or '')+' Unknown'),('edition','Other'),('scryfallSet','sld'),('collectorNumber','99999'),('scryfallId','other')]:
                with self.subTest(pid=source['productId'],side='ck',field=field):
                    self.assertIsNone(named_pair_evidence(source,{**ck,field:val},exact,cards))
    def test_full_group_rival_and_unknown_physical_metadata_compete(self):
        for ex in FIXTURE['positive']:
            rival={**ex['official'],'id':'rival','digital':None,'illustration_id':'different'}
            self.assertIsNone(unique_named_print(ex['source'],ex['candidates']+[rival]))
            bad={**ex['official'],'digital':None}
            self.assertIsNone(named_pair_evidence(ex['source'],ex['ck'],bad,[bad]))
    def test_scope_url_and_evidence_conflicts_fail_closed(self):
        for ex in FIXTURE['positive']:
            for field,val in [('title','conflict'),('language','JP'),('kind','unverified'),('url','https://example.com'),('listingUrl','https://www.hareruyamtg.com/ja/purchase/search?cardset=223&language[]=2&purchaseFlg=1')]:
                src=copy.deepcopy(ex['source']);src['identityEvidence'][field]=val
                self.assertIsNone(named_pair_evidence(src,ex['ck'],ex['official'],ex['candidates']))
            for q in ('&language[]=1','&unknown=1','&foilFlg[]=0'):
                src=copy.deepcopy(ex['source']);src['identityEvidence']['listingUrl']+=q
                self.assertIsNone(named_pair_evidence(src,ex['ck'],ex['official'],ex['candidates']))
    def test_saved_proof_cannot_replace_missing_current_evidence(self):
        for ex in FIXTURE['positive']:
            proof=named_pair_evidence(ex['source'],ex['ck'],ex['official'],ex['candidates'])
            bad={**ex['source'],'identityEvidence':{}}
            self.assertFalse(revalidate_named_evidence(proof,ex['official'],ex['candidates'],row=bad,card=ex['ck']))
if __name__=='__main__':unittest.main()

import contextlib,gzip,io,tempfile
import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
from build_japan_market import build,write,require_named_catalog_evidence
AT='2026-12-10T09:37:03+00:00'
class NamedProductPipeline(unittest.TestCase):
    render=pipeline_fixture.SLDStarPipelineTests.render
    def fixture(self,index=0,rival=False):
        e=copy.deepcopy(FIXTURE['positive'][index]);r,c=e['source'],e['ck'];official=e['candidates']
        r.update(buy={'EN':8000},buyCapturedAt=AT,buyStatus='available',sale={'EN':{'NM':10}},
                 saleStock={'EN':{'NM':2}},retailVerified=True,saleCapturedAt=AT)
        c.update(conditions={'nm_price':'20.00','nm_qty':3},cashUsd=100,qtyBuying=4)
        if rival:official.append({**e['official'],'id':'rival','digital':None})
        hr={'meta':{'items':1,'generatedAt':AT,'jpyCny':0.05},'items':[r]};ck={'meta':{'capturedAt':AT},'cards':[c]}
        resolutions,identities=build_proofs(iter(official),hr,AT,'complete-real-fixture',AT)
        fx={'base_code':'USD','rates':{'JPY':160},'sourceAt':AT};catalog=build_catalog(hr,ck,fx,identities,{},AT,resolutions)
        data=market_fixture.LosslessBuilderTests().fixture();data.update({'hareruya_prices_light.json.gz':hr,
            'hareruya_opportunity_catalog.json.gz':catalog,'hareruya_ck_retail.json.gz':ck,
            'data.json.gz':{'meta':{'generatedAt':AT},'cards':[copy.deepcopy(c)]},'hareruya_ck_fx.json':fx})
        return data,official
    def test_real_source_and_market_both_directions(self):
        for index,ex in enumerate(FIXTURE['positive']):
            with self.subTest(pid=ex['source']['productId']):
                data,official=self.fixture(index);catalog=data['hareruya_opportunity_catalog.json.gz']['items'][0]
                self.assertEqual(catalog['matchStatus'],'verified',catalog)
                self.assertEqual(catalog['namedProductEvidence']['finish'],ex['expectedFinish'])
                routes,quotes=self.render(data,official);self.assertEqual(len(routes),2)
                self.assertTrue(all(q['verified'] for q in quotes))
                forward=next(r for r in routes if r['sale']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity'],forward['sale']['capturedAt']),(20,3,AT))
                self.assertEqual((forward['buy']['originalPrice'],forward['buy']['capturedAt']),(8000,AT))
                for route in routes:
                    self.assertTrue(all(route[s].get('namedProductEvidence') for s in ('sale','buy')))
    def test_missing_or_changed_current_source_proof_cannot_fallback(self):
        for i in (0,1,3,10,len(FIXTURE['positive'])-1):
            for mode in ('missing','canonical','canonical_title','wrong_source','wrong_ck','no_official','rival','wrong_saved'):
                with self.subTest(index=i,mode=mode):
                    data,official=self.fixture(i);cat=data['hareruya_opportunity_catalog.json.gz']['items'][0];src=data['hareruya_prices_light.json.gz']['items'][0]
                    if mode in ('missing','canonical','canonical_title'):
                        cat.pop('namedProductEvidence')
                        if mode!='missing':src.update(set=cat['set'],collectorNumber=cat['collectorNumber'])
                        if mode=='canonical_title':src['variation']=src['variation'].replace('['+FIXTURE['positive'][i]['source']['set']+']','['+cat['set']+']')
                        with self.assertRaisesRegex(ValueError,'Named-product source/runtime mismatch'):self.render(data,official)
                        continue
                    if mode=='wrong_source':
                        src['variation']+=' Unknown'
                        with self.assertRaisesRegex(ValueError,'Named-product source/runtime mismatch'):self.render(data,official)
                        continue
                    if mode=='wrong_ck':
                        for file in ('data.json.gz','hareruya_ck_retail.json.gz'):data[file]['cards'][0]['variation']='Unknown'
                    elif mode=='no_official':official.clear()
                    elif mode=='rival':official.append({**FIXTURE['positive'][i]['official'],'id':'rival','digital':None})
                    else:cat['namedProductEvidence']['official']['frame']='unknown'
                    routes,quotes=self.render(data,official);self.assertEqual(routes,[])
                    if mode!='wrong_ck':self.assertFalse(any(q['verified'] for q in quotes))
    def test_bulk_rival_and_recent_wrong_ck_do_not_replace_quotes(self):
        for i in (0,1,3,len(FIXTURE['positive'])-1):
            data,_=self.fixture(i,rival=True);self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'],'verified')
            for field,value in [('name','Other'),('ckName','Other'),('variation','Unknown'),('collectorNumber','999')]:
                data,official=self.fixture(i);recent=data['hareruya_ck_retail.json.gz'];recent['meta']['capturedAt']='2026-12-10T09:38:00+00:00'
                recent['cards'][0].update({field:value,'conditions':{'nm_price':22,'nm_qty':9},'cashUsd':120})
                routes,_=self.render(data,official);forward=next(r for r in routes if r['sale']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity'],forward['sale']['capturedAt']),(20,3,AT))
    def test_old_catalog_cannot_publish_or_mutate_existing_release(self):
        i=next(i for i,e in enumerate(FIXTURE['positive']) if e['source']['productId']=='37591')
        data,official=self.fixture(i);cat=data['hareruya_opportunity_catalog.json.gz']['items'][0]
        cat.pop('namedProductEvidence');cat.update(FIXTURE['positive'][i]['correctedFrom'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'out';out.mkdir();sentinel=out/'japan-market.json.gz';sentinel.write_bytes(b'old-release')
            path=root/'official.jsonl.gz'
            with gzip.open(path,'wt') as f:
                for c in official:f.write(json.dumps(c)+'\n')
            for name,value in data.items():write(name,value,root)
            with self.assertRaisesRegex(ValueError,'Named-product source/runtime mismatch'),contextlib.redirect_stdout(io.StringIO()):build(root,out,catalog_path=path)
            self.assertEqual({p.name:p.read_bytes() for p in out.iterdir()},{'japan-market.json.gz':b'old-release'})

from hareruya_named_product_identity import proven_other_list_product
class ListProductCompetitors(unittest.TestCase):
    fixture=NamedProductPipeline.fixture
    render=NamedProductPipeline.render
    def test_explicit_other_product_exclusion_requires_independent_full_group(self):
        for ex in FIXTURE['listRivals']:
            original=ex['official'];other=ex['listOfficial'];ck=ex['listCK']
            self.assertTrue(proven_other_list_product(ck,original,[other]))
            self.assertFalse(proven_other_list_product(ck,original))
            for field,val in [('edition','Unknown'),('variation',ck['variation']+' Unknown'),('foil',True),('name','Other'),('ckName','Other'),('collectorNumber','999')]:
                self.assertFalse(proven_other_list_product({**ck,field:val},original,[other]),field)
            for field,val in [('oracle_id','other'),('illustration_id','other'),('frame','other'),('digital',None),('oversized',None),('finishes',['foil']),('promo_types',['serialized']),('name','Different // '+original['name'])]:
                self.assertFalse(proven_other_list_product(ck,original,[{**other,field:val}]),field)
            self.assertFalse(proven_other_list_product(ck,original,[other,{**other,'id':'rival'}]))
            for field in ('oracle_id','illustration_id','frame','border_color'):
                for value in ('',' ',None,False):
                    self.assertFalse(proven_other_list_product(ck,{**original,field:value},[{**other,field:value}]),(field,value))
            for field in ('full_art','textless'):
                for value in (None,'',0,1):
                    self.assertFalse(proven_other_list_product(ck,{**original,field:value},[{**other,field:value}]),(field,value))
    def test_whole_ck_index_and_market_never_use_the_other_product_price(self):
        for ex in FIXTURE['listRivals']:
            i=next(i for i,e in enumerate(FIXTURE['positive']) if e['source']['productId']==ex['source']['productId'])
            for mode in ('proven','missing_group','rival','wrong_ck'):
                data,official=self.fixture(i);other=copy.deepcopy(ex['listCK']);other.update(conditions={'nm_price':'0.01','nm_qty':999},cashUsd=9999,qtyBuying=999)
                if mode=='wrong_ck':other['edition']='Unknown'
                if mode!='missing_group':official.append(copy.deepcopy(ex['listOfficial']))
                if mode=='rival':official.append({**ex['listOfficial'],'id':'rival'})
                for name in ('data.json.gz','hareruya_ck_retail.json.gz'):data[name]['cards'].append(copy.deepcopy(other))
                hr=data['hareruya_prices_light.json.gz'];ck=data['hareruya_ck_retail.json.gz'];res,ids=build_proofs(iter(official),hr,AT,'complete-fixture',AT)
                cat=build_catalog(hr,ck,data['hareruya_ck_fx.json'],ids,{},AT,res);data['hareruya_opportunity_catalog.json.gz']=cat
                routes,_=self.render(data,official)
                if mode=='proven':
                    self.assertEqual(cat['items'][0]['matchStatus'],'verified');self.assertEqual(len(routes),2)
                    forward=next(r for r in routes if r['sale']['store']=='ck')
                    self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity']),(20,3))
                else:self.assertNotEqual(cat['items'][0]['matchStatus'],'verified');self.assertEqual(routes,[])

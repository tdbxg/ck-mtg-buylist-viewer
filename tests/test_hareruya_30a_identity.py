"""Real 30A print groups and independent source/cloud fail-closed checks."""
import copy
import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture
from hareruya_30a_identity import (thirtieth_descriptor, unique_thirtieth_print,
    thirtieth_pair_evidence, revalidate_thirtieth_evidence, ck_thirtieth_matches)
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
from build_hareruya_frontend_payload import trim_item
from build_japan_market import restore_authoritative_titles, require_thirtieth_catalog_evidence, build, write

AT='2026-12-10T09:06:12+00:00'
PRODUCTS=('124183','125273','125276','125277','124412','124260')


def example(pid='124183'):
    return copy.deepcopy(next(r for r in json.loads((Path(__file__).parent/'fixtures/hareruya_30a_real.json').read_text()) if r['productId']==pid))


class ThirtiethIdentityTests(unittest.TestCase):
    def test_real_retro_numbered_retro_and_token_groups_keep_originals(self):
        for pid in PRODUCTS:
            e=example(pid);original=copy.deepcopy(e)
            proof=thirtieth_pair_evidence(e['source'],e['ck'],e['official'],e['officialCandidates'])
            self.assertIsNotNone(proof,pid)
            self.assertTrue(revalidate_thirtieth_evidence(proof,e['official'],e['officialCandidates'],e['source'],e['ck']))
            self.assertIsNone(thirtieth_pair_evidence(e['source'],e['ck'],e['official']))
            self.assertFalse(revalidate_thirtieth_evidence(proof,e['official']))
            self.assertEqual(e,original)

    def test_source_frame_token_number_and_language_cannot_be_inferred(self):
        for pid in PRODUCTS:
            r=example(pid)['source']
            for change in ({'set':'T30A'},{'set':'30a'},{'language':'JP'},{'foil':True},{'foil':None},
                           {'name':'Different'},{'collectorNumber':'999'},
                           {'variation':r['variation']+' Unknown'},{'identityEvidence':{} }):
                self.assertIsNone(thirtieth_descriptor({**r,**change}))
        r=example()['source'];title=r['variation'].replace('■旧枠■','')
        r.update(variation=title,identityEvidence={**r['identityEvidence'],'title':title})
        self.assertIsNone(thirtieth_descriptor(r))
        r=example('125273')['source'];title=r['variation'].replace('(008)','')
        r.update(variation=title,collectorNumber='',identityEvidence={**r['identityEvidence'],'title':title})
        self.assertIsNone(thirtieth_descriptor(r))

    def test_complete_physical_group_rejects_rivals_and_unknown_metadata(self):
        for pid in PRODUCTS:
            e=example(pid);r,c=e['source'],e['official']
            for change in ({'id':'rival'},{'id':'rival','frame':'1993'},{'id':'rival','frame':None},
                           {'id':'rival','digital':None},{'id':'rival','promo_types':['unknown']}):
                # An alternate known modern frame is distinct; unknown or
                # same-frame rivals cannot establish a unique retro print.
                self.assertIsNone(unique_thirtieth_print(r,e['officialCandidates']+[{**c,**change}]))
            for change in ({'digital':None},{'digital':True},{'oversized':True},{'lang':'ja'},
                           {'set_name':'Other'},{'finishes':['foil']},{'promo_types':['unknown']},
                           {'frame_effects':['unknown']},{'layout':'art_series'}):
                group=[{**x,**change} if x['id']==c['id'] else x for x in e['officialCandidates']]
                self.assertIsNone(unique_thirtieth_print(r,group))

    def test_current_ck_identity_and_retro_or_token_grammar_required(self):
        for pid in PRODUCTS:
            e=example(pid)
            for change in ({'name':'Other'},{'ckName':''},{'ckName':'Other'},{'foil':True},
                           {'sku':''},{'scryfallId':'other'},{'scryfallSet':'other'},
                           {'collectorNumber':'999'},{'edition':'Other'},{'variation':'Unknown'},
                           {'variation':'999 - Retro Frame - Not Tournament Legal'}):
                self.assertFalse(ck_thirtieth_matches({**e['ck'],**change},e['official']))


class ThirtiethPipelineTests(unittest.TestCase):
    render=pipeline_fixture.SLDStarPipelineTests.render

    def fixture(self,pid='124183',rival=False):
        e=example(pid);r,c=e['source'],e['ck'];official=e['officialCandidates']
        r.update(buy={'EN':8000},buyCapturedAt=AT,buyStatus='available',sale={'EN':{'NM':10}},
                 saleStock={'EN':{'NM':2}},retailVerified=True,saleCapturedAt=AT)
        c.update(conditions={'nm_price':'20.00','nm_qty':3},cashUsd=100,qtyBuying=4)
        if rival:official.append({**e['official'],'id':'rival','promo_types':['unknown']})
        hr={'meta':{'items':1,'generatedAt':AT,'jpyCny':0.05},'items':[r]}
        ck={'meta':{'capturedAt':AT},'cards':[c]}
        resolutions,identities=build_proofs(iter(official),hr,AT,'complete-real-fixture',AT)
        fx={'base_code':'USD','rates':{'JPY':160},'sourceAt':AT}
        catalog=build_catalog(hr,ck,fx,identities,{},AT,resolutions)
        data=market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz':hr,'hareruya_opportunity_catalog.json.gz':catalog,
            'hareruya_ck_retail.json.gz':ck,'data.json.gz':{'meta':{'generatedAt':AT},'cards':[copy.deepcopy(c)]},
            'hareruya_ck_fx.json':fx})
        return data,official

    def test_source_bulk_and_cloud_both_directions_and_quote_preservation(self):
        for pid in PRODUCTS:
            data,official=self.fixture(pid);before=copy.deepcopy((data,official))
            row=data['hareruya_opportunity_catalog.json.gz']['items'][0]
            self.assertEqual(row['matchStatus'],'verified',row)
            routes,quotes=self.render(data,official)
            self.assertEqual(len(routes),2,pid);self.assertTrue(all(q['verified'] for q in quotes))
            forward=next(x for x in routes if x['sale']['store']=='ck')
            self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity']),(20,3))
            self.assertEqual(forward['buy']['originalPrice'],8000)
            for route in routes:
                for q in (route['sale'],route['buy']):
                    self.assertEqual(q['capturedAt'],AT)
                    self.assertEqual(q['anniversaryEvidence']['hareruya']['set'],'30A')
            self.assertEqual((data,official),before)

    def test_missing_proof_current_source_and_official_conflicts_never_fallback(self):
        for pid in ('124183','125273','125276','124412'):
            for mode in ('missing','canonical','canonical_title','wrong_source_title','wrong_source_language',
                         'wrong_source_foil','wrong_source_number','no_official','rival','wrong_saved_frame'):
                with self.subTest(pid=pid,mode=mode):
                    data,official=self.fixture(pid)
                    catalog=data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    source=data['hareruya_prices_light.json.gz']['items'][0]
                    if mode in ('missing','canonical','canonical_title'):
                        catalog.pop('anniversaryEvidence')
                        if mode!='missing':source.update(set=catalog['set'],collectorNumber=catalog['collectorNumber'])
                        if mode=='canonical_title':source['variation']=source['variation'].replace('[30A]','['+catalog['set']+']')
                    elif mode=='wrong_source_title':source['variation']+=' Unknown'
                    elif mode=='wrong_source_language':source['language']='JP'
                    elif mode=='wrong_source_foil':source['foil']=True
                    elif mode=='wrong_source_number':source['collectorNumber']='999'
                    elif mode=='no_official':official.clear()
                    elif mode=='rival':official.append({**example(pid)['official'],'id':'rival','promo_types':['unknown']})
                    else:catalog['anniversaryEvidence']['official']['frame']='1993'
                    if mode in ('missing','canonical','canonical_title'):
                        with self.assertRaisesRegex(ValueError,'30A source/runtime mismatch'):
                            self.render(data,official)
                        continue
                    routes,quotes=self.render(data,official)
                    self.assertEqual(routes,[]);self.assertFalse(any(q['verified'] for q in quotes))

    def test_bulk_complete_group_rival_refuses_source_identity(self):
        for pid in ('124183','125273','125276'):
            data,_=self.fixture(pid,rival=True)
            self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'],'verified')

    def test_old_catalog_aborts_before_any_output_and_current_catalog_builds(self):
        for pid in ('124412','125273'):
            data,official=self.fixture(pid)
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);out=root/'out';out.mkdir()
                sentinel=out/'japan-market.json.gz';sentinel.write_bytes(b'previous-release-unchanged')
                path=root/'official.jsonl.gz'
                with gzip.open(path,'wt') as stream:
                    for card in official:stream.write(json.dumps(card)+'\n')
                previous={p.name:p.read_bytes() for p in out.iterdir()}
                old=copy.deepcopy(data);old['hareruya_opportunity_catalog.json.gz']['items'][0].pop('anniversaryEvidence')
                for name,value in old.items():write(name,value,root)
                with self.assertRaisesRegex(ValueError,'30A source/runtime mismatch'), contextlib.redirect_stdout(io.StringIO()):
                    build(root,out,catalog_path=path)
                self.assertEqual({p.name:p.read_bytes() for p in out.iterdir()},previous)
                for name,value in data.items():write(name,value,root)
                with contextlib.redirect_stdout(io.StringIO()):build(root,out,catalog_path=path)
                self.assertNotEqual(sentinel.read_bytes(),previous[sentinel.name])
                result=json.loads(gzip.decompress((out/'japan-opportunities.json.gz').read_bytes()))
                self.assertEqual(len(result['items']),2)

    def test_unverified_or_explicit_modern_catalog_does_not_block_publication(self):
        data,official=self.fixture();proof=data['hareruya_opportunity_catalog.json.gz']['items'][0]
        proof.pop('anniversaryEvidence');proof['matchStatus']='ambiguousPrint'
        require_thirtieth_catalog_evidence([proof],{}, {})
        proof['matchStatus']='verified'
        modern={**example()['official'],'frame':'2015'}
        source=example()['source'];source['variation']=source['variation'].replace('■旧枠■','')
        source['identityEvidence']['title']=source['variation']
        require_thirtieth_catalog_evidence([proof],{(str(proof['productId']),'EN'):source},
            {proof['scryfallId']:{'treatmentPrint':modern}})

    def test_current_and_recent_ck_conflicts_preserve_original_quote(self):
        for pid in ('124183','125273','125276'):
            for change in ({'name':'Other'},{'ckName':'Other'},{'variation':'Unknown'},{'foil':True}):
                data,official=self.fixture(pid)
                for name in ('data.json.gz','hareruya_ck_retail.json.gz'):data[name]['cards'][0].update(change)
                self.assertEqual(self.render(data,official)[0],[])
                data,official=self.fixture(pid);recent=data['hareruya_ck_retail.json.gz']
                recent['meta']['capturedAt']='2026-12-10T09:07:00+00:00'
                recent['cards'][0].update(conditions={'nm_price':22,'nm_qty':9},cashUsd=120,**change)
                routes,_=self.render(data,official)
                forward=next(x for x in routes if x['sale']['store']=='ck')
                self.assertEqual((forward['sale']['originalPrice'],forward['sale']['quantity'],forward['sale']['capturedAt']),(20,3,AT))

    def test_compact_rehydration_requires_same_snapshot_and_preserves_conflicting_evidence(self):
        for pid in ('124183','125273'):
            data,official=self.fixture(pid);raw=data['hareruya_prices_light.json.gz']
            light={'meta':copy.deepcopy(raw['meta']),'items':[trim_item(raw['items'][0])]}
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'raw.json';path.write_text(json.dumps(raw))
                restored=restore_authoritative_titles(light,path)
                self.assertEqual(restored['items'][0]['identityEvidence'],raw['items'][0]['identityEvidence'])
                data['hareruya_prices_light.json.gz']=restored;self.assertEqual(len(self.render(data,official)[0]),2)
                for conflict in ({},None):
                    bad=copy.deepcopy(light);bad['items'][0]['identityEvidence']=conflict
                    restored=restore_authoritative_titles(bad,path);self.assertEqual(restored['items'][0]['identityEvidence'],conflict)
                    data['hareruya_prices_light.json.gz']=restored;self.assertEqual(self.render(data,official)[0],[])


if __name__=='__main__':unittest.main()

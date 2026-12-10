"""Retained real event products; no network or captures in these tests."""
import copy
import json
from pathlib import Path
import unittest

from hareruya_event_identity import (event_descriptor, event_source_required, event_official_required,
    event_group_member, unique_event_print, event_pair_evidence, revalidate_event_evidence,
    ck_event_finish, event_resolution_key, resolve_event_product, EventCatalog,
    event_ck_index, event_ck_claims, event_physical_index, event_conflicting_claims)

FIXTURES = json.loads((Path(__file__).parent / 'fixtures/hareruya_event_real.json').read_text())


def example(family='fnm', product=None):
    return copy.deepcopy(next(x for x in FIXTURES if (x['productId'] == product if product else
        x['family'] == family and x['status'] == 'proven')))


def proof(x):
    return event_pair_evidence(x['source'], x['selectedCK'], x['officialGroup']['cards'][0],
                              x['officialGroup'], x['ckClaims'])


class EventIdentityTests(unittest.TestCase):
    def test_real_six_families_double_face_split_modern_frame_and_sideboard(self):
        families = set()
        for x in copy.deepcopy(FIXTURES):
            if x['status'] != 'proven': continue
            before = copy.deepcopy(x); families.add(x['family']); p = proof(x)
            self.assertIsNotNone(p, x['productId'])
            self.assertEqual(p['finish'], 'foil' if x['source']['foil'] else 'nonfoil')
            self.assertTrue(revalidate_event_evidence(p, x['officialGroup']['cards'][0],
                x['officialGroup'], x['ckClaims'], x['source'], x['selectedCK']))
            self.assertTrue(event_source_required(x['source']))
            self.assertTrue(event_official_required(x['officialGroup']['cards'][0]))
            self.assertEqual(x, before)
        self.assertEqual(families, {'fnm', 'judge', 'grandPrix', 'wmcq', 'baseSetPromoPack', 'worldChampionshipGold'})

    def test_no_saved_proof_self_validation_or_incomplete_catalog(self):
        for fam in {x['family'] for x in FIXTURES}:
            x=example(fam); p=proof(x); exact=x['officialGroup']['cards'][0]
            self.assertIsNone(event_pair_evidence(x['source'],x['selectedCK'],exact))
            self.assertFalse(revalidate_event_evidence(p,exact,x['officialGroup'],x['ckClaims']))
            self.assertFalse(revalidate_event_evidence(p,exact,None,x['ckClaims'],x['source'],x['selectedCK']))
            self.assertFalse(revalidate_event_evidence(p,exact,x['officialGroup'],None,x['source'],x['selectedCK']))
            for mutate in ({'complete':False},{'complete':1},{'cards':[]},{'numberIds':[]},
                           {'numberIds':[exact['id'],'another-official-sid']}):
                self.assertIsNone(unique_event_print(x['source'],{**x['officialGroup'],**mutate}))

    def test_all_same_name_and_number_rivals_are_preserved_as_ambiguity(self):
        x=example(); exact=x['officialGroup']['cards'][0]
        for rival in ({**exact,'id':'another'}, {**exact,'id':'another','illustration_id':'another'},
                      {**exact,'id':'another','promo_types':exact['promo_types']+['serialized']}):
            self.assertTrue(event_group_member(x['source'],rival))
            self.assertIsNone(unique_event_print(x['source'],{**x['officialGroup'],'cards':[exact,rival]}))
        self.assertIsNone(unique_event_print(x['source'],{**x['officialGroup'],'numberIds':[exact['id'],'different-name-same-number']}))

    def test_current_source_and_directory_cannot_be_rewritten_by_saved_proof(self):
        x=example(); p=proof(x); exact=x['officialGroup']['cards'][0]; original=x['source']
        for change in ({'name':'Another Card'},{'language':'JP'},{'foil':False},{'foil':1},
                       {'set':'Other'},{'collectorNumber':'123'},{'variation':original['variation']+' Unknown'},
                       {'identityEvidence':None},{'identityEvidence':'invalid'}):
            row={**original,**change}
            self.assertIsNone(event_descriptor(row))
            self.assertFalse(revalidate_event_evidence(p,exact,x['officialGroup'],x['ckClaims'],row,x['selectedCK']))
        ie=original['identityEvidence']
        for changed in ({'title':'Other'},{'language':'JP'},{'kind':'officialDetail'},
                        {'url':ie['url'].replace('lang=EN','lang=JP')},
                        {'listingUrl':ie['listingUrl'].replace('cardset=277','cardset=1')},
                        {'listingUrl':ie['listingUrl']+'&rarity[]=1'},
                        {'listingUrl':ie['listingUrl']+'&unknown='},
                        {'listingUrl':ie['listingUrl']+'&sort=price'},
                        {'listingUrl':ie['listingUrl']+'&page=2'},
                        {'listingUrl':ie['listingUrl'].replace('language%5B%5D=2','language%5B%5D=1')},
                        {'listingUrl':ie['listingUrl'].replace('purchaseFlg=1','purchaseFlg=0')},
                        {'listingUrl':ie['listingUrl']+'#different'}):
            self.assertIsNone(event_descriptor({**original,'identityEvidence':{**ie,**changed}}),changed)
        self.assertIsNone(event_descriptor(example(product='107285')['source']))

    def test_current_ck_strict_names_number_product_and_all_competitors(self):
        for fam in {x['family'] for x in FIXTURES}:
            x=example(fam); original=x['selectedCK']; exact=x['officialGroup']['cards'][0]
            for change in ({'name':'Other'},{'ckName':'Other'},{'scryfallId':'other-official-id'},
                           {'scryfallSet':'OTHER'},{'collectorNumber':'999999'},
                           {'edition':'Ordinary'},{'variation':original['variation']+' Unknown'},
                           {'variation':'Foil'},{'foil':not original['foil']},{'foil':1}):
                card={**original,**change}
                self.assertIsNone(event_pair_evidence(x['source'],card,exact,x['officialGroup'],[card]),(fam,change))
            for change in ({'sku':'rival'},{'sku':'rival','scryfallId':'known-other-official-id'},
                           {'sku':'rival','variation':'Unknown'},{'sku':'rival','name':'Other'}):
                self.assertIsNone(event_pair_evidence(x['source'],original,exact,x['officialGroup'],x['ckClaims']+[{**original,**change}]),(fam,change))
            self.assertIsNone(event_pair_evidence(x['source'],original,exact,x['officialGroup'],x['ckClaims']+[original]))

    def test_promopack_two_explicit_finishes_are_separate_but_unknown_is_not_ignored(self):
        x=example('baseSetPromoPack'); exact=x['officialGroup']['cards'][0]
        self.assertEqual(set(exact['finishes']),{'nonfoil','foil'})
        self.assertEqual({c['foil'] for c in x['ckClaims']},{False,True})
        self.assertIsNotNone(proof(x))
        other=next(c for c in x['ckClaims'] if c['foil'] is not x['source']['foil'])
        changed=[{**c,'variation':'Unknown'} if c['sku']==other['sku'] else c for c in x['ckClaims']]
        self.assertIsNone(event_pair_evidence(x['source'],x['selectedCK'],exact,x['officialGroup'],changed))

    def test_gold_full_player_year_sideboard_and_single_physical_group(self):
        for x in [example('worldChampionshipGold'), next(copy.deepcopy(x) for x in FIXTURES
                  if x['family']=='worldChampionshipGold' and '(SB)' in x['source']['variation'])]:
            self.assertIsNotNone(proof(x)); row=x['source']; card=x['selectedCK']; exact=x['officialGroup']['cards'][0]
            desc=event_descriptor(row)
            for player in ('Another Player',desc['player']+' Jr'):
                changed={**row,'variation':row['variation'].replace(desc['player'],player)}
                changed['identityEvidence']={**row['identityEvidence'],'title':changed['variation']}
                self.assertIsNone(event_pair_evidence(changed,card,exact,x['officialGroup'],x['ckClaims']))
            changed={**card,'variation':card['variation'].replace(' - Sideboard','') if ' - Sideboard' in card['variation']
                     else card['variation'].replace(') - Not', ' - Sideboard) - Not')}
            self.assertIsNone(event_pair_evidence(row,changed,exact,x['officialGroup'],[changed]))
            changed={**card,'variation':card['variation'].replace(exact['set_name'][-4:],'1996')}
            self.assertIsNone(ck_event_finish(changed,exact))
            self.assertIsNone(event_descriptor({**row,'set':'PT96'}))

    def test_explicit_unknown_finish_and_changed_official_process_stay_rejected(self):
        for fam in {x['family'] for x in FIXTURES}:
            x=example(fam); row=x['source']; exact=x['officialGroup']['cards'][0]
            for suffix in ('【Signed】','(Serialized)','■Unknown■','(FNM)'):
                modified={**row,'variation':row['variation']+suffix}
                modified['identityEvidence']={**row['identityEvidence'],'title':modified['variation']}
                self.assertIsNone(event_descriptor(modified),(fam,suffix))
            for mutation in ({'digital':True},{'oversized':True},{'lang':'ja'},
                             {'promo_types':(exact.get('promo_types') or [])+['serialized']}):
                other={**exact,**mutation};group={**x['officialGroup'],'cards':[other]}
                self.assertIsNone(event_pair_evidence(row,x['selectedCK'],other,group,x['ckClaims']))

    def test_resolution_requires_complete_current_group_and_preserves_composite_number(self):
        for fam in {x['family'] for x in FIXTURES}:
            x=example(fam); key=event_resolution_key(x['source']); at=x['officialGroup']['checkedAt']
            found,reason=resolve_event_product(x['source'],{key:x['officialGroup']},at)
            self.assertFalse(reason);self.assertEqual(found[2],proof(x)['finish'])
            self.assertEqual(found[1],proof(x)['collectorNumber'])
            self.assertIsNone(resolve_event_product(x['source'],{},at)[0])
            stale={**x['officialGroup'],'checkedAt':'2020-01-01T00:00:00+00:00'}
            self.assertIsNone(resolve_event_product(x['source'],{key:stale},at)[0])

    def test_stream_must_finish_and_counts_other_name_same_number_and_duplicates(self):
        x=example(); exact=x['officialGroup']['cards'][0]; stream=EventCatalog(); stream.add(exact)
        self.assertIsNone(unique_event_print(x['source'],stream.group(x['source'])))
        stream.finish()
        self.assertIsNotNone(unique_event_print(x['source'],stream.group(x['source'])))
        with self.assertRaises(ValueError):stream.add(exact)
        for rival in (copy.deepcopy(exact),{**exact,'id':'rival','name':'Other','promo_types':[]}):
            stream=EventCatalog();stream.add(exact);stream.add(rival);stream.finish()
            self.assertIsNone(unique_event_print(x['source'],stream.group(x['source'])))
        for rival in ({**exact,'id':'rival','digital':None},
                      {**exact,'id':'rival','collector_number':'999999','digital':None},
                      {**exact,'id':'rival','name':'Other','promo_types':[],'oversized':None}):
            stream=EventCatalog();stream.add(exact);stream.add(rival);stream.finish()
            self.assertIsNone(unique_event_print(x['source'],stream.group(x['source'])))
        rivals=event_ck_claims(exact,event_ck_index(x['ckClaims']+[copy.deepcopy(x['selectedCK'])]))
        self.assertEqual(len(rivals),len(x['ckClaims'])+1)
        other={**x['selectedCK'],'sku':'rival','scryfallId':'another-existing-sid'}
        self.assertEqual(event_conflicting_claims(other,event_physical_index([exact])),[exact])


if __name__=='__main__':unittest.main()

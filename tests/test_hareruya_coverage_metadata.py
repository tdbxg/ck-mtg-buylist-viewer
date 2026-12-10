"""Coverage completion is current campaign evidence, not cumulative history."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import build_japan_market as market
PARTIAL=json.loads((Path(__file__).parent/'fixtures/hareruya_coverage_en08.json').read_text())
CAMPAIGN=json.loads((Path(__file__).parent/'fixtures/hareruya_coverage_campaign_en08.json').read_text())
AT='2026-12-10T12:00:00+00:00'
class CoverageMetadata(unittest.TestCase):
    def complete(self):
        c=copy.deepcopy(PARTIAL);v=c['verifiedCoverage'];v.update(complete=True,verifiedPartitions=852,unresolvedPartitions=0)
        for lang in ('EN','JP'):v['byLanguage'][lang].update(complete=True,verifiedPartitions=426,unresolvedPartitions=0)
        return c
    def summary(self,c):
        return market.hareruya_coverage_metadata({'catalogCoverage':c,'catalogRotation':{'campaign':copy.deepcopy(CAMPAIGN)}},AT)
    def test_real_712_is_partial_and_complete_852_is_only_public_catalog_complete(self):
        self.assertTrue(hasattr(market,'hareruya_coverage_metadata'))
        raw=copy.deepcopy(PARTIAL);before=copy.deepcopy(raw)
        out=self.summary(raw);self.assertEqual(out['coverageStatus'],'partial');self.assertIn('712/852',out['coverage']);self.assertEqual(raw,before)
        out=self.summary(self.complete());self.assertEqual((out['status'],out['coverageStatus']),('ok','publicCatalogComplete'))
        self.assertIn('历史报价',out['coverage']);self.assertIn('原采集时间',out['coverage']);self.assertNotIn('catalogCoverage',out)
    def test_missing_false_invalid_campaign_or_inconsistent_counts_never_claim_complete(self):
        for field,value in [('complete',1),('complete',False),('partitions',0),('partitions',True),('partitions','852'),('verifiedPartitions',851),('unresolvedPartitions',1),('campaignId',''),('campaignId','not-a-campaign'),('scopeSha256','bad'),('startedAt','bad'),('oldestVerifiedAt',None),('newestVerifiedAt','2026-12-11T12:00:00Z'),('startedAt','2026-12-10T11:59:59Z'),('startedAt','2026-12-10T07:00:00')]:
            c=self.complete();c['verifiedCoverage'][field]=value
            self.assertEqual(self.summary(c)['coverageStatus'],'partial',(field,value))
        for field in self.complete()['verifiedCoverage']:
            if field=='meaning':continue
            c=self.complete();del c['verifiedCoverage'][field]
            self.assertEqual(self.summary(c)['coverageStatus'],'partial',field)
    def test_both_language_groups_must_close_and_match_declared_scope(self):
        for lang in ('EN','JP'):
            for field,value in [('complete',False),('partitions',425),('verifiedPartitions',425),('unresolvedPartitions',1),('partitions',True)]:
                c=self.complete();c['verifiedCoverage']['byLanguage'][lang][field]=value
                self.assertEqual(self.summary(c)['coverageStatus'],'partial',(lang,field))
            c=self.complete();del c['verifiedCoverage']['byLanguage'][lang]
            self.assertEqual(self.summary(c)['coverageStatus'],'partial')
        for field,value in [('languages',['EN']),('partitions',426),('byLanguage',{'EN':{'partitions':426}})]:
            c=self.complete();c[field]=value;self.assertEqual(self.summary(c)['coverageStatus'],'partial',field)
        c=self.complete();c['verifiedCoverage']['byLanguage']['FR']=c['verifiedCoverage']['byLanguage']['JP'].copy()
        self.assertEqual(self.summary(c)['coverageStatus'],'partial')
    def test_ever_completed_is_not_a_current_proof(self):
        c=copy.deepcopy(PARTIAL);c.update(complete=True,everCompletedPartitions=852,neverCompletedPartitions=0)
        for row in c['byLanguage'].values():row.update(complete=True,everCompletedPartitions=426)
        self.assertEqual(self.summary(c)['coverageStatus'],'partial')
        for malformed in ({},None,[],{'verifiedCoverage':None}):self.assertEqual(self.summary(malformed)['coverageStatus'],'partial')

    def test_verified_summary_must_match_current_rotation_campaign(self):
        c=self.complete();v=c['verifiedCoverage'];campaign=copy.deepcopy(CAMPAIGN)
        for field,value in [('id','0'*24),('scopeSha256','0'*64),('startedAt','2026-12-01T00:00:00Z')]:
            meta={'catalogCoverage':c,'catalogRotation':{'campaign':{**campaign,field:value}}}
            self.assertEqual(market.hareruya_coverage_metadata(meta,AT)['coverageStatus'],'partial',field)
        for rotation in (None,{},[],{'campaign':None}):
            self.assertEqual(market.hareruya_coverage_metadata({'catalogCoverage':c,'catalogRotation':rotation},AT)['coverageStatus'],'partial')

    def test_current_scope_keys_counts_and_hash_must_prove_the_same_scope(self):
        for mode in ('missing','duplicate','foreign_language','four_of_852','wrong_language_counts','missing_signature','unknown_signature','invalid_signature','wrong_hash'):
            c=self.complete();campaign=copy.deepcopy(CAMPAIGN)
            if mode=='missing':campaign.pop('scopeKeys')
            elif mode=='duplicate':campaign['scopeKeys'][0]=campaign['scopeKeys'][1]
            elif mode=='foreign_language':campaign['scopeKeys'][0]=campaign['scopeKeys'][0].replace('EN','FR')
            elif mode=='four_of_852':
                c['partitions']=c['verifiedCoverage']['partitions']=c['verifiedCoverage']['verifiedPartitions']=4
                for lang in ('EN','JP'):
                    c['byLanguage'][lang]['partitions']=2;c['verifiedCoverage']['byLanguage'][lang].update(partitions=2,verifiedPartitions=2)
            elif mode=='wrong_language_counts':
                for lang,value in [('EN',400),('JP',452)]:
                    c['byLanguage'][lang]['partitions']=value;c['verifiedCoverage']['byLanguage'][lang].update(partitions=value,verifiedPartitions=value)
            elif mode=='missing_signature':campaign['scopeSignatures'].pop(next(iter(campaign['scopeSignatures'])))
            elif mode=='unknown_signature':campaign['scopeSignatures']['999999|EN|all']='0'*64
            elif mode=='invalid_signature':campaign['scopeSignatures'][campaign['scopeKeys'][0]]=None
            else:campaign['scopeSignatures'][campaign['scopeKeys'][0]]='0'*64
            out=market.hareruya_coverage_metadata({'catalogCoverage':c,'catalogRotation':{'campaign':campaign}},AT)
            self.assertEqual(out['coverageStatus'],'partial',mode)

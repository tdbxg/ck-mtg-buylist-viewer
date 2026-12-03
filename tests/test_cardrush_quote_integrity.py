import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_cardrush_hareruya_compare import unique_cardrush_quotes
from match_cardrush_buylist import match_rows

class QuoteIntegrityTests(unittest.TestCase):
    def row(self,price,**kw):
        return dict(scryfallId='exact-print',foil=False,language='英語',buyPriceJpy=price,**kw)
    def test_conflicts_are_excluded_regardless_of_input_order(self):
        rows=[self.row(30),self.row(2000),self.row(30)]
        for items in [rows,list(reversed(rows))]:
            quotes,count=unique_cardrush_quotes(items)
            self.assertEqual(quotes,{})
            self.assertEqual(count,1)
    def test_same_prices_can_deduplicate_and_languages_remain_distinct(self):
        jp={**self.row(2000),'language':'日本語'}
        quotes,count=unique_cardrush_quotes([self.row(30),self.row(30),jp])
        self.assertEqual(len(quotes),2);self.assertEqual(count,0)
    def test_reprint_family_does_not_imply_a_specific_collector_print(self):
        rows,reasons=match_rows([{'name':'(GNT)ラノワールのエルフ/Llanowar Elves','pack_code':'Reprint Cards(Secret Lair Commander)','amount':30}],{})
        self.assertEqual(rows,[])
        self.assertEqual(reasons,{'sourceEditionUnverified':1})

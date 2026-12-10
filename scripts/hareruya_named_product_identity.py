"""Exact named-product evidence; never turn a display label into a global alias.

Bindings are the retained EN listing categories in a2217f4, corroborated by
complete official product groups and current CK product labels. The original
EVG correction is bounded to independently reviewed products, never a code alias.
"""
import copy
import re
from urllib.parse import urlparse, parse_qs

METHOD = 'explicitNamedProductCompletePhysicalGroup'
SOURCE_FIELDS = ('productId','name','language','variation','set','collectorNumber','foil')
EVIDENCE_FIELDS = ('title','language','kind','url','listingUrl')
CK_FIELDS = ('sku','scryfallId','scryfallSet','collectorNumber','name','ckName','variation','edition','foil')
OFFICIAL_FIELDS = ('id','name','set','set_name','collector_number','lang','finishes','promo_types',
    'digital','oversized','layout','type_line','frame','frame_effects','border_color','full_art','textless',
    'card_faces','printed_name','flavor_name','oracle_id','illustration_id')
# raw label: (official set, exact official product name, source directory, CK product label)
BINDINGS = {
 'MH1-RT':('h1r','Modern Horizons 1 Timeshifts','268','Modern Horizons - Retro Frames'),
 'Mythic Edition':('med','Mythic Edition',None,'Masterpiece Series: Mythic Edition'),
 'Slivers':('h09','Premium Deck Series: Slivers','84','Premium Deck Series: Slivers'),
 'DD3・DvD':('dvd','Duel Decks Anthology: Divine vs. Demonic','133','Duel Decks: Anthology'),
 'DD3・EvG':('evg','Duel Decks Anthology: Elves vs. Goblins','134','Duel Decks: Anthology'),
 'DD3・GvL':('gvl','Duel Decks Anthology: Garruk vs. Liliana','135','Duel Decks: Anthology'),
 'DD3・JvC':('jvc','Duel Decks Anthology: Jace vs. Chandra','136','Duel Decks: Anthology'),
 'EVG':('dd1','Duel Decks: Elves vs. Goblins','69','Duel Decks: Elves Vs. Goblins'),
}
# Original products use their own retained catalog, never the Anthology alias.
ORIGINAL_DECK_BINDINGS = {
 'EvK/DDO':('ddo','Duel Decks: Elspeth vs. Kiora','140','Duel Decks: Elspeth Vs. Kiora'),
 'NvO/DDR':('ddr','Duel Decks: Nissa vs. Ob Nixilis','158','Duel Decks: Nissa Vs. Ob Nixilis'),
 'AvN':('ddh','Duel Decks: Ajani vs. Nicol Bolas','101','Duel Decks: Ajani Vs. Nicol Bolas'),
 'DvD':('ddc','Duel Decks: Divine vs. Demonic','77','Duel Decks: Divine Vs. Demonic'),
 'JvC':('dd2','Duel Decks: Jace vs. Chandra','75','Duel Decks: Jace Vs. Chandra'),
 'VvK':('ddi','Duel Decks: Venser vs. Koth','105','Duel Decks: Venser Vs. Koth'),
 'SvC/DDN':('ddn','Duel Decks: Speed vs. Cunning','130','Duel Decks: Speed Vs. Cunning'),
 'PvC':('dde','Duel Decks: Phyrexia vs. the Coalition','86','Duel Decks: Phyrexia Vs. The Coalition'),
 'ZvE/DDP':('ddp','Duel Decks: Zendikar vs. Eldrazi','146','Duel Decks: Zendikar Vs. Eldrazi'),
 'GvL':('ddd','Duel Decks: Garruk vs. Liliana','83','Duel Decks: Garruk Vs. Liliana'),
 'HvM':('ddl','Duel Decks: Heroes vs. Monsters','119','Duel Decks: Heroes Vs. Monsters'),
 'MvM/DDS':('dds','Duel Decks: Mind vs. Might','165','Duel Decks: Mind Vs. Might'),
 'KvD':('ddg','Duel Decks: Knights vs. Dragons','96','Duel Decks: Knights Vs. Dragons'),
 'IvG':('ddj','Duel Decks: Izzet vs. Golgari','110','Duel Decks: Izzet Vs. Golgari'),
 'EvT':('ddf','Duel Decks: Elspeth vs. Tezzeret','92','Duel Decks: Elspeth Vs. Tezzeret'),
 'EvI/DDU':('ddu','Duel Decks: Elves vs. Inventors','204','Duel Decks: Elves Vs. Inventors'),
 'BvC/DDQ':('ddq','Duel Decks: Blessed vs. Cursed','151','Duel Decks: Blessed Vs. Cursed'),
 'JvV':('ddm','Duel Decks: Jace vs. Vraska','123','Duel Decks: Jace Vs. Vraska'),
 'SvT':('ddk','Duel Decks: Sorin vs. Tibalt','114','Duel Decks: Sorin Vs. Tibalt'),
 'MvG/DDT':('ddt','Duel Decks: Merfolk vs. Goblins','184','Duel Decks: Merfolk vs. Goblins'),
}
ORIGINAL_DECK_SETS = frozenset(v[0] for v in ORIGINAL_DECK_BINDINGS.values()) | {'dd1'}
BINDINGS.update(ORIGINAL_DECK_BINDINGS)
BINDINGS['アンパサンド・カード']=('pafr','Adventures in the Forgotten Realms Promos','266','Promotional')
for suffix, code, directory in [('Dragons','drb','73'),('Exiled','v09','80'),('Relics','v10','91'),
    ('Legends','v11','100'),('Realms','v12','109'),('Twenty','v13','118'),('Annihilation','v14','129'),
    ('Angels','v15','145'),('Lore','v16','156'),('Transform','v17','207')]:
    BINDINGS['FtV:'+suffix]=(code,'From the Vault: '+suffix,directory,'From the Vault: '+suffix)
TARGET_SETS = frozenset(v[0] for v in BINDINGS.values())
MYTHIC = {'MED-GRN':('205','GR'),'MED-RNA':('206','RA'),'MED-WAR':('210','WS')}
DECKS = {'dvd':'Divine vs Demonic','evg':'Elves vs Goblins','gvl':'Garruk vs Liliana','jvc':'Jace vs Chandra'}
ORIGINAL_EVG_PRODUCTS = frozenset({'34315','37550','37583','37585','37587','37588','37591','37598','37604','37607','37618','37657'})


def named_official_required(exact):
    if not exact:return False
    if exact.get('set')=='pafr':
        return bool(set(exact.get('promo_types') or []) & {'embossed','instore'}
                    or re.fullmatch(r'\d+a', str(exact.get('collector_number') or '')))
    return exact.get('set') in TARGET_SETS


def ampersand_number_group(value):
    match=re.match(r'^(\d+)',str(value or ''))
    return str(int(match[1])) if match else ''


def named_source_scope(row):
    return (row.get('rawSet') or row.get('set')) in BINDINGS


def named_number(value, set_code=''):
    from build_hareruya_opportunities import number
    value=str(value or '').strip()
    if str(set_code).lower()=='med':
        match=re.fullmatch(r'(GR|RA|WS)([1-8])',value,re.I)
        return match[1].lower()+match[2] if match else ''
    return number(value)


def source_identity(row):
    result={k:row.get(k) for k in SOURCE_FIELDS}
    result['identityEvidence']={k:(row.get('identityEvidence') or {}).get(k) for k in EVIDENCE_FIELDS}
    return result


def official_identity(card):
    result={k:copy.deepcopy(card.get(k)) for k in OFFICIAL_FIELDS}
    for k in ('promo_types','frame_effects','card_faces'):result[k]=result[k] or []
    return result


def named_descriptor(row):
    from build_hareruya_opportunities import name_key,without_names,number
    from hareruya_titles import title_names
    from print_treatments import hareruya_treatment
    binding=BINDINGS.get(row.get('set'))
    if not binding or row.get('language')!='EN' or not row.get('productId'):return None
    if row.get('set')=='EVG' and str(row['productId']) not in ORIGINAL_EVG_PRODUCTS:return None
    target,product,directory,ck_product=binding;title=str(row.get('variation') or '');markers=without_names(title)
    if re.findall(r'【(EN|JP)】',markers)!=['EN'] or re.findall(r'\[([^\]]+)\]',markers)!=[row['set']]:return None
    try:parsed=title_names(title,'EN')['name']
    except ValueError:return None
    if name_key(parsed)!=name_key(row.get('name')):return None
    finish=hareruya_treatment(title)
    if finish not in ('foil','nonfoil','etched') or row.get('foil') is not (finish!='nonfoil'):return None
    if target!='h1r' and finish=='etched':return None
    if target not in DECKS and target not in ORIGINAL_DECK_SETS and target!='h1r' and finish!='foil':return None
    ev=row.get('identityEvidence') or {};detail=urlparse(str(ev.get('url') or ''));listing=urlparse(str(ev.get('listingUrl') or ''))
    q=parse_qs(listing.query,keep_blank_values=True)
    if (ev.get('title')!=title or ev.get('language')!='EN' or ev.get('kind')!='officialListing'
        or detail.scheme!='https' or detail.hostname!='www.hareruyamtg.com' or detail.fragment
        or detail.path!=f'/ja/purchase/detail/{row["productId"]}' or parse_qs(detail.query)!= {'lang':['EN']}
        or listing.scheme!='https' or listing.hostname!='www.hareruyamtg.com' or listing.fragment
        or listing.path!='/ja/purchase/search' or set(q)-{'cardset','language[]','purchaseFlg','sort','order','page'}
        or q.get('language[]')!=['2'] or q.get('purchaseFlg')!=['1']
        or (q.get('sort'),q.get('order')) not in [(['price'],['DESC']),(['default'],['ASC'])]
        or len(q.get('page',[]))!=1 or not q['page'][0].isdigit() or int(q['page'][0])<1):return None
    subrelease=None
    if target=='med':
        subs=re.findall(r'\((MED-(?:GRN|RNA|WAR))\)',markers)
        if len(subs)!=1:return None
        subrelease=subs[0];directory=MYTHIC[subrelease][0]
    if q.get('cardset')!=[directory]:return None
    numbers=re.findall(r'\((\d+)\)',markers)
    if len(numbers)>1:return None
    explicit=number(numbers[0]) if numbers else ''
    stored=str(row.get('collectorNumber') or '').strip()
    if stored and (not explicit or number(stored)!=explicit):return None
    if target=='pafr' and (not explicit or markers.count('■アンパサンド■')!=1):return None
    if target=='h1r' and (not explicit or markers.count('■旧枠■')!=1):return None
    remaining=markers.replace('【EN】','').replace('['+row['set']+']','')
    for token in ('【Foil】','【エッチング・Foil】'):
        remaining=remaining.replace(token,'')
    if target=='h1r':remaining=remaining.replace('■旧枠■','')
    if target=='pafr':remaining=remaining.replace('■アンパサンド■','')
    if subrelease:remaining=remaining.replace('('+subrelease+')','')
    remaining=re.sub(r'\(\d+\)','',remaining)
    if not re.fullmatch(r'[\s/]*(?:(?:土地|策略|[白青黒赤緑金茶無分])[CRUMBLT]?)?[\s/]*',remaining):return None
    return {'set':target,'nameKey':name_key(row['name']),'finish':finish,'collectorNumber':explicit+'a' if target=='pafr' else explicit,
            'product':product,'sourceLabel':row['set'],'sourceDirectory':directory,'subrelease':subrelease}


def named_resolution_key(row):
    d=named_descriptor(row)
    return '|'.join(('namedProduct',str(row.get('productId')),d['sourceLabel'],d['nameKey'],d['finish'],d['collectorNumber'])) if d else None


def unique_named_print(row,candidates):
    from build_hareruya_opportunities import card_name_keys
    from hareruya_promo_identity import official_promo_type
    d=named_descriptor(row)
    if not d or candidates is None:return None
    same={}
    for card in candidates:
        if card.get('set')!=d['set'] or card.get('lang')!='en':continue
        if d['set']=='pafr':
            if ampersand_number_group(card.get('collector_number')) != ampersand_number_group(d['collectorNumber']):continue
            types=set(card.get('promo_types') or [])
            if (not types & {'embossed','instore'} and card.get('collector_number')!=d['collectorNumber']
                    and official_promo_type(card,'foil') in ('prerelease','promopack')):continue
        elif d['nameKey'] not in card_name_keys(card):continue
        sid=card.get('id')
        if not sid or (sid in same and official_identity(same[sid])!=official_identity(card)):return None
        same[sid]=card
    matches=[]
    for c in same.values():
        if c.get('digital') is True or c.get('oversized') is True:continue
        if d['set']!='pafr' and c.get('finishes') and d['finish'] not in c['finishes']:continue
        if d['set']!='pafr' and d['collectorNumber'] and named_number(c.get('collector_number'),d['set'])!=d['collectorNumber']:continue
        matches.append(c)
    if len(matches)!=1:return None
    c=matches[0]
    if d['nameKey'] not in card_name_keys(c):return None
    if (c.get('digital') is not False or c.get('oversized') is not False or c.get('set_name')!=d['product']
        or not named_number(c.get('collector_number'),c['set']) or d['finish'] not in (c.get('finishes') or [])
        or c.get('layout') not in (('normal','class') if d['set']=='pafr' else ('normal','transform')) or 'Token' in str(c.get('type_line') or '')):return None
    if (not c.get('oracle_id') or not c.get('frame') or not c.get('border_color')
        or type(c.get('full_art')) is not bool or type(c.get('textless')) is not bool):return None
    if c['layout'] in ('normal','class') and not c.get('illustration_id'):return None
    if c['layout']=='transform' and (len(c.get('card_faces') or [])!=2 or
            any(not face.get('name') or not face.get('illustration_id') for face in c['card_faces'])):return None
    if c['set']=='h1r':
        if c.get('frame')!='1997' or set(c.get('promo_types') or [])!={'boosterfun'} or not set(c.get('frame_effects') or []) <= {'tombstone'} or c.get('border_color')!='black':return None
    elif c['set']=='pafr':
        if (c.get('collector_number')!=d['collectorNumber'] or set(c.get('promo_types') or [])!={'embossed','instore'}
                or c.get('finishes')!=['foil'] or c.get('frame')!='2015' or c.get('border_color')!='black'
                or c.get('full_art') is not False or c.get('textless') is not False
                or not set(c.get('frame_effects') or []) <= {'legendary'}):return None
    elif c.get('promo_types'):return None
    elif c['set']=='v17':
        if c.get('layout')!='transform' or not set(c.get('frame_effects') or []) <= {'sunmoondfc','originpwdfc'}:return None
    elif c['set'] in ('v14','v15'):
        if not set(c.get('frame_effects') or []) <= {'miracle'}:return None
    elif c['set'] in ORIGINAL_DECK_SETS-{'dd1'}:
        if not set(c.get('frame_effects') or []) <= {'legendary'} or (c.get('frame_effects') and c.get('frame')!='2015'):return None
    elif c.get('frame_effects'):return None
    if c['set']=='med':
        if not c['collector_number'].startswith(MYTHIC[d['subrelease']][1]) or c.get('border_color')!='borderless':return None
    if c['set'] not in DECKS and c['set'] not in ORIGINAL_DECK_SETS and c['set']!='h1r' and c.get('finishes')!=['foil']:return None
    return c


def ck_named_matches(card,exact,finish=None):
    from build_hareruya_opportunities import card_name_keys,name_key
    if not card or not exact or not named_official_required(exact) or not card.get('sku'):return False
    code=exact['set'];binding=next(v for v in BINDINGS.values() if v[0]==code)
    if (card.get('scryfallId')!=exact.get('id') or card.get('scryfallSet')!=code
        or not named_number(card.get('collectorNumber'),code)
        or named_number(card.get('collectorNumber'),code)!=named_number(exact.get('collector_number'),code)
        or name_key(card.get('name')) not in card_name_keys(exact) or name_key(card.get('ckName')) not in card_name_keys(exact)
        or card.get('edition')!=binding[3]):return False
    variation=str(card.get('variation') or '')
    if code=='h1r':
        treatment={'Foil Retro Frame':'foil','Foil Etched Retro Frame':'etched'}.get(variation)
        # CK retains the old False boolean for its explicitly etched SKU.
        if not treatment or (treatment=='foil' and card.get('foil') is not True) or (treatment=='etched' and type(card.get('foil')) is not bool):return False
    elif code in ORIGINAL_DECK_SETS:
        treatment='foil' if variation=='Foil' else 'nonfoil' if variation=='' else None
        if not treatment or card.get('foil') is not (treatment=='foil'):return False
    elif code=='pafr':
        treatment='foil'
        if variation!='Ampersand Foil' or card.get('foil') is not True or exact.get('finishes')!=['foil'] or set(exact.get('promo_types') or [])!={'embossed','instore'} or not re.fullmatch(r'\d+a',str(exact.get('collector_number') or '')):return False
    elif code in DECKS:
        treatment='foil' if variation==DECKS[code]+' - Foil' else 'nonfoil' if variation==DECKS[code] else None
        if not treatment or card.get('foil') is not (treatment=='foil'):return False
    else:
        treatment='foil'
        if variation or card.get('foil') is not True or exact.get('finishes')!=['foil']:return False
    return treatment in (exact.get('finishes') or []) and (finish is None or finish==treatment)


def ck_named_finish(card,exact):
    for finish in ('foil','nonfoil','etched'):
        if ck_named_matches(card,exact,finish):return finish
    return None


def named_physical_index(official):
    """Index current named print claims independently of a CK-linked SID."""
    result={}
    for exact in official:
        if named_official_required(exact):
            key=(exact['set'],named_number(exact.get('collector_number'),exact['set']))
            result.setdefault(key,{})[exact['id']]=exact
    return result


def named_conflicting_claims(card,index):
    """A wrong linked SID must not erase the SKU's explicit set/number claim."""
    code=str(card.get('scryfallSet') or '').lower()
    physical=(code,named_number(card.get('collectorNumber'),code))
    return [exact for exact in index.get(physical,{}).values()
            if not ck_named_matches(card,exact)]


def proven_other_list_product(card, exact, candidates=None):
    """A separately proven PLST nonfoil cannot compete for a foil-only original.

    Do not rewrite the CK source or infer another entity from its SKU prefix.
    The caller must supply the complete current official PLST collector group.
    Missing or contradictory evidence remains an unknown competing CK row.
    """
    from build_hareruya_opportunities import card_name_keys, name_key
    if (not card or not exact or exact.get('set') not in TARGET_SETS or candidates is None
        or exact.get('finishes') != ['foil'] or exact.get('digital') is not False
        or exact.get('oversized') is not False or exact.get('lang') != 'en'
        or card.get('scryfallId') != exact.get('id') or card.get('scryfallSet') != exact.get('set')
        or named_number(card.get('collectorNumber'),exact['set']) != named_number(exact.get('collector_number'),exact['set'])
        or not card.get('sku') or card.get('foil') is not False
        or card.get('edition') != 'Mystery Booster/The List' or card.get('variation') != exact.get('set_name')
        or name_key(card.get('name')) not in card_name_keys(exact)
        or name_key(card.get('ckName')) not in card_name_keys(exact)):return False
    collector = exact['set'].upper() + '-' + exact['collector_number']
    matches={}
    for c in candidates:
        if c.get('set')!='plst' or c.get('lang')!='en' or c.get('collector_number')!=collector:continue
        if c.get('digital') is True or c.get('oversized') is True:continue
        sid=c.get('id')
        if not sid or (sid in matches and official_identity(matches[sid])!=official_identity(c)):return False
        matches[sid]=c
    if len(matches)!=1:return False
    other=next(iter(matches.values()))
    if (other.get('id')==exact.get('id') or other.get('finishes')!=['nonfoil']
        or other.get('digital') is not False or other.get('oversized') is not False
        or (other.get('promo_types') or [])
        or name_key(other.get('name'))!=name_key(exact.get('name'))
        or other.get('set_name')!='The List' or name_key(card['name']) not in card_name_keys(other)
        or name_key(card['ckName']) not in card_name_keys(other)):return False
    for field in ('oracle_id','illustration_id','frame','border_color'):
        value=exact.get(field)
        if not isinstance(value,str) or not value.strip() or value!=other.get(field):return False
    for field in ('full_art','textless'):
        if type(exact.get(field)) is not bool or type(other.get(field)) is not bool or exact[field]!=other[field]:return False
    return (exact.get('layout') == other.get('layout') == 'normal'
            and (exact.get('frame_effects') or []) == (other.get('frame_effects') or []))


def named_pair_evidence(row,card,exact,candidates=None):
    unique=unique_named_print(row,candidates);desc=named_descriptor(row)
    if not unique or not exact or official_identity(unique)!=official_identity(exact) or not ck_named_matches(card,exact,desc['finish']):return None
    return {'method':METHOD,'scryfallId':exact['id'],'set':exact['set'],'collectorNumber':named_number(exact['collector_number'],exact['set']),
        'finish':desc['finish'],'scope':desc,'hareruya':source_identity(row),'ck':{k:card.get(k) for k in CK_FIELDS},'official':official_identity(exact)}


def revalidate_named_evidence(evidence,exact,candidates=None,row=None,card=None):
    if not isinstance(evidence,dict):return False
    source=row if row is not None else evidence.get('hareruya');ck=card if card is not None else evidence.get('ck')
    if not isinstance(source,dict) or not isinstance(ck,dict):return False
    return named_pair_evidence(source,ck,exact,candidates)==evidence


def resolve_named_product(row,resolutions,at):
    from build_hareruya_opportunities import fresh,iso_now
    d=named_descriptor(row)
    if not d:return None,'setUnknown'
    entry=(resolutions or {}).get(named_resolution_key(row),{})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'),at or iso_now(),168):return None,'identityMissing'
    exact=unique_named_print(row,entry.get('cards'))
    if not exact:return None,'ambiguousPrint'
    return (exact['set'],named_number(exact['collector_number'],exact['set']),d['finish']),''

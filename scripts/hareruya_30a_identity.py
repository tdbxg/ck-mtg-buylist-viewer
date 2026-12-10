"""Strict physical printing evidence for explicit 30A retro cards and tokens.

This is not a set alias. Unmarked frames, Summer Magic and arbitrary token
aliases are excluded. Every proof needs an independently complete official
name/set group and the current two shops' original identity fields.
"""
import copy
import re
from urllib.parse import urlparse, parse_qs

METHOD='explicit30ARetroOrNumberedTokenPhysicalPrint'
TARGET_SETS=frozenset({'30a','t30a'})
SOURCE_FIELDS=('productId','name','language','variation','set','collectorNumber','foil')
EVIDENCE_FIELDS=('title','language','kind','url')
CK_FIELDS=('sku','scryfallId','scryfallSet','collectorNumber','name','ckName','variation','edition','foil')
OFFICIAL_FIELDS=('id','name','set','set_name','collector_number','lang','finishes','promo_types',
                 'digital','oversized','layout','type_line','frame','frame_effects','border_color',
                 'full_art','textless','card_faces','printed_name','flavor_name')


def thirtieth_source_scope(row):
    return str(row.get('rawSet') or row.get('set') or '').upper() in ('30A','T30A')


def thirtieth_official_required(exact):
    return bool(exact and (exact.get('set')=='t30a' or
        (exact.get('set')=='30a' and exact.get('frame')!='2015')))


def thirtieth_source_identity(row):
    result={k:row.get(k) for k in SOURCE_FIELDS}
    result['identityEvidence']={k:(row.get('identityEvidence') or {}).get(k) for k in EVIDENCE_FIELDS}
    return result


def thirtieth_name_row(row):
    """Only this product category's explicit final English Token noun."""
    if row.get('set')=='30A' and re.search(r' token$',str(row.get('name') or ''),re.I):
        return {**row,'name':re.sub(r' token$','',row['name'],flags=re.I),
                'variation':re.sub(r' token(?=》)','',str(row.get('variation') or ''),flags=re.I)}
    return row


def thirtieth_descriptor(row):
    from build_hareruya_opportunities import name_key,number,without_names
    from hareruya_titles import title_names
    from print_treatments import hareruya_treatment
    title=str(row.get('variation') or '');markers=without_names(title)
    if (row.get('set')!='30A' or row.get('language')!='EN' or row.get('foil') is not False
        or not row.get('productId') or not row.get('name') or hareruya_treatment(title)!='nonfoil'
        or re.findall(r'【(EN|JP)】',markers)!=['EN'] or re.findall(r'\[([^\]]+)\]',markers)!=['30A']):return None
    try: parsed=title_names(title,'EN')['name']
    except ValueError:return None
    if name_key(parsed)!=name_key(row['name']):return None
    ev=row.get('identityEvidence') or {};url=urlparse(str(ev.get('url') or ''))
    if (ev.get('title')!=title or ev.get('language')!='EN' or ev.get('kind') not in ('officialListing','officialDetail')
        or url.scheme!='https' or url.hostname!='www.hareruyamtg.com' or url.fragment
        or url.path!=f'/ja/purchase/detail/{row["productId"]}' or parse_qs(url.query).get('lang')!=['EN']):return None
    numbers=re.findall(r'\((\d+)\)',markers)
    if len(numbers)>1:return None
    explicit=number(numbers[0]) if numbers else ''
    stored=str(row.get('collectorNumber') or '').strip()
    if stored and (not explicit or number(stored)!=explicit):return None
    token=bool(re.search(r' token$',str(row['name']),re.I))
    retro=markers.count('■旧枠■')
    if token:
        if retro or not explicit or not stored:return None
        desc={'kind':'numberedToken','set':'t30a','collectorNumber':explicit}
    else:
        if retro!=1:return None
        desc={'kind':'explicitRetroFrame','set':'30a','collectorNumber':explicit}
    remaining=markers.replace('【EN】','').replace('[30A]','').replace('■旧枠■','')
    remaining=re.sub(r'\(\d+\)','',remaining)
    if not re.fullmatch(r'[\s/]*(?:(?:土地|策略|[白青黒赤緑金茶無分])[CRUMBLT]?)?[\s/]*',remaining):return None
    desc.update(nameKey=name_key(thirtieth_name_row(row)['name']),finish='nonfoil')
    return desc


def thirtieth_resolution_key(row):
    desc=thirtieth_descriptor(row)
    return '|'.join(('30A',desc['kind'],desc['nameKey'],desc['collectorNumber'])) if desc else None


def official_identity(card):
    result={k:copy.deepcopy(card.get(k)) for k in OFFICIAL_FIELDS}
    for k in ('promo_types','frame_effects','card_faces'):result[k]=result[k] or []
    return result


def unique_thirtieth_print(row,candidates):
    from build_hareruya_opportunities import name_key,number
    desc=thirtieth_descriptor(row)
    if not desc or candidates is None:return None
    same={}
    for c in candidates:
        if c.get('set')!=desc['set'] or c.get('lang')!='en' or name_key(c.get('name'))!=desc['nameKey']:continue
        sid=c.get('id')
        if not sid:return None
        if sid in same and official_identity(same[sid])!=official_identity(c):return None
        same[sid]=c
    matches=[]
    for c in same.values():
        if c.get('digital') is True or c.get('oversized') is True:continue
        # Unknown physical metadata competes before the final strict check.
        if c.get('finishes') and 'nonfoil' not in c['finishes']:continue
        if desc['collectorNumber'] and number(c.get('collector_number'))!=desc['collectorNumber']:continue
        if desc['kind']=='explicitRetroFrame' and c.get('frame')=='2015':continue
        matches.append(c)
    if len(matches)!=1:return None
    exact=matches[0]
    if (exact.get('digital') is not False or exact.get('oversized') is not False
        or exact.get('finishes')!=['nonfoil'] or exact.get('promo_types')
        or exact.get('frame_effects') or exact.get('border_color')!='black'
        or not re.fullmatch(r'\d+',str(exact.get('collector_number') or ''))):return None
    if desc['kind']=='explicitRetroFrame':
        if exact.get('frame')!='1997' or exact.get('layout')!='normal' or exact.get('set_name')!='30th Anniversary Edition':return None
    else:
        if (exact.get('frame')!='2015' or exact.get('layout')!='token'
            or not str(exact.get('type_line') or '').startswith('Token ')
            or exact.get('set_name')!='30th Anniversary Tokens'):return None
    return exact


def ck_thirtieth_matches(card,exact):
    from build_hareruya_opportunities import name_key,number
    if not exact or not card or not card.get('sku') or not card.get('name') or not card.get('ckName'):return False
    if (card.get('scryfallId')!=exact.get('id') or card.get('scryfallSet')!=exact.get('set')
        or number(card.get('collectorNumber'))!=number(exact.get('collector_number'))
        or card.get('foil') is not False or card.get('edition')!='Magic 30th Anniversary Edition'
        or name_key(card['name'])!=name_key(exact.get('name'))):return False
    if exact.get('set')=='30a' and exact.get('frame')=='1997':
        explicit=re.fullmatch(r'(?:(\d+) - )?Retro Frame - Not Tournament Legal',str(card.get('variation') or ''))
        return bool(explicit and (not explicit[1] or number(explicit[1])==number(exact['collector_number']))
                    and name_key(card['ckName'])==name_key(exact['name']))
    if exact.get('set')=='t30a' and exact.get('layout')=='token':
        variation=str(card.get('variation') or '')
        return (name_key(card['ckName'])==name_key(exact['name']+' Token') and
                (variation=='' or (re.fullmatch(r'\d+',variation) and number(variation)==number(exact['collector_number']))))
    return False


def resolve_thirtieth(row,resolutions,at):
    from build_hareruya_opportunities import fresh,iso_now,number
    desc=thirtieth_descriptor(row)
    if not desc:return None,'identityMismatch'
    entry=(resolutions or {}).get(thirtieth_resolution_key(row),{})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'),at or iso_now(),168):return None,'identityMissing'
    exact=unique_thirtieth_print(row,entry.get('cards'))
    if not exact:return None,'ambiguousPrint'
    return (exact['set'],number(exact['collector_number']),'nonfoil'),''


def thirtieth_pair_evidence(row,card,exact,candidates=None):
    from build_hareruya_opportunities import number
    unique=unique_thirtieth_print(row,candidates)
    if not unique or not exact or official_identity(unique)!=official_identity(exact) or not ck_thirtieth_matches(card,exact):return None
    return {'method':METHOD,'scryfallId':exact['id'],'set':exact['set'],
            'collectorNumber':number(exact['collector_number']),'finish':'nonfoil',
            'kind':thirtieth_descriptor(row)['kind'],'hareruya':thirtieth_source_identity(row),
            'ck':{k:card.get(k) for k in CK_FIELDS},'official':official_identity(exact)}


def revalidate_thirtieth_evidence(evidence,exact,candidates=None,row=None,card=None):
    if not isinstance(evidence,dict):return False
    source=row if row is not None else evidence.get('hareruya')
    ck=card if card is not None else evidence.get('ck')
    if not isinstance(source,dict) or not isinstance(ck,dict):return False
    return thirtieth_pair_evidence(source,ck,exact,candidates)==evidence

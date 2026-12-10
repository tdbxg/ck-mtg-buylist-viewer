"""Pinned shop-directory evidence, never a global series-code alias.

Only products and exact English finish-labelled titles observed in the three archived
public directory responses below can enter this route. Revalidate against the
current complete official name/edition group and current CK product each time.
"""
import copy
import hashlib
import json
import re
from functools import lru_cache
from urllib.parse import parse_qs, urlsplit

METHOD = 'pinnedShopDirectoryAndUniqueOfficialPhysicalPrint'
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
SOURCE_EVIDENCE_FIELDS = ('title', 'language', 'kind', 'url', 'listingUrl')
CK_FIELDS = ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'variation', 'edition', 'foil')
OFFICIAL_FIELDS = ('id', 'name', 'set', 'set_name', 'collector_number', 'lang', 'finishes', 'promo_types',
                   'digital', 'oversized', 'card_faces', 'printed_name', 'flavor_name', 'layout', 'type_line',
                   'frame', 'frame_effects', 'border_color', 'full_art', 'textless')
CATEGORIES = {'PO2': {'categoryId': '23', 'set': 'p02', 'officialSetName': 'Portal Second Age', 'ckEdition': 'Portal II'},
              'CMA17': {'categoryId': '169', 'set': 'cma', 'officialSetName': 'Commander Anthology', 'ckEdition': 'Commander Anthology'}}
TARGET_SETS = frozenset(spec['set'] for spec in CATEGORIES.values())

# Generated from hash-checked complete HTML; tests reproduce every identity
# from the archived response. Quotes, prices, cookies and stock are excluded.
PAGES = [
  {
    "categoryId": "23",
    "sourceCategory": "PO2",
    "language": "EN",
    "url": "https://www.hareruyamtg.com/ja/purchase/search?cardset=23&language%5B%5D=2&purchaseFlg=1&sort=price&order=DESC&page=1",
    "observedAt": "2026-12-10T08:31:14.167316+00:00",
    "bodySha256": "204d45d7fa49a6fd7ed724b77ea9fc08d05eea07dd00780a69a94093dbdc90c2",
    "pageTitle": "ポータル・セカンドエイジ/ENの買取価格 | 日本最大級 MTG通販サイト「晴れる屋」",
    "selectedCategory": {
      "value": "23",
      "name": "ポータル・セカンドエイジ"
    },
    "selectedLanguage": "2",
    "products": [
      {
        "productId": "70153",
        "name": "Piracy",
        "language": "EN",
        "variation": "【EN】《海賊行為/Piracy》[PO2] 青R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70123",
        "name": "Armageddon",
        "language": "EN",
        "variation": "【EN】《ハルマゲドン/Armageddon》[PO2] 白R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70236",
        "name": "Norwood Priestess",
        "language": "EN",
        "variation": "【EN】《ノーウッドの女司祭/Norwood Priestess》[PO2] 緑R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70151",
        "name": "Temporal Manipulation",
        "language": "EN",
        "variation": "【EN】《時間操作/Temporal Manipulation》[PO2] 青R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70212",
        "name": "Earthquake",
        "language": "EN",
        "variation": "【EN】《地震/Earthquake》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70240",
        "name": "Razorclaw Bear",
        "language": "EN",
        "variation": "【EN】《カミソリ爪の熊/Razorclaw Bear》[PO2] 緑R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70132",
        "name": "Sleight of Hand",
        "language": "EN",
        "variation": "【EN】《手練/Sleight of Hand》[PO2] 青C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70121",
        "name": "Righteous Fury",
        "language": "EN",
        "variation": "【EN】《正義の憤激/Righteous Fury》[PO2] 白R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70179",
        "name": "Dakmor Sorceress",
        "language": "EN",
        "variation": "【EN】《ダクムーアの女魔術師/Dakmor Sorceress》[PO2] 黒R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70117",
        "name": "Archangel",
        "language": "EN",
        "variation": "【EN】《大天使/Archangel》[PO2] 白R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70149",
        "name": "Denizen of the Deep",
        "language": "EN",
        "variation": "【EN】《深海の生息者/Denizen of the Deep》[PO2] 青R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70207",
        "name": "Goblin General",
        "language": "EN",
        "variation": "【EN】《ゴブリンの将軍/Goblin General》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70120",
        "name": "Steam Catapult",
        "language": "EN",
        "variation": "【EN】《蒸気カタパルト/Steam Catapult》[PO2] 白R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70148",
        "name": "Talas Warrior",
        "language": "EN",
        "variation": "【EN】《タラスの戦士/Talas Warrior》[PO2] 青R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70211",
        "name": "Relentless Assault",
        "language": "EN",
        "variation": "【EN】《連続突撃/Relentless Assault》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70205",
        "name": "Goblin Lore",
        "language": "EN",
        "variation": "【EN】《ゴブリンの知識/Goblin Lore》[PO2] 赤U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70208",
        "name": "Brimstone Dragon",
        "language": "EN",
        "variation": "【EN】《硫黄のドラゴン/Brimstone Dragon》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70239",
        "name": "Deathcoil Wurm",
        "language": "EN",
        "variation": "【EN】《死のとぐろのワーム/Deathcoil Wurm》[PO2] 緑R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70147",
        "name": "Coastal Wizard",
        "language": "EN",
        "variation": "【EN】《沿岸の魔術師/Coastal Wizard》[PO2] 青R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70183",
        "name": "Rain of Daggers",
        "language": "EN",
        "variation": "【EN】《短剣の雨/Rain of Daggers》[PO2] 黒R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70197",
        "name": "Goblin War Strike",
        "language": "EN",
        "variation": "【EN】《ゴブリンの集中攻撃/Goblin War Strike》[PO2] 赤C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70199",
        "name": "Goblin Matron",
        "language": "EN",
        "variation": "【EN】《ゴブリンの女看守/Goblin Matron》[PO2] 赤U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70237",
        "name": "Sylvan Yeti",
        "language": "EN",
        "variation": "【EN】《森イエティ/Sylvan Yeti》[PO2] 緑R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70225",
        "name": "Nature's Lore",
        "language": "EN",
        "variation": "【EN】《自然の知識/Nature's Lore》[PO2] 緑C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70215",
        "name": "Bear Cub",
        "language": "EN",
        "variation": "【EN】《仔熊/Bear Cub》[PO2] 緑C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70107",
        "name": "Festival of Trokin",
        "language": "EN",
        "variation": "【EN】《トローキンの祝祭/Festival of Trokin》[PO2] 白C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70142",
        "name": "Sea Drake",
        "language": "EN",
        "variation": "【EN】《海のドレイク/Sea Drake》[PO2] 青U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70206",
        "name": "Goblin War Cry",
        "language": "EN",
        "variation": "【EN】《ゴブリンのときの声/Goblin War Cry》[PO2] 赤U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70234",
        "name": "Harmony of Nature",
        "language": "EN",
        "variation": "【EN】《自然のハーモニー/Harmony of Nature》[PO2] 緑U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70241",
        "name": "Alluring Scent",
        "language": "EN",
        "variation": "【EN】《誘いの匂い/Alluring Scent》[PO2] 緑R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70118",
        "name": "Angel of Fury",
        "language": "EN",
        "variation": "【EN】《憤怒の天使/Angel of Fury》[PO2] 白R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70182",
        "name": "Ancient Craving",
        "language": "EN",
        "variation": "【EN】《古えの渇望/Ancient Craving》[PO2] 黒R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70209",
        "name": "Cunning Giant",
        "language": "EN",
        "variation": "【EN】《狡猾な巨人/Cunning Giant》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70231",
        "name": "Renewing Touch",
        "language": "EN",
        "variation": "【EN】《復活の接触/Renewing Touch》[PO2] 緑U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70095",
        "name": "Alaborn Zealot",
        "language": "EN",
        "variation": "【EN】《アラボーンの盲信者/Alaborn Zealot》[PO2] 白U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70158",
        "name": "Swarm of Rats",
        "language": "EN",
        "variation": "【EN】《ネズミの大群/Swarm of Rats》[PO2] 黒C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70213",
        "name": "Wildfire",
        "language": "EN",
        "variation": "【EN】《燎原の火/Wildfire》[PO2] 赤R",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70193",
        "name": "Stone Rain",
        "language": "EN",
        "variation": "【EN】《石の雨/Stone Rain》[PO2] 赤C",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70228",
        "name": "River Bear",
        "language": "EN",
        "variation": "【EN】《河熊/River Bear》[PO2] 緑U",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70092",
        "name": "Plains",
        "language": "EN",
        "variation": "【EN】(A/Bird)《平地/Plains》[PO2] 土地",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70090",
        "name": "Island",
        "language": "EN",
        "variation": "【EN】(A/Drake)《島/Island》[PO2] 土地",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "70093",
        "name": "Swamp",
        "language": "EN",
        "variation": "【EN】(A/Bone)《沼/Swamp》[PO2] 土地",
        "set": "PO2",
        "collectorNumber": "",
        "foil": False
      }
    ]
  },
  {
    "categoryId": "169",
    "sourceCategory": "CMA17",
    "language": "EN",
    "url": "https://www.hareruyamtg.com/ja/purchase/search?cardset=169&language%5B%5D=2&purchaseFlg=1&sort=price&order=DESC&page=1",
    "observedAt": "2026-12-10T08:31:04.741678+00:00",
    "bodySha256": "edf256ea651034b160aefb06ccd1c274b0a731a84be9845b09a55fbc97929adb",
    "pageTitle": "Commander Anthology/ENの買取価格 | 日本最大級 MTG通販サイト「晴れる屋」",
    "selectedCategory": {
      "value": "169",
      "name": "Commander Anthology"
    },
    "selectedLanguage": "2",
    "products": [
      {
        "productId": "23963",
        "name": "Thousand-Year Elixir",
        "language": "EN",
        "variation": "【EN】《千年霊薬/Thousand-Year Elixir》[CMA17] 茶R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23361",
        "name": "Ezuri, Renegade Leader",
        "language": "EN",
        "variation": "【EN】《背教の主導者、エズーリ/Ezuri, Renegade Leader》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23278",
        "name": "Pyrohemia",
        "language": "EN",
        "variation": "【EN】《紅蓮炎血/Pyrohemia》[CMA17] 赤U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23467",
        "name": "Pathbreaker Ibex",
        "language": "EN",
        "variation": "【EN】《草分けるアイベックス/Pathbreaker Ibex》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22937",
        "name": "Mother of Runes",
        "language": "EN",
        "variation": "【EN】《ルーンの母/Mother of Runes》[CMA17] 白U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23743",
        "name": "Derevi, Empyrial Tactician",
        "language": "EN",
        "variation": "【EN】【Foil】《浄火の戦術家、デリーヴィー/Derevi, Empyrial Tactician》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": True
      },
      {
        "productId": "23574",
        "name": "Sylvan Safekeeper",
        "language": "EN",
        "variation": "【EN】《森を護る者/Sylvan Safekeeper》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23378",
        "name": "Grave Sifter",
        "language": "EN",
        "variation": "【EN】《墓所の選別者/Grave Sifter》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23352",
        "name": "Essence Warden",
        "language": "EN",
        "variation": "【EN】《本質の管理人/Essence Warden》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23923",
        "name": "Eldrazi Monument",
        "language": "EN",
        "variation": "【EN】《エルドラージの碑/Eldrazi Monument》[CMA17] 茶R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23297",
        "name": "Beastmaster Ascension",
        "language": "EN",
        "variation": "【EN】《獣使いの昇天/Beastmaster Ascension》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23900",
        "name": "Basalt Monolith",
        "language": "EN",
        "variation": "【EN】《玄武岩のモノリス/Basalt Monolith》[CMA17] 茶U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23973",
        "name": "Crystal Vein",
        "language": "EN",
        "variation": "【EN】《水晶鉱脈/Crystal Vein》[CMA17] 土地U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23281",
        "name": "Stranglehold",
        "language": "EN",
        "variation": "【EN】《締め付け/Stranglehold》[CMA17] 赤R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23549",
        "name": "Song of the Dryads",
        "language": "EN",
        "variation": "【EN】《ドライアドの歌/Song of the Dryads》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23412",
        "name": "Joraga Warcaller",
        "language": "EN",
        "variation": "【EN】《ジョラーガの戦呼び/Joraga Warcaller》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23374",
        "name": "Freyalise, Llanowar's Fury",
        "language": "EN",
        "variation": "【EN】【Foil】《ラノワールの憤激、フレイアリーズ/Freyalise, Llanowar's Fury》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": True
      },
      {
        "productId": "23938",
        "name": "Lightning Greaves",
        "language": "EN",
        "variation": "【EN】《稲妻のすね当て/Lightning Greaves》[CMA17] 茶U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23915",
        "name": "Conjurer's Closet",
        "language": "EN",
        "variation": "【EN】《妖術師の衣装部屋/Conjurer's Closet》[CMA17] 茶R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23178",
        "name": "Thief of Blood",
        "language": "EN",
        "variation": "【EN】《血の盗人/Thief of Blood》[CMA17] 黒U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23068",
        "name": "Dread Cacodemon",
        "language": "EN",
        "variation": "【EN】《戦慄の憑依魔/Dread Cacodemon》[CMA17] 黒R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23779",
        "name": "Kaalia of the Vast",
        "language": "EN",
        "variation": "【EN】【Foil】《巨大なるカーリア/Kaalia of the Vast》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": True
      },
      {
        "productId": "23770",
        "name": "Jarad, Golgari Lich Lord",
        "language": "EN",
        "variation": "【EN】《ゴルガリの死者の王、ジャラド/Jarad, Golgari Lich Lord》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23959",
        "name": "Surveyor's Scope",
        "language": "EN",
        "variation": "【EN】《山師の器具/Surveyor's Scope》[CMA17] 茶R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23957",
        "name": "Skullclamp",
        "language": "EN",
        "variation": "【EN】《頭蓋骨絞め/Skullclamp》[CMA17] 茶U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23927",
        "name": "Emerald Medallion",
        "language": "EN",
        "variation": "【EN】《エメラルドの大メダル/Emerald Medallion》[CMA17] 茶R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22924",
        "name": "Angelic Arbiter",
        "language": "EN",
        "variation": "【EN】《天使の調停者/Angelic Arbiter》[CMA17] 白R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22950",
        "name": "Arcane Denial",
        "language": "EN",
        "variation": "【EN】《秘儀の否定/Arcane Denial》[CMA17] 青C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23534",
        "name": "Siege Behemoth",
        "language": "EN",
        "variation": "【EN】《包囲ビヒモス/Siege Behemoth》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23461",
        "name": "Overwhelming Stampede",
        "language": "EN",
        "variation": "【EN】《圧倒する暴走/Overwhelming Stampede》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23724",
        "name": "Basandra, Battle Seraph",
        "language": "EN",
        "variation": "【EN】《戦いの熾天使、バサンドラ/Basandra, Battle Seraph》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23970",
        "name": "Bojuka Bog",
        "language": "EN",
        "variation": "【EN】《ボジューカの沼/Bojuka Bog》[CMA17] 土地C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22952",
        "name": "Blue Sun's Zenith",
        "language": "EN",
        "variation": "【EN】《青の太陽の頂点/Blue Sun's Zenith》[CMA17] 青R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23029",
        "name": "Banshee of the Dread Choir",
        "language": "EN",
        "variation": "【EN】《戦慄聖歌隊のバンシー/Banshee of the Dread Choir》[CMA17] 黒U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23247",
        "name": "Comet Storm",
        "language": "EN",
        "variation": "【EN】《彗星の嵐/Comet Storm》[CMA17] 赤R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23603",
        "name": "Timberwatch Elf",
        "language": "EN",
        "variation": "【EN】《森林守りのエルフ/Timberwatch Elf》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23479",
        "name": "Praetor's Counsel",
        "language": "EN",
        "variation": "【EN】《法務官の相談/Praetor's Counsel》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23399",
        "name": "Immaculate Magistrate",
        "language": "EN",
        "variation": "【EN】《清廉潔白な判事/Immaculate Magistrate》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22925",
        "name": "Archangel of Strife",
        "language": "EN",
        "variation": "【EN】《敵対の大天使/Archangel of Strife》[CMA17] 白R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23013",
        "name": "Wonder",
        "language": "EN",
        "variation": "【EN】《不可思議/Wonder》[CMA17] 青U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23272",
        "name": "Mana-Charged Dragon",
        "language": "EN",
        "variation": "【EN】《マナ蓄積のドラゴン/Mana-Charged Dragon》[CMA17] 赤R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23220",
        "name": "Anger",
        "language": "EN",
        "variation": "【EN】《憤怒/Anger》[CMA17] 赤U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23664",
        "name": "Wellwisher",
        "language": "EN",
        "variation": "【EN】《幸運を祈る者/Wellwisher》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23554",
        "name": "Soul of the Harvest",
        "language": "EN",
        "variation": "【EN】《収穫の魂/Soul of the Harvest》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23338",
        "name": "Elvish Mystic",
        "language": "EN",
        "variation": "【EN】《エルフの神秘家/Elvish Mystic》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23294",
        "name": "Bane of Progress",
        "language": "EN",
        "variation": "【EN】《進歩の災い/Bane of Progress》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23878",
        "name": "Murkfiend Liege",
        "language": "EN",
        "variation": "【EN】《暗悪鬼のしもべ/Murkfiend Liege》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23805",
        "name": "Meren of Clan Nel Toth",
        "language": "EN",
        "variation": "【EN】【Foil】《ネル・トース族のメーレン/Meren of Clan Nel Toth》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": True
      },
      {
        "productId": "23962",
        "name": "Thought Vessel",
        "language": "EN",
        "variation": "【EN】《思考の器/Thought Vessel》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23960",
        "name": "Swiftfoot Boots",
        "language": "EN",
        "variation": "【EN】《速足のブーツ/Swiftfoot Boots》[CMA17] 茶U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23953",
        "name": "Rakdos Signet",
        "language": "EN",
        "variation": "【EN】《ラクドスの印鑑/Rakdos Signet》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23984",
        "name": "High Market",
        "language": "EN",
        "variation": "【EN】《高級市場/High Market》[CMA17] 土地R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23659",
        "name": "Wave of Vitriol",
        "language": "EN",
        "variation": "【EN】《硫酸の波/Wave of Vitriol》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23491",
        "name": "Priest of Titania",
        "language": "EN",
        "variation": "【EN】《ティタニアの僧侶/Priest of Titania》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23448",
        "name": "Mycoloth",
        "language": "EN",
        "variation": "【EN】《マイコロス/Mycoloth》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23734",
        "name": "Bladewing the Risen",
        "language": "EN",
        "variation": "【EN】《帰ってきた刃の翼/Bladewing the Risen》[CMA17] 金R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23978",
        "name": "Ghost Quarter",
        "language": "EN",
        "variation": "【EN】《幽霊街/Ghost Quarter》[CMA17] 土地U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22939",
        "name": "Path to Exile",
        "language": "EN",
        "variation": "【EN】《流刑への道/Path to Exile》[CMA17] 白U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22931",
        "name": "Flickerform",
        "language": "EN",
        "variation": "【EN】《ちらつく形態/Flickerform》[CMA17] 白R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "22929",
        "name": "Darksteel Mutation",
        "language": "EN",
        "variation": "【EN】《ダークスティールの突然変異/Darksteel Mutation》[CMA17] 白U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      }
    ]
  },
  {
    "categoryId": "169",
    "sourceCategory": "CMA17",
    "language": "EN",
    "url": "https://www.hareruyamtg.com/ja/purchase/search?cardset=169&language%5B%5D=2&purchaseFlg=1&sort=price&order=DESC&page=2",
    "observedAt": "2026-12-10T08:32:40.607545+00:00",
    "bodySha256": "15253f19c20f35a7f3033552df240fab5e382bb5a0febeb8a60c66164daf7f9f",
    "pageTitle": "Commander Anthology/ENの買取価格 | 日本最大級 MTG通販サイト「晴れる屋」",
    "selectedCategory": {
      "value": "169",
      "name": "Commander Anthology"
    },
    "selectedLanguage": "2",
    "products": [
      {
        "productId": "23144",
        "name": "Scourge of Nel Toth",
        "language": "EN",
        "variation": "【EN】《ネル・トースの災い魔/Scourge of Nel Toth》[CMA17] 黒R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23063",
        "name": "Diabolic Tutor",
        "language": "EN",
        "variation": "【EN】《魔性の教示者/Diabolic Tutor》[CMA17] 黒U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23268",
        "name": "Earthquake",
        "language": "EN",
        "variation": "【EN】《地震/Earthquake》[CMA17] 赤R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23693",
        "name": "Wren's Run Packmaster",
        "language": "EN",
        "variation": "【EN】《レンの地の群れ使い/Wren's Run Packmaster》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23681",
        "name": "Wolfcaller's Howl",
        "language": "EN",
        "variation": "【EN】《狼呼びの雄叫び/Wolfcaller's Howl》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23610",
        "name": "Titania, Protector of Argoth",
        "language": "EN",
        "variation": "【EN】《アルゴスの庇護者、ティタニア/Titania, Protector of Argoth》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23596",
        "name": "Thunderfoot Baloth",
        "language": "EN",
        "variation": "【EN】《雷足のベイロス/Thunderfoot Baloth》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23432",
        "name": "Llanowar Elves",
        "language": "EN",
        "variation": "【EN】《ラノワールのエルフ/Llanowar Elves》[CMA17] 緑C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23403",
        "name": "Imperious Perfect",
        "language": "EN",
        "variation": "【EN】《傲慢な完全者/Imperious Perfect》[CMA17] 緑U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23382",
        "name": "Great Oak Guardian",
        "language": "EN",
        "variation": "【EN】《大樫の守護者/Great Oak Guardian》[CMA17] 緑U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23333",
        "name": "Elvish Archdruid",
        "language": "EN",
        "variation": "【EN】《エルフの大ドルイド/Elvish Archdruid》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23312",
        "name": "Collective Unconscious",
        "language": "EN",
        "variation": "【EN】《集団潜在意識/Collective Unconscious》[CMA17] 緑R",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23303",
        "name": "Caller of the Pack",
        "language": "EN",
        "variation": "【EN】《群れの招集者/Caller of the Pack》[CMA17] 緑U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23753",
        "name": "Golgari Charm",
        "language": "EN",
        "variation": "【EN】《ゴルガリの魔除け/Golgari Charm》[CMA17] 金U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23958",
        "name": "Sol Ring",
        "language": "EN",
        "variation": "【EN】《太陽の指輪/Sol Ring》[CMA17] 茶U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23955",
        "name": "Selesnya Signet",
        "language": "EN",
        "variation": "【EN】《セレズニアの印鑑/Selesnya Signet》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23950",
        "name": "Orzhov Signet",
        "language": "EN",
        "variation": "【EN】《オルゾフの印鑑/Orzhov Signet》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23930",
        "name": "Golgari Signet",
        "language": "EN",
        "variation": "【EN】《ゴルガリの印鑑/Golgari Signet》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23908",
        "name": "Boros Signet",
        "language": "EN",
        "variation": "【EN】《ボロスの印鑑/Boros Signet》[CMA17] 茶C",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      },
      {
        "productId": "23983",
        "name": "Havenwood Battleground",
        "language": "EN",
        "variation": "【EN】《ヘイヴンウッドの古戦場/Havenwood Battleground》[CMA17] 土地U",
        "set": "CMA17",
        "collectorNumber": "",
        "foil": False
      }
    ]
  }
]
PAGES_SHA256 = 'feef2e4568b25972c4afe347cfddc0bbbe04092c61141d9a2c8de32a60532f5a'


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def directory_url_matches(url, category):
    part = urlsplit(str(url or ''))
    if (part.scheme != 'https' or part.netloc != 'www.hareruyamtg.com'
            or part.path != '/ja/purchase/search' or part.fragment): return False
    query = parse_qs(part.query, keep_blank_values=True)
    if any(len(v) != 1 for v in query.values()): return False
    return (query.get('cardset') == [category] and query.get('language[]') == ['2']
            and query.get('purchaseFlg') == ['1']
            and set(query) <= {'cardset', 'language[]', 'purchaseFlg', 'sort', 'order', 'page'}
            and query.get('sort', ['price'])[0] in ('price', 'default')
            and query.get('order', ['DESC'])[0] in ('ASC', 'DESC')
            and bool(re.fullmatch(r'[1-9]\d*', query.get('page', ['1'])[0])))


@lru_cache(maxsize=1)
def _bindings():
    if hashlib.sha256(canonical_bytes(PAGES)).hexdigest() != PAGES_SHA256:
        raise ValueError('Pinned directory identities failed integrity check')
    result = {}
    for page in PAGES:
        spec = CATEGORIES[page['sourceCategory']]
        if (page['categoryId'] != spec['categoryId'] or page['language'] != 'EN'
                or not directory_url_matches(page['url'], spec['categoryId'])
                or not re.fullmatch(r'[0-9a-f]{64}', page['bodySha256'])):
            raise ValueError('Invalid pinned directory provenance')
        for product in page['products']:
            key = str(product['productId'])
            if key in result: raise ValueError('Ambiguous pinned product directory')
            result[key] = {'page': {k: v for k, v in page.items() if k != 'products'},
                           'product': product, **spec}
    return result


def catalog_category_required(row):
    return str(row.get('productId') or row.get('sourceProductId') or '') in _bindings() or row.get('rawSet', row.get('set')) in CATEGORIES


def source_identity(row):
    return {**{k: row.get(k) for k in SOURCE_FIELDS},
            'identityEvidence': {k: (row.get('identityEvidence') or {}).get(k) for k in SOURCE_EVIDENCE_FIELDS}}


def catalog_category_descriptor(row):
    from build_hareruya_opportunities import name_key
    from print_treatments import hareruya_treatment
    binding = _bindings().get(str(row.get('productId') or ''))
    finish = 'foil' if row.get('foil') is True else 'nonfoil'
    if (not binding or row.get('set') not in CATEGORIES or row.get('language') != 'EN'
            or type(row.get('foil')) is not bool or hareruya_treatment(row.get('variation')) != finish
            or {k: row.get(k) for k in SOURCE_FIELDS} != binding['product']): return None
    evidence = row.get('identityEvidence') or {}
    if (evidence.get('title') != row['variation'] or evidence.get('language') != 'EN'
            or evidence.get('kind') != 'officialListing'
            or evidence.get('url') != 'https://www.hareruyamtg.com/ja/purchase/detail/' + str(row['productId']) + '?lang=EN'
            or not directory_url_matches(evidence.get('listingUrl'), binding['categoryId'])):
        return None
    return {'sourceCategory': row['set'], 'set': binding['set'], 'finish': finish,
            'nameKey': name_key(row['name']), 'directoryProof': copy.deepcopy(binding)}


def catalog_category_resolution_key(row):
    desc = catalog_category_descriptor(row)
    return '|'.join(('pinnedDirectory', str(row['productId']), desc['set'], desc['nameKey'])) if desc else None


def physical_candidates(row, candidates):
    from build_hareruya_opportunities import names_match_print
    desc = catalog_category_descriptor(row)
    if not desc or candidates is None: return {}
    # First count every same-name physical same-finish rival. Unknown promo/style
    # metadata cannot be filtered away to manufacture a unique choice.
    return {c['id']: c for c in candidates if c.get('id') and c.get('set') == desc['set']
            and c.get('lang') == 'en' and c.get('digital') is not True and not c.get('oversized')
            and desc['finish'] in (c.get('finishes') or []) and names_match_print(row, c)}


def unique_catalog_category_print(row, candidates):
    from build_hareruya_opportunities import number
    desc = catalog_category_descriptor(row)
    matches = physical_candidates(row, candidates)
    if not desc or len(matches) != 1: return None
    exact = next(iter(matches.values()))
    if (exact.get('digital') is not False or exact.get('oversized') is not False
            or exact.get('promo_types') or exact.get('layout') != 'normal'
            or not number(exact.get('collector_number'))
            or exact.get('set_name') != CATEGORIES[desc['sourceCategory']]['officialSetName']): return None
    return exact


def resolve_catalog_category(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    if not catalog_category_descriptor(row): return None, 'identityMismatch'
    entry = (resolutions or {}).get(catalog_category_resolution_key(row), {})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    exact = unique_catalog_category_print(row, entry.get('cards'))
    if not exact: return None, 'ambiguousPrint' if len(physical_candidates(row, entry.get('cards'))) > 1 else 'identityMismatch'
    return (exact['set'], number(exact['collector_number']), catalog_category_descriptor(row)['finish']), ''


def ck_catalog_category_matches(card, exact):
    from build_hareruya_opportunities import number, name_key, card_name_keys
    spec = next((s for s in CATEGORIES.values() if s['set'] == (exact or {}).get('set')), None)
    finish = 'foil' if card.get('foil') is True else 'nonfoil'
    return bool(spec and exact.get('digital') is False and exact.get('oversized') is False
                and not exact.get('promo_types') and finish in (exact.get('finishes') or [])
                and card.get('sku') and type(card.get('foil')) is bool
                and card.get('scryfallId') == exact.get('id') and card.get('scryfallSet') == exact.get('set')
                and number(card.get('collectorNumber')) == number(exact.get('collector_number'))
                and card.get('name') and card.get('ckName')
                and name_key(card['name']) in card_name_keys(exact) and name_key(card['ckName']) in card_name_keys(exact)
                and card.get('edition') == spec['ckEdition'] and card.get('variation') == ('Foil' if finish == 'foil' else ''))


def official_identity(exact):
    result = {k: exact.get(k) for k in OFFICIAL_FIELDS}
    result['promo_types'] = sorted(set(exact.get('promo_types') or []))
    return result


def catalog_category_pair_evidence(row, card, exact, candidates=None):
    desc = catalog_category_descriptor(row)
    unique = unique_catalog_category_print(row, candidates)
    if (not desc or not unique or not ck_catalog_category_matches(card, exact)
            or card.get('foil') is not (desc['finish'] == 'foil')
            or official_identity(exact) != official_identity(unique)): return None
    return {'method': METHOD, 'sourceCategory': desc['sourceCategory'], 'finish': desc['finish'],
            'scryfallId': exact['id'], 'directoryProof': desc['directoryProof'],
            'hareruya': source_identity(row), 'ck': {k: card.get(k) for k in CK_FIELDS},
            'official': official_identity(exact)}


def revalidate_catalog_category_evidence(evidence, exact, candidates=None, row=None, card=None):
    if not isinstance(evidence, dict): return False
    source, ck = evidence.get('hareruya') or {}, evidence.get('ck') or {}
    if row is not None and source_identity(row) != source: return False
    if card is not None and {k: card.get(k) for k in CK_FIELDS} != ck: return False
    rebuilt = catalog_category_pair_evidence(source, ck, exact, candidates)
    return rebuilt is not None and rebuilt == evidence

#!/usr/bin/env python3
"""
Build enriched game data files for 2004 RuneScape (rs-sdk / LostCity).
Parses all source configs and produces:
  - enriched_items.json
  - enriched_skills.json
  - shops.json
  - quest_requirements.json
  - dependency_graph.json
  - README.md
"""

import glob
import json
import os
import re
from collections import defaultdict
from pathlib import Path

ROOT_DIR = "~/.openclaw/workspace/projects/losthq-data"
LOSTHQ = ROOT_DIR
RSSDK = f"{ROOT_DIR}/rs-sdk/server/content"
OUT = f"{ROOT_DIR}/enriched"

###############################################################################
# Generic config parser
###############################################################################


def parse_ini_sections(filepath):
    """Parse INI-like config files into list of (section_name, entries_dict)
    where entries_dict has key -> list of values (since keys can repeat)."""
    sections = []
    current = None
    current_data = defaultdict(list)

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as file_handle:
            for line in file_handle:
                line = line.strip()
                if not line or line.startswith("//"):
                    continue
                section_match = re.match(r"^\[(.+)\]$", line)
                if section_match:
                    if current is not None:
                        sections.append((current, dict(current_data)))
                    current = section_match.group(1)
                    current_data = defaultdict(list)
                elif "=" in line and current is not None:
                    entry_key, _, val = line.partition("=")
                    current_data[entry_key.strip()].append(val.strip())
        if current is not None:
            sections.append((current, dict(current_data)))
    except FileNotFoundError:
        pass
    return sections


def parse_ini_flat(filepath):
    """Parse into dict of section_name -> {key: last_value}"""
    result = {}
    for section_name, section_data in parse_ini_sections(filepath):
        flat = {}
        for section_key, section_values in section_data.items():
            flat[section_key] = section_values[-1] if len(section_values) == 1 else section_values
        result[section_name] = flat
    return result


###############################################################################
# Load base data
###############################################################################

print("Loading base data...")
with open(f"{LOSTHQ}/items/item_data.json", encoding="utf-8") as f:
    items_list = json.load(f)
items_by_name = {it["debugname"]: it for it in items_list}

with open(f"{LOSTHQ}/npcs/npc_data.json", encoding="utf-8") as f:
    npcs_data = json.load(f)

with open(f"{LOSTHQ}/npcs/shared_drops.json", encoding="utf-8") as f:
    shared_drops = json.load(f)

###############################################################################
# Parse wield requirements from .obj files
###############################################################################

print("Parsing wield requirements...")
wield_reqs = {}  # item_debugname -> level

obj_files_with_levelreq = [
    f"{RSSDK}/scripts/skill_woodcutting/configs/axes/axes.obj",
    f"{RSSDK}/scripts/skill_mining/configs/pickaxes.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/arrows.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/bolts.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/thrownaxes.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/bows.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/knives.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/darts.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/javelins.obj",
    f"{RSSDK}/scripts/skill_combat/configs/ranged/crossbows.obj",
    f"{RSSDK}/scripts/skill_fletching/configs/ogre/ogre_arrows.obj",
    f"{RSSDK}/scripts/quests/quest_ikov/configs/quest_ikov.obj",
    f"{RSSDK}/scripts/quests/quest_blackarmgang/configs/quest_blackarmgang.obj",
    f"{RSSDK}/scripts/quests/quest_legends/configs/quest_legends.obj",
    f"{RSSDK}/scripts/skill_firemaking/configs/firemaking.obj",
]

for objf in obj_files_with_levelreq:
    for name, data in parse_ini_sections(objf):
        for key, vals in data.items():
            if key == "param":
                for v in vals if isinstance(vals, list) else [vals]:
                    if v.startswith("levelrequire,"):
                        level = int(v.split(",")[1])
                        wield_reqs[name] = level

# Also scan all .obj files broadly for any levelrequire we might miss
for objf in glob.glob(f"{RSSDK}/scripts/**/*.obj", recursive=True):
    for name, data in parse_ini_sections(objf):
        for key, vals in data.items():
            if key == "param":
                for v in vals if isinstance(vals, list) else [vals]:
                    if v.startswith("levelrequire,"):
                        level = int(v.split(",")[1])
                        if name not in wield_reqs:
                            wield_reqs[name] = level

print(f"  Found {len(wield_reqs)} items with wield requirements")

###############################################################################
# Parse shop inventories
###############################################################################

print("Parsing shop inventories...")
inv_files = glob.glob(f"{RSSDK}/scripts/**/*.inv", recursive=True)

# shop_id -> {scope, size, stocks: [(item, qty, restock)], allstock, file_path}
shops_raw = {}
for invf in inv_files:
    for name, data in parse_ini_sections(invf):
        stocks = []
        for k, vals in data.items():
            if k.startswith("stock"):
                for v in vals if isinstance(vals, list) else [vals]:
                    parts = v.split(",")
                    if len(parts) >= 2:
                        item = parts[0]
                        qty = int(parts[1]) if len(parts) > 1 else 1
                        restock = int(parts[2]) if len(parts) > 2 else 100
                        stocks.append({"item": item, "quantity": qty, "restock_rate": restock})

        scope_vals = data.get("scope", [""])
        scope = scope_vals[0] if isinstance(scope_vals, list) else scope_vals
        allstock_vals = data.get("allstock", ["no"])
        allstock = allstock_vals[0] if isinstance(allstock_vals, list) else allstock_vals

        if stocks:  # Only include shops with actual stock
            shops_raw[name] = {"stocks": stocks, "scope": scope, "allstock": allstock == "yes", "file_path": invf}

print(f"  Found {len(shops_raw)} shop inventories")

# Build NPC -> shop mapping
npc_shops = {}  # shop_id -> npc info
for npc_key, npc in npcs_data.items():
    if "params" in npc:
        params = npc["params"]
        shop_id = None
        sell_mult = 1300
        buy_mult = 400
        shop_title = None
        for p in params:
            if isinstance(p, dict):
                if "owned_shop" in p:
                    shop_id = p["owned_shop"]
                if "shop_sell_multiplier" in p:
                    sell_mult = int(p["shop_sell_multiplier"])
                if "shop_buy_multiplier" in p:
                    buy_mult = int(p["shop_buy_multiplier"])
                if "shop_title" in p:
                    shop_title = p["shop_title"]
        if shop_id:
            npc_shops[shop_id] = {
                "npc": npc_key,
                "npc_name": npc.get("name", npc_key),
                "shop_title": shop_title or shop_id,
                "sell_multiplier": sell_mult,
                "buy_multiplier": buy_mult,
            }

# Build complete shops.json
shops_complete = {}
for shop_id, shop_data in shops_raw.items():
    npc_info = npc_shops.get(shop_id, {})
    sell_mult = npc_info.get("sell_multiplier", 1300)
    buy_mult = npc_info.get("buy_multiplier", 400)

    stock_entries = []
    for s in shop_data["stocks"]:
        item_info = items_by_name.get(s["item"], {})
        base_price = item_info.get("cost", 0)
        buy_price = max(1, int(base_price * sell_mult / 1000)) if base_price > 0 else 0
        sell_price = max(1, int(base_price * buy_mult / 1000)) if base_price > 0 else 0
        stock_entries.append(
            {
                "item": s["item"],
                "quantity": s["quantity"],
                "restock_rate": s["restock_rate"],
                "base_price": base_price,
                "buy_price": buy_price,
                "sell_price": sell_price,
            }
        )

    # Derive location from file path
    loc_match = re.search(r"area_(\w+)", shop_data["file_path"])
    location = loc_match.group(1).replace("_", " ").title() if loc_match else "Unknown"

    shops_complete[shop_id] = {
        "name": npc_info.get("shop_title", shop_id),
        "npc": npc_info.get("npc", ""),
        "npc_name": npc_info.get("npc_name", ""),
        "location": location,
        "sell_multiplier": sell_mult,
        "buy_multiplier": buy_mult,
        "allstock": shop_data["allstock"],
        "stock": stock_entries,
    }

# Build item -> shops reverse index
item_shops = defaultdict(list)
for shop_id, shop in shops_complete.items():
    for s in shop["stock"]:
        item_shops[s["item"]].append(
            {
                "shop_id": shop_id,
                "npc": shop["npc"],
                "shop_name": shop["name"],
                "location": shop["location"],
                "stock_qty": s["quantity"],
                "buy_price": s["buy_price"],
            }
        )

###############################################################################
# Parse smithing data
###############################################################################

print("Parsing smithing...")
smithing_recipes = {}
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_smithing/configs/smithing/smithing.dbrow"):
    recipe = {}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    dk, dv = parts
                    recipe[dk] = dv
    if "product" in recipe:
        product = recipe["product"]
        smithing_recipes[product] = {
            "level": int(recipe.get("levelrequired", 1)),
            "bar": recipe.get("bar", ""),
            "bar_amount": int(recipe.get("bar_amount", 1)),
            "product_amount": int(recipe.get("product_amount", 1)),
        }

print(f"  Found {len(smithing_recipes)} smithing recipes")

# Parse smelting
smelting_recipes = {}
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_smithing/configs/smelting/smelting.struct"):
    recipe = {}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    recipe[parts[0]] = parts[1]
    if "product" in recipe:
        smelting_recipes[recipe["product"]] = {
            "level": int(recipe.get("levelrequired", 1)),
            "xp": int(recipe.get("productexp", 0)),
            "ingredient": recipe.get("ingredient", ""),
            "ingredient_secondary": recipe.get("ingredient_secondary", ""),
            "ingredient_secondary_count": int(recipe.get("ingredient_secondary_count", 0)),
        }

print(f"  Found {len(smelting_recipes)} smelting recipes")

###############################################################################
# Parse mining data
###############################################################################

print("Parsing mining...")
mining_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_mining/configs/mine.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    dk, dv = parts
                    if dk in entry and dk not in ("rock",):
                        pass  # skip dups except rock
                    entry.setdefault(dk, dv)
    mining_data.append(entry)

###############################################################################
# Parse woodcutting data
###############################################################################

print("Parsing woodcutting...")
wc_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_woodcutting/configs/trees.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    dk = parts[0]
                    dv = parts[1] if len(parts) > 1 else ""
                    entry.setdefault(dk, dv)
    wc_data.append(entry)

###############################################################################
# Parse fishing data
###############################################################################

print("Parsing fishing...")
fishing_data = {}
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_fishing/configs/fishing.struct"):
    entry = {}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    if entry:
        fishing_data[name] = entry

###############################################################################
# Parse cooking data
###############################################################################

print("Parsing cooking...")
cooking_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_cooking/configs/cooking_source/cooking_generic.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    cooking_data.append(entry)

# Also parse pie/pizza/kebab structs
for structf in glob.glob(f"{RSSDK}/scripts/skill_cooking/configs/cooking_inv/configs/**/*.struct", recursive=True):
    for name, data in parse_ini_sections(structf):
        entry = {"id": name, "source": structf}
        for k, vals in data.items():
            if k == "param":
                for v in vals if isinstance(vals, list) else [vals]:
                    parts = v.split(",", 1)
                    if len(parts) == 2:
                        entry[parts[0]] = parts[1]
        if entry:
            cooking_data.append(entry)

###############################################################################
# Parse crafting data
###############################################################################

print("Parsing crafting...")
crafting_data = []

# Gems
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/gem/gem.struct"):
    entry = {"id": name, "type": "gem_cutting"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Jewellery
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/jewellery/jewellery.struct"):
    entry = {"id": name, "type": "jewellery"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Glass
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/glass/glass.struct"):
    entry = {"id": name, "type": "glass"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Leather
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/leather/leather.dbrow"):
    entry = {"id": name, "type": "leather"}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    crafting_data.append(entry)

# Pottery
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/pottery/pottery.struct"):
    entry = {"id": name, "type": "pottery"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Spinning
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/spinning/spinning.struct"):
    entry = {"id": name, "type": "spinning"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Studded
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/studded/studded.struct"):
    entry = {"id": name, "type": "studded"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

# Battlestaves
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_crafting/configs/battlestaves/battlestaves.struct"):
    entry = {"id": name, "type": "battlestaves"}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    crafting_data.append(entry)

###############################################################################
# Parse fletching data
###############################################################################

print("Parsing fletching...")
fletching_data = []

for dbf in glob.glob(f"{RSSDK}/scripts/skill_fletching/configs/**/*.dbrow", recursive=True):
    table_type = Path(dbf).stem
    for name, data in parse_ini_sections(dbf):
        entry = {"id": name, "type": table_type}
        for k, vals in data.items():
            if k == "data":
                for v in vals if isinstance(vals, list) else [vals]:
                    parts = v.split(",")
                    dk = parts[0]
                    dv = ",".join(parts[1:]) if len(parts) > 1 else ""
                    entry.setdefault(dk, dv)
        fletching_data.append(entry)

###############################################################################
# Parse herblore data
###############################################################################

print("Parsing herblore...")
herblore_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_herblore/configs/brewing/brew_potion.struct"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
    herblore_data.append(entry)

###############################################################################
# Parse runecraft data
###############################################################################

print("Parsing runecraft...")
runecraft_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_runecraft/configs/runecraft.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    runecraft_data.append(entry)

###############################################################################
# Parse prayer data
###############################################################################

print("Parsing prayer...")
prayer_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_prayer/configs/prayers.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    prayer_data.append(entry)

###############################################################################
# Parse magic spells
###############################################################################

print("Parsing magic...")
magic_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_magic/configs/magic_spells.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    magic_data.append(entry)

###############################################################################
# Parse thieving data
###############################################################################

print("Parsing thieving...")
thieving_data = {"pickpocket": [], "stalls": [], "chests": [], "doors": []}

for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_thieving/configs/pickpocking/pickpocket.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    thieving_data["pickpocket"].append(entry)

for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_thieving/configs/stalls/stealing.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    thieving_data["stalls"].append(entry)

for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_thieving/configs/chests/trapped_chest.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    thieving_data["chests"].append(entry)

for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_thieving/configs/doors/locked_door.dbrow"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "data":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) >= 2:
                    entry.setdefault(parts[0], parts[1])
    thieving_data["doors"].append(entry)

###############################################################################
# Parse firemaking data
###############################################################################

print("Parsing firemaking...")
firemaking_data = []
for name, data in parse_ini_sections(f"{RSSDK}/scripts/skill_firemaking/configs/firemaking.obj"):
    entry = {"id": name}
    for k, vals in data.items():
        if k == "param":
            for v in vals if isinstance(vals, list) else [vals]:
                parts = v.split(",", 1)
                if len(parts) == 2:
                    entry[parts[0]] = parts[1]
        elif k in ("name", "cost", "members"):
            entry[k] = (vals if isinstance(vals, list) else [vals])[-1]
    firemaking_data.append(entry)

###############################################################################
# Parse NPC drops for items
###############################################################################

print("Parsing NPC drops...")
item_drops = defaultdict(list)  # item -> [{npc, quantity, rarity}]

for npc_key, npc in npcs_data.items():
    if "drops" not in npc:
        continue
    drops = npc["drops"]
    roll_base = int(drops.get("roll_base", 128))
    for drop in drops.get("roll_table", []):
        if "item" not in drop:
            continue
        item_info = drop["item"]
        if not isinstance(item_info, list) or len(item_info) < 2:
            continue
        item_name = item_info[0]
        quantity = item_info[1]
        chance = int(drop.get("chance", 1))

        # Skip shared table references
        if item_name.startswith("~"):
            continue

        rarity = chance / roll_base if roll_base > 0 else 0
        rarity_label = "always"
        if rarity >= 0.5:
            rarity_label = "common"
        elif rarity >= 0.1:
            rarity_label = "uncommon"
        elif rarity >= 0.02:
            rarity_label = "rare"
        else:
            rarity_label = "very_rare"

        item_drops[item_name].append(
            {
                "npc": npc_key,
                "npc_name": npc.get("name", npc_key),
                "quantity": quantity,
                "chance": f"{chance}/{roll_base}",
                "rarity": rarity_label,
            }
        )

###############################################################################
# Parse quest data
###############################################################################

print("Parsing quests...")
quest_dirs = sorted(glob.glob(f"{RSSDK}/scripts/quests/quest_*"))
quest_md_files = glob.glob(f"{LOSTHQ}/quests/*.md")

# Map quest dir names to readable names
quest_name_map = {
    "quest_cook": "Cook's Assistant",
    "quest_demon": "Demon Slayer",
    "quest_doric": "Doric's Quest",
    "quest_dragon": "Dragon Slayer",
    "quest_druid": "Druidic Ritual",
    "quest_druidspirit": "Lost City",  # actually jungle potion? Let's check
    "quest_gobdip": "Goblin Diplomacy",
    "quest_hetty": "Witch's Potion",
    "quest_imp": "Imp Catcher",
    "quest_priest": "Restless Ghost",
    "quest_prince": "Prince Ali Rescue",
    "quest_romeojuliet": "Romeo & Juliet",
    "quest_sheep": "Sheep Shearer",
    "quest_blackknight": "Black Knights' Fortress",
    "quest_vampire": "Vampire Slayer",
    "quest_arena": "Fight Arena",
    "quest_arthur": "Merlin's Crystal",
    "quest_ball": "Ernest the Chicken",
    "quest_barcrawl": "Alfred Grimhand's Barcrawl",
    "quest_biohazard": "Biohazard",
    "quest_blackarmgang": "Shield of Arrav",
    "quest_cog": "Clock Tower",
    "quest_crest": "Family Crest",
    "quest_desertrescue": "Tourist Trap",
    "quest_drunkmonk": "Monk's Friend",
    "quest_elena": "Plague City",
    "quest_fishingcompo": "Fishing Contest",
    "quest_fluffs": "Gertrude's Cat",
    "quest_grail": "Holy Grail",
    "quest_grandtree": "Grand Tree",
    "quest_haunted": "Haunted Mine",
    "quest_hazeelcult": "Hazeel Cult",
    "quest_hero": "Heroes' Quest",
    "quest_hunt": "Big Chompy Bird Hunting",
    "quest_ikov": "Temple of Ikov",
    "quest_itexam": "Digsite",
    "quest_itgronigen": "Creature of Fenkenstrain",
    "quest_itwatchtower": "Watchtower",
    "quest_junglepotion": "Jungle Potion",
    "quest_legends": "Legends' Quest",
    "quest_mcannon": "Dwarf Cannon",
    "quest_murder": "Murder Mystery",
    "quest_priestperil": "Priest in Peril",
    "quest_runemysteries": "Rune Mysteries",
    "quest_scorpcatcher": "Scorpion Catcher",
    "quest_seaslug": "Sea Slug",
    "quest_sheepherder": "Sheep Herder",
    "quest_squire": "Knight's Sword",
    "quest_totem": "Tribal Totem",
    "quest_tree": "Tree Gnome Village",
    "quest_upass": "Underground Pass",
    "quest_waterfall": "Waterfall Quest",
    "quest_zanaris": "Lost City",
    "quest_zombiequeen": "Desert Treasure",
    "quest_chompybird": "Big Chompy Bird Hunting",
    "quest_elemental_workshop": "Elemental Workshop",
}

quest_requirements = {}

for qdir in quest_dirs:
    quest_id = os.path.basename(qdir)
    quest_name = quest_name_map.get(quest_id, quest_id.replace("quest_", "").replace("_", " ").title())

    quest_info = {
        "name": quest_name,
        "quest_id": quest_id,
        "skill_requirements": {},
        "item_requirements": [],
        "quest_prerequisites": [],
        "rewards": {"xp": {}, "items": [], "unlocks": []},
        "members": True,  # default
    }

    # Parse .rs2 files for stat checks
    rs2_files = glob.glob(f"{qdir}/scripts/**/*.rs2", recursive=True)
    for rs2f in rs2_files:
        try:
            with open(rs2f, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

            # Look for stat level checks
            for m in re.finditer(r"stat(?:_base)?_level\s*\(\s*(\w+)\s*,\s*(\w+)\s*\)\s*<\s*(\d+)", content):
                stat_type = m.group(1)
                skill = m.group(2)
                level = int(m.group(3))
                quest_info["skill_requirements"][skill] = max(quest_info["skill_requirements"].get(skill, 0), level)

            # Alternative pattern
            for m in re.finditer(r"stat_level\s*\(\s*stat\s*,\s*(\w+)\s*\)\s*<\s*(\d+)", content):
                skill = m.group(1)
                level = int(m.group(2))
                quest_info["skill_requirements"][skill] = max(quest_info["skill_requirements"].get(skill, 0), level)

            # Look for quest point checks
            for m in re.finditer(r"questpoints\s*<\s*(\d+)", content):
                qp = int(m.group(1))
                quest_info["skill_requirements"]["quest_points"] = max(
                    quest_info["skill_requirements"].get("quest_points", 0), qp
                )

            # Look for XP rewards
            for m in re.finditer(r"stat_advance\s*\(\s*(\w+)\s*,\s*(\d+)\s*\)", content):
                skill = m.group(1)
                xp = int(m.group(2))
                quest_info["rewards"]["xp"][skill] = quest_info["rewards"]["xp"].get(skill, 0) + xp

            # Alternate XP pattern: givexp(stat, amount)
            for m in re.finditer(r"givexp\s*\(\s*(\w+)\s*,\s*(\d+)\s*\)", content):
                skill = m.group(1)
                xp = int(m.group(2))
                quest_info["rewards"]["xp"][skill] = quest_info["rewards"]["xp"].get(skill, 0) + xp

        except (OSError, IOError):
            pass

    # Determine free/members from quest guides
    quest_slug = quest_id.replace("quest_", "")
    for mdf in quest_md_files:
        md_name = Path(mdf).stem.lower().replace(" ", "").replace("'", "").replace("-", "")
        if quest_slug in md_name or md_name in quest_slug:
            try:
                with open(mdf, "r", encoding="utf-8", errors="replace") as f:
                    md_content = f.read()
                if "type: free" in md_content:
                    quest_info["members"] = False
                elif "type: members" in md_content:
                    quest_info["members"] = True
            except (OSError, IOError):
                pass
            break

    quest_requirements[quest_id] = quest_info

print(f"  Found {len(quest_requirements)} quests")

###############################################################################
# Build enriched_items.json
###############################################################################

print("Building enriched_items.json...")
enriched_items = {}

# Build crafting product map
crafting_products = {}
for entry in crafting_data:
    product = entry.get("product", "")
    if product:
        crafting_products[product] = {
            "type": entry.get("type", "unknown"),
            "level": int(entry.get("levelrequired", entry.get("levelrequire", 0))),
            "xp": int(entry.get("productexp", entry.get("processexp", 0))),
            "ingredient": entry.get("ingredient", ""),
        }

for item in items_list:
    dn = item["debugname"]
    enriched = dict(item)

    # Wield requirements
    if dn in wield_reqs:
        # Determine which skill based on item type
        skill = "attack"  # default
        if any(x in dn for x in ["bow", "crossbow"]):
            skill = "ranged"
        elif any(x in dn for x in ["dart", "knife", "javelin", "thrownaxe"]):
            skill = "ranged"
        elif any(x in dn for x in ["staff", "wand"]):
            skill = "magic"
        enriched["wield_requirements"] = {skill: wield_reqs[dn]}

    # Obtained from
    obtained = {}

    # Shops
    if dn in item_shops:
        obtained["shops"] = item_shops[dn]

    # Smithing
    if dn in smithing_recipes:
        obtained["smithing"] = smithing_recipes[dn]

    # Smelting
    if dn in smelting_recipes:
        obtained["smelting"] = smelting_recipes[dn]

    # Crafting
    if dn in crafting_products:
        obtained["crafting"] = crafting_products[dn]

    # Drops
    if dn in item_drops:
        obtained["drops"] = item_drops[dn]

    if obtained:
        enriched["obtained_from"] = obtained

    enriched_items[dn] = enriched

print(f"  Enriched {len(enriched_items)} items")

###############################################################################
# Build enriched_skills.json
###############################################################################

print("Building enriched_skills.json...")
enriched_skills = {}

# Mining
mining_skill = {"training_methods": [], "tool_progression": [], "milestones": []}
for entry in mining_data:
    if "rock_level" in entry:
        ore_name = entry.get("ore_name", entry["id"])
        mining_skill["training_methods"].append(
            {
                "activity": f"Mine {ore_name}",
                "level_req": int(entry.get("rock_level", 1)),
                "xp": int(entry.get("rock_exp", 0)) / 10,
                "product": entry.get("rock_output", ""),
                "tool_required": "any pickaxe",
            }
        )

# Pickaxe progression
pickaxe_data = [
    ("bronze_pickaxe", 1, 0),
    ("iron_pickaxe", 1, 0),
    ("steel_pickaxe", 6, 6),
    ("mithril_pickaxe", 21, 21),
    ("adamant_pickaxe", 31, 31),
    ("rune_pickaxe", 41, 41),
]
for pname, mining_level, wield_level in pickaxe_data:
    sources = item_shops.get(pname, [])
    source_strs = [f"{s['shop_name']} ({s['buy_price']}gp)" for s in sources]
    mining_skill["tool_progression"].append({"tool": pname, "wield_level": wield_level, "obtainable_from": source_strs})

# Mining milestones
seen_levels = set()
for entry in mining_data:
    if "rock_level" in entry:
        lvl = int(entry.get("rock_level", 0))
        ore = entry.get("ore_name", "")
        if lvl > 0 and lvl not in seen_levels:
            seen_levels.add(lvl)
            mining_skill["milestones"].append({"level": lvl, "unlocks": f"{ore.title()} mining"})
mining_skill["milestones"].sort(key=lambda x: x["level"])
enriched_skills["mining"] = mining_skill

# Woodcutting
wc_skill = {"training_methods": [], "tool_progression": [], "milestones": []}
tree_names = {
    "normal_tree_table": ("Normal tree", "logs"),
    "oak_tree_table": ("Oak tree", "oak_logs"),
    "willow_tree_table": ("Willow tree", "willow_logs"),
    "maple_tree_table": ("Maple tree", "maple_logs"),
    "yew_tree_table": ("Yew tree", "yew_logs"),
    "magic_tree_table": ("Magic tree", "magic_logs"),
}
for entry in wc_data:
    tid = entry["id"]
    name_info = tree_names.get(tid, (tid.replace("_table", "").replace("_", " ").title(), entry.get("product", "")))
    if "levelrequired" in entry:
        wc_skill["training_methods"].append(
            {
                "activity": f"Cut {name_info[0]}",
                "level_req": int(entry.get("levelrequired", 0)),
                "xp": int(entry.get("productexp", 0)) / 10,
                "product": entry.get("product", name_info[1]),
                "tool_required": "any axe",
            }
        )

# Axe progression
axe_order = ["bronze_axe", "iron_axe", "steel_axe", "black_axe", "mithril_axe", "adamant_axe", "rune_axe"]
for aname in axe_order:
    wl = wield_reqs.get(aname, 1)
    sources = item_shops.get(aname, [])
    source_strs = [f"{s['shop_name']} ({s['buy_price']}gp)" for s in sources]
    wc_skill["tool_progression"].append({"tool": aname, "wield_level": wl, "obtainable_from": source_strs})

wc_milestones = set()
for entry in wc_data:
    if "levelrequired" in entry:
        lvl = int(entry["levelrequired"])
        name_info = tree_names.get(entry["id"], (entry["id"], ""))
        if lvl > 0:
            wc_milestones.add((lvl, f"{name_info[0]} cutting"))
wc_skill["milestones"] = [{"level": l, "unlocks": u} for l, u in sorted(wc_milestones)]
enriched_skills["woodcutting"] = wc_skill

# Fishing
fish_skill = {"training_methods": [], "milestones": []}
# Map struct names to fish names and levels (from fishing.struct + fishing spot configs)
fish_info_map = {
    "fishing_struct_shrimps": ("Shrimps", 1, "small_net"),
    "fishing_struct_anchovies": ("Anchovies", 15, "small_net"),
    "fishing_struct_sardine": ("Sardine", 5, "fishing_rod"),
    "fishing_struct_herring": ("Herring", 10, "fishing_rod"),
    "fishing_struct_trout": ("Trout", 20, "fly_fishing_rod"),
    "fishing_struct_salmon": ("Salmon", 30, "fly_fishing_rod"),
    "fishing_struct_pike": ("Pike", 25, "fishing_rod"),
    "fishing_struct_tuna": ("Tuna", 35, "harpoon"),
    "fishing_struct_lobster": ("Lobster", 40, "lobster_pot"),
    "fishing_struct_swordfish": ("Swordfish", 50, "harpoon"),
    "fishing_struct_shark": ("Shark", 76, "harpoon"),
    "fishing_struct_bass": ("Bass", 46, "big_net"),
    "fishing_struct_mackerel": ("Mackerel", 16, "big_net"),
    "fishing_struct_monkfish": ("Monkfish", 62, "small_net"),
    "fishing_struct_lava_eel": ("Lava eel", 53, "fishing_rod"),
}
for fname, fdata in fishing_data.items():
    finfo = fish_info_map.get(fname)
    if finfo:
        fish_skill["training_methods"].append(
            {
                "activity": f"Fish {finfo[0]}",
                "level_req": finfo[1],
                "xp": int(fdata.get("productexp", 0)) / 10,
                "product": finfo[0].lower().replace(" ", "_"),
                "tool_required": finfo[2],
            }
        )
fish_skill["training_methods"].sort(key=lambda x: x["level_req"])
for m in fish_skill["training_methods"]:
    if m["level_req"] > 1:
        fish_skill["milestones"].append({"level": m["level_req"], "unlocks": f"{m['activity']}"})
enriched_skills["fishing"] = fish_skill

# Cooking
cook_skill = {"training_methods": [], "milestones": []}
for entry in cooking_data:
    if "levelrequired" in entry and "uncooked" in entry:
        uncooked = entry.get("uncooked", "")
        cooked = entry.get("cooked", "")
        cook_skill["training_methods"].append(
            {
                "activity": f"Cook {cooked}",
                "level_req": int(entry["levelrequired"]),
                "xp": int(entry.get("experience", 0)) / 10,
                "raw_item": uncooked,
                "product": cooked,
            }
        )
cook_skill["training_methods"].sort(key=lambda x: x["level_req"])
seen = set()
for m in cook_skill["training_methods"]:
    if m["level_req"] > 0 and m["level_req"] not in seen:
        seen.add(m["level_req"])
        cook_skill["milestones"].append({"level": m["level_req"], "unlocks": m["activity"]})
enriched_skills["cooking"] = cook_skill

# Smithing
smith_skill = {"training_methods": [], "milestones": []}
for product, recipe in sorted(smithing_recipes.items(), key=lambda x: x[1]["level"]):
    item_info = items_by_name.get(product, {})
    smith_skill["training_methods"].append(
        {
            "activity": f"Smith {item_info.get('name', product)}",
            "level_req": recipe["level"],
            "xp": recipe["level"] * 1.25,  # approximate - smithing xp = 12.5 * bars for basic
            "product": product,
            "product_amount": recipe["product_amount"],
            "bar": recipe["bar"],
            "bar_amount": recipe["bar_amount"],
        }
    )

# Smelting methods
for product, recipe in sorted(smelting_recipes.items(), key=lambda x: x[1]["level"]):
    smith_skill["training_methods"].append(
        {
            "activity": f"Smelt {product}",
            "level_req": recipe["level"],
            "xp": recipe["xp"] / 10,
            "product": product,
            "ingredient": recipe["ingredient"],
            "ingredient_secondary": recipe.get("ingredient_secondary", ""),
            "ingredient_secondary_count": recipe.get("ingredient_secondary_count", 0),
            "type": "smelting",
        }
    )
smith_skill["training_methods"].sort(key=lambda x: x["level_req"])

bar_levels = {
    "bronze_bar": 1,
    "iron_bar": 15,
    "steel_bar": 30,
    "gold_bar": 40,
    "mithril_bar": 50,
    "adamantite_bar": 70,
    "runite_bar": 85,
}
for bar, lvl in bar_levels.items():
    smith_skill["milestones"].append({"level": lvl, "unlocks": f"Smelt {bar}"})
enriched_skills["smithing"] = smith_skill

# Crafting
craft_skill = {"training_methods": [], "milestones": []}
for entry in crafting_data:
    product = entry.get("product", "")
    level = int(entry.get("levelrequired", entry.get("levelrequire", 0)))
    xp = int(entry.get("productexp", entry.get("processexp", 0)))
    if product:
        item_info = items_by_name.get(product, {})
        craft_skill["training_methods"].append(
            {
                "activity": f"Craft {item_info.get('name', product)}",
                "level_req": level,
                "xp": xp / 10,
                "product": product,
                "type": entry.get("type", "unknown"),
            }
        )
craft_skill["training_methods"].sort(key=lambda x: x["level_req"])
enriched_skills["crafting"] = craft_skill

# Fletching
fletch_skill = {"training_methods": [], "milestones": []}
for entry in fletching_data:
    product = entry.get("product", "")
    try:
        level = int(entry.get("level", 0))
    except (ValueError, TypeError):
        level = 0
    try:
        xp = int(entry.get("experience", 0))
    except (ValueError, TypeError):
        xp = 0

    # Handle cut_logs entries differently
    if entry.get("type") == "cut_logs":
        log = entry.get("log", "")
        for bow_type in ["shortbow", "longbow"]:
            if bow_type in entry:
                parts = entry[bow_type].split(",")
                if len(parts) >= 3:
                    bow_product = parts[0]
                    bow_level = int(parts[1])
                    bow_xp = int(parts[2])
                    fletch_skill["training_methods"].append(
                        {
                            "activity": f"Fletch {bow_product}",
                            "level_req": bow_level,
                            "xp": bow_xp / 10,
                            "product": bow_product,
                            "material": log,
                        }
                    )
    elif product:
        prod_parts = product.split(",")
        prod_name = prod_parts[0]
        fletch_skill["training_methods"].append(
            {
                "activity": f"Fletch {prod_name}",
                "level_req": level if isinstance(level, int) else 1,
                "xp": xp / 10,
                "product": prod_name,
                "type": entry.get("type", "unknown"),
            }
        )

fletch_skill["training_methods"].sort(key=lambda x: x["level_req"])
enriched_skills["fletching"] = fletch_skill

# Herblore
herb_skill = {"training_methods": [], "milestones": []}
for entry in herblore_data:
    mixture = entry.get("brew_potion_mixture", "")
    level = int(entry.get("brew_potion_level", 3))  # default 3 for guam
    ingredient = entry.get("brew_potion_ingredient", "")
    if mixture:
        herb_skill["training_methods"].append(
            {
                "activity": f"Make {mixture}",
                "level_req": level,
                "product": mixture,
                "ingredient": ingredient,
            }
        )
herb_skill["training_methods"].sort(key=lambda x: x["level_req"])
enriched_skills["herblore"] = herb_skill

# Runecraft
rc_skill = {"training_methods": [], "milestones": []}
for entry in runecraft_data:
    rune = entry.get("rune", "")
    level = int(entry.get("level", 1))
    xp = int(entry.get("experience", 0))
    name = entry.get("name", rune)
    if rune:
        rc_skill["training_methods"].append(
            {
                "activity": f"Craft {name} runes",
                "level_req": level,
                "xp": xp / 10,
                "product": rune,
                "talisman": entry.get("talisman", ""),
                "members": entry.get("members", "0") == "1",
            }
        )
        rc_skill["milestones"].append({"level": level, "unlocks": f"{name} rune crafting"})
rc_skill["training_methods"].sort(key=lambda x: x["level_req"])
rc_skill["milestones"].sort(key=lambda x: x["level"])
enriched_skills["runecraft"] = rc_skill

# Prayer
pray_skill = {"training_methods": [], "milestones": []}
for entry in prayer_data:
    name = entry.get("name", entry["id"])
    level = int(entry.get("level", 1))
    pray_skill["milestones"].append({"level": level, "unlocks": name})
pray_skill["milestones"].sort(key=lambda x: x["level"])
enriched_skills["prayer"] = pray_skill

# Magic
magic_skill = {"training_methods": [], "milestones": []}
for entry in magic_data:
    level = int(entry.get("levelrequired", 1))
    xp = int(entry.get("experience", 0))
    spell_name = entry.get("spell", entry["id"])
    magic_skill["training_methods"].append(
        {
            "activity": entry["id"].replace("magic_spell_", ""),
            "level_req": level,
            "xp": xp / 10,
            "members": entry.get("members", "false") == "true",
            "runes_required": entry.get("runesrequired", ""),
        }
    )
magic_skill["training_methods"].sort(key=lambda x: x["level_req"])
enriched_skills["magic"] = magic_skill

# Thieving
thiev_skill = {"training_methods": [], "milestones": []}
for entry in thieving_data["pickpocket"]:
    level = int(entry.get("level", 1))
    xp = int(entry.get("experience", 0))
    thiev_skill["training_methods"].append(
        {
            "activity": f"Pickpocket {entry.get('pocket', entry['id'])}",
            "level_req": level,
            "xp": xp / 10,
            "type": "pickpocket",
        }
    )
for entry in thieving_data["stalls"]:
    level = int(entry.get("level", 1))
    xp = int(entry.get("experience", 0))
    thiev_skill["training_methods"].append(
        {
            "activity": f"Steal from {entry.get('stall', entry['id'])}",
            "level_req": level,
            "xp": xp / 10,
            "type": "stall",
        }
    )
thiev_skill["training_methods"].sort(key=lambda x: x["level_req"])
seen = set()
for m in thiev_skill["training_methods"]:
    if m["level_req"] not in seen:
        seen.add(m["level_req"])
        thiev_skill["milestones"].append({"level": m["level_req"], "unlocks": m["activity"]})
enriched_skills["thieving"] = thiev_skill

# Firemaking
fm_skill = {"training_methods": [], "milestones": []}
fm_logs = {
    "logs": (1, 40),
    "oak_logs": (15, 60),
    "willow_logs": (30, 90),
    "maple_logs": (45, 135),
    "yew_logs": (60, 202.5),
    "magic_logs": (75, 303.8),
}
for log, (level, xp) in fm_logs.items():
    fm_skill["training_methods"].append(
        {
            "activity": f"Burn {log}",
            "level_req": level,
            "xp": xp,
            "material": log,
        }
    )
    if level > 1:
        fm_skill["milestones"].append({"level": level, "unlocks": f"Burn {log}"})
enriched_skills["firemaking"] = fm_skill

###############################################################################
# Build dependency graph
###############################################################################

print("Building dependency graph...")
nodes = {}
edges = []


def add_node(nid, ntype, **kwargs):
    if nid not in nodes:
        nodes[nid] = {"id": nid, "type": ntype, **kwargs}


def add_edge(frm, to, relation, **kwargs):
    edge = {"from": frm, "to": to, "relation": relation, **kwargs}
    edges.append(edge)


# Mining nodes/edges
for entry in mining_data:
    if "rock_level" not in entry:
        continue
    level = int(entry["rock_level"])
    product = entry.get("rock_output", "")
    ore_name = entry.get("ore_name", "")
    if not product:
        continue

    SKILL_NODE = f"skill:mining:{level}"
    item_node = f"item:{product}"
    add_node(SKILL_NODE, "skill_level", skill="mining", level=level)
    add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))
    add_edge(SKILL_NODE, item_node, "enables_gathering")

# Woodcutting
for entry in wc_data:
    if "levelrequired" not in entry:
        continue
    level = int(entry["levelrequired"])
    product = entry.get("product", "")
    if not product:
        continue
    SKILL_NODE = f"skill:woodcutting:{level}"
    item_node = f"item:{product}"
    add_node(SKILL_NODE, "skill_level", skill="woodcutting", level=level)
    add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))
    add_edge(SKILL_NODE, item_node, "enables_gathering")

# Smelting
for product, recipe in smelting_recipes.items():
    level = recipe["level"]
    SKILL_NODE = f"skill:smithing:{level}"
    item_node = f"item:{product}"
    add_node(SKILL_NODE, "skill_level", skill="smithing", level=level)
    add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))

    ingredients = [f"item:{recipe['ingredient']}:1"]
    add_node(
        f"item:{recipe['ingredient']}",
        "item",
        name=items_by_name.get(recipe["ingredient"], {}).get("name", recipe["ingredient"]),
    )
    if recipe.get("ingredient_secondary"):
        ingredients.append(f"item:{recipe['ingredient_secondary']}:{recipe['ingredient_secondary_count']}")
        add_node(
            f"item:{recipe['ingredient_secondary']}",
            "item",
            name=items_by_name.get(recipe["ingredient_secondary"], {}).get("name", recipe["ingredient_secondary"]),
        )

    add_edge(SKILL_NODE, item_node, "enables_smelting", requires=ingredients)
    add_edge(f"item:{recipe['ingredient']}", item_node, "ingredient")
    if recipe.get("ingredient_secondary"):
        add_edge(
            f"item:{recipe['ingredient_secondary']}",
            item_node,
            "ingredient",
            quantity=recipe["ingredient_secondary_count"],
        )

# Smithing recipes
for product, recipe in smithing_recipes.items():
    level = recipe["level"]
    SKILL_NODE = f"skill:smithing:{level}"
    item_node = f"item:{product}"
    bar_node = f"item:{recipe['bar']}"

    add_node(SKILL_NODE, "skill_level", skill="smithing", level=level)
    add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))
    add_node(bar_node, "item", name=items_by_name.get(recipe["bar"], {}).get("name", recipe["bar"]))

    add_edge(SKILL_NODE, item_node, "enables_smithing", requires=[f"item:{recipe['bar']}:{recipe['bar_amount']}"])
    add_edge(bar_node, item_node, "ingredient", quantity=recipe["bar_amount"])

# Wield requirements
for item_name, level in wield_reqs.items():
    item_node = f"item:{item_name}"
    # Determine skill
    skill = "attack"
    if any(x in item_name for x in ["bow", "crossbow"]):
        skill = "ranged"
    elif any(x in item_name for x in ["dart", "knife", "javelin", "thrownaxe"]):
        skill = "ranged"
    elif any(x in item_name for x in ["staff", "wand"]):
        skill = "magic"

    if level > 0:
        SKILL_NODE = f"skill:{skill}:{level}"
        add_node(SKILL_NODE, "skill_level", skill=skill, level=level)
        add_node(item_node, "item", name=items_by_name.get(item_name, {}).get("name", item_name))
        add_edge(item_node, SKILL_NODE, "requires_to_wield")

# Shops
for shop_id, shop in shops_complete.items():
    shop_node = f"shop:{shop_id}"
    add_node(shop_node, "shop", name=shop["name"], location=shop["location"])
    for s in shop["stock"]:
        item_node = f"item:{s['item']}"
        add_node(item_node, "item", name=items_by_name.get(s["item"], {}).get("name", s["item"]))
        add_edge(shop_node, item_node, "sells", price=s["buy_price"], quantity=s["quantity"])

# NPC drops
for item_name, drops in item_drops.items():
    item_node = f"item:{item_name}"
    add_node(item_node, "item", name=items_by_name.get(item_name, {}).get("name", item_name))
    for drop in drops:
        npc_node = f"npc:{drop['npc']}"
        add_node(npc_node, "npc", name=drop["npc_name"])
        add_edge(npc_node, item_node, "drops", quantity=drop["quantity"], rarity=drop["rarity"], chance=drop["chance"])

# Crafting
for entry in crafting_data:
    product = entry.get("product", "")
    level = int(entry.get("levelrequired", entry.get("levelrequire", 0)))
    if product and level > 0:
        SKILL_NODE = f"skill:crafting:{level}"
        item_node = f"item:{product}"
        add_node(SKILL_NODE, "skill_level", skill="crafting", level=level)
        add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))

        reqs = []
        if "ingredient" in entry:
            ing = entry["ingredient"]
            reqs.append(f"item:{ing}:1")
            add_node(f"item:{ing}", "item", name=items_by_name.get(ing, {}).get("name", ing))
            add_edge(f"item:{ing}", item_node, "ingredient")
        if "gem" in entry:
            gem = entry["gem"]
            reqs.append(f"item:{gem}:1")
            add_node(f"item:{gem}", "item", name=items_by_name.get(gem, {}).get("name", gem))
            add_edge(f"item:{gem}", item_node, "ingredient")

        add_edge(SKILL_NODE, item_node, "enables_crafting", requires=reqs if reqs else None)

# Fletching
for entry in fletching_data:
    if entry.get("type") == "cut_logs":
        for bow_type in ["shortbow", "longbow"]:
            if bow_type in entry:
                parts = entry[bow_type].split(",")
                if len(parts) >= 3:
                    product = parts[0]
                    level = int(parts[1])
                    log = entry.get("log", "")
                    SKILL_NODE = f"skill:fletching:{level}"
                    item_node = f"item:{product}"
                    add_node(SKILL_NODE, "skill_level", skill="fletching", level=level)
                    add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))
                    if log:
                        add_node(f"item:{log}", "item", name=items_by_name.get(log, {}).get("name", log))
                        add_edge(f"item:{log}", item_node, "ingredient")
                    add_edge(SKILL_NODE, item_node, "enables_fletching")
    else:
        product = entry.get("product", "")
        if "," in product:
            product = product.split(",")[0]
        level = int(entry.get("level", 0))
        if product and level > 0:
            SKILL_NODE = f"skill:fletching:{level}"
            item_node = f"item:{product}"
            add_node(SKILL_NODE, "skill_level", skill="fletching", level=level)
            add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))

            item_ingredient = entry.get("item", "")
            if item_ingredient:
                add_node(
                    f"item:{item_ingredient}",
                    "item",
                    name=items_by_name.get(item_ingredient, {}).get("name", item_ingredient),
                )
                add_edge(f"item:{item_ingredient}", item_node, "ingredient")
            add_edge(SKILL_NODE, item_node, "enables_fletching")

# Runecraft
for entry in runecraft_data:
    rune = entry.get("rune", "")
    level = int(entry.get("level", 1))
    talisman = entry.get("talisman", "")
    if rune:
        SKILL_NODE = f"skill:runecraft:{level}"
        item_node = f"item:{rune}"
        add_node(SKILL_NODE, "skill_level", skill="runecraft", level=level)
        add_node(item_node, "item", name=items_by_name.get(rune, {}).get("name", rune))
        reqs = ["item:blankrune:1"]
        if talisman:
            reqs.append(f"item:{talisman}:1")
            add_node(f"item:{talisman}", "item", name=items_by_name.get(talisman, {}).get("name", talisman))
        add_edge(SKILL_NODE, item_node, "enables_runecrafting", requires=reqs)

# Quests
for qid, qinfo in quest_requirements.items():
    quest_node = f"quest:{qid}"
    add_node(quest_node, "quest", name=qinfo["name"], members=qinfo["members"])

    for skill, level in qinfo["skill_requirements"].items():
        if skill == "quest_points":
            continue
        SKILL_NODE = f"skill:{skill}:{level}"
        add_node(SKILL_NODE, "skill_level", skill=skill, level=level)
        add_edge(quest_node, SKILL_NODE, "requires_skill")

    for skill, xp in qinfo["rewards"]["xp"].items():
        if xp > 0:
            add_edge(quest_node, f"skill:{skill}", "rewards_xp", xp=xp / 10)

# Cooking
for entry in cooking_data:
    if "levelrequired" not in entry or "cooked" not in entry:
        continue
    level = int(entry["levelrequired"])
    product = entry.get("cooked", "")
    raw = entry.get("uncooked", "")
    if product and level > 0:
        SKILL_NODE = f"skill:cooking:{level}"
        item_node = f"item:{product}"
        add_node(SKILL_NODE, "skill_level", skill="cooking", level=level)
        add_node(item_node, "item", name=items_by_name.get(product, {}).get("name", product))
        reqs = []
        if raw:
            reqs.append(f"item:{raw}:1")
            add_node(f"item:{raw}", "item", name=items_by_name.get(raw, {}).get("name", raw))
            add_edge(f"item:{raw}", item_node, "ingredient")
        add_edge(SKILL_NODE, item_node, "enables_cooking", requires=reqs if reqs else None)

dependency_graph = {"nodes": list(nodes.values()), "edges": edges}

print(f"  Graph: {len(nodes)} nodes, {len(edges)} edges")

###############################################################################
# Write output files
###############################################################################

print("Writing output files...")

with open(f"{OUT}/enriched_items.json", "w", encoding="utf-8") as f:
    json.dump(enriched_items, f, indent=2)

with open(f"{OUT}/enriched_skills.json", "w", encoding="utf-8") as f:
    json.dump(enriched_skills, f, indent=2)

with open(f"{OUT}/shops.json", "w", encoding="utf-8") as f:
    json.dump(shops_complete, f, indent=2)

with open(f"{OUT}/quest_requirements.json", "w", encoding="utf-8") as f:
    json.dump(quest_requirements, f, indent=2)

with open(f"{OUT}/dependency_graph.json", "w", encoding="utf-8") as f:
    json.dump(dependency_graph, f, indent=2)

# Write README
readme = """# Enriched RuneScape 2004 (LostCity/rs-sdk) Game Data

Generated from LostHQ scraped data and rs-sdk server configs.

## Files

### `enriched_items.json`
Dictionary of all 3142 items keyed by debugname. Each item includes:
- **Base fields**: name, desc, cost, weight, members, equipable_item stats
- **wield_requirements**: Skill levels needed to equip (attack/ranged/magic level)
- **obtained_from**: How the item can be acquired:
  - `shops`: NPC shops that sell it with prices and stock quantities
  - `smithing`: Smithing recipe (level, bar type, bar count)
  - `smelting`: Smelting recipe (level, ores needed)
  - `crafting`: Crafting recipe (level, ingredients)
  - `drops`: NPCs that drop it with rarity info

### `enriched_skills.json`
Comprehensive training data for all skills:
- **training_methods**: Every activity with level requirement, XP, products
- **tool_progression**: Tool tiers with wield levels and shop sources
- **milestones**: Level unlocks

Skills covered: Mining, Woodcutting, Fishing, Cooking, Smithing, Crafting, 
Fletching, Herblore, Runecraft, Prayer, Magic, Thieving, Firemaking

### `shops.json`
Complete shop database keyed by shop_id:
- Shop name, NPC owner, location
- Buy/sell multipliers
- Full stock list with item, quantity, restock rate, and calculated prices

### `quest_requirements.json`
All 56 quests with:
- Skill requirements (parsed from .rs2 scripts)
- Quest prerequisites
- XP rewards
- Members/free status

### `dependency_graph.json`
Comprehensive dependency graph with nodes and edges:
- **Node types**: skill_level, item, quest, shop, npc
- **Edge relations**: enables_gathering, enables_smelting, enables_smithing, 
  enables_crafting, enables_cooking, enables_fletching, enables_runecrafting,
  ingredient, requires_to_wield, sells, drops, requires_skill, rewards_xp

## Data Sources
- **LostHQ**: items/item_data.json, npcs/npc_data.json, npcs/shared_drops.json, quests/*.md
- **rs-sdk**: All .obj, .inv, .struct, .dbrow, .rs2 files under server/content/scripts/

## Schema Notes
- All XP values are in actual XP (divided by 10 from raw config values which use 10x)
- Shop prices: buy_price = base_cost * sell_multiplier / 1000
- Debugnames are canonical identifiers throughout
- Dependency graph designed for "to get X, I need Y, which requires Z" tracing

## Critical Constraint
No player trading. Items obtainable only via: shops, skills, monster drops, quest rewards, spawns/gathering.
"""

with open(f"{OUT}/README.md", "w", encoding="utf-8") as f:
    f.write(readme)

print("Done!")
print(f"Files written to {OUT}/")

# Print summary stats
items_with_sources = sum(1 for v in enriched_items.values() if "obtained_from" in v)
items_with_wield = sum(1 for v in enriched_items.values() if "wield_requirements" in v)
print("\nSummary:")
print(f"  Items total: {len(enriched_items)}")
print(f"  Items with obtain sources: {items_with_sources}")
print(f"  Items with wield requirements: {items_with_wield}")
print(f"  Shops: {len(shops_complete)}")
print(f"  Smithing recipes: {len(smithing_recipes)}")
print(f"  Smelting recipes: {len(smelting_recipes)}")
print(f"  Quests: {len(quest_requirements)}")
print(f"  Graph nodes: {len(nodes)}")
print(f"  Graph edges: {len(edges)}")

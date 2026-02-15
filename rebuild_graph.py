#!/usr/bin/env python3
"""
Rebuild dependency_graph.json from enriched data files.

Fixes from original build:
1. Missing skills: fishing, herblore, firemaking, thieving, agility had no graph edges
2. Quest requirements: quests had rewards_xp but no requires_skill edges
3. Inconsistent edge direction: requires_to_wield went item->skill (backwards)
4. Missing ingredient quantities on many edges
5. Raw materials (fish, herbs) not connected to gathering skills

Design principles:
- Consistent direction: requirements point INTO the thing that needs them
  "to make X, you need Y" = Y -> X (ingredient/requires)
  "skill:smithing:85 enables item:runite_bar" = skill:smithing:85 -> item:runite_bar
- Every production chain is fully connected
- Quantities always present on ingredient edges
"""

import json
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).parent
LOSTHQ = OUT.parent

print("Loading enriched data...")
with open(OUT / "enriched_items.json") as f:
    items = json.load(f)
with open(OUT / "enriched_skills.json") as f:
    skills = json.load(f)
with open(OUT / "shops.json") as f:
    shops = json.load(f)
with open(OUT / "quest_requirements.json") as f:
    quests = json.load(f)
with open(LOSTHQ / "items" / "item_data.json") as f:
    items_list = json.load(f)

items_by_name = {it["debugname"]: it for it in items_list}

nodes = {}
edges = []


def add_node(nid, ntype, **kwargs):
    if nid not in nodes:
        nodes[nid] = {"id": nid, "type": ntype, **kwargs}


def add_edge(frm, to, relation, **kwargs):
    edge = {"from": frm, "to": to, "relation": relation}
    edge.update({k: v for k, v in kwargs.items() if v is not None})
    edges.append(edge)


def item_name(debugname):
    return items_by_name.get(debugname, {}).get("name", debugname)


###############################################################################
# 1. GATHERING SKILLS (mining, woodcutting, fishing)
###############################################################################

print("Building gathering edges...")

# Mining - from enriched_skills
if "mining" in skills:
    for method in skills["mining"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        if product:
            skill_node = f"skill:mining:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="mining", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_gathering")

# Woodcutting
if "woodcutting" in skills:
    for method in skills["woodcutting"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        if product:
            skill_node = f"skill:woodcutting:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="woodcutting", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_gathering")

# Fishing - THIS WAS MISSING
if "fishing" in skills:
    for method in skills["fishing"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        if product:
            # Fishing produces raw items (e.g., raw_swordfish)
            raw_item = f"raw_{product}" if not product.startswith("raw_") else product
            # Check if the raw version exists in items
            if raw_item not in items_by_name and product in items_by_name:
                raw_item = product
            skill_node = f"skill:fishing:{level}"
            item_node = f"item:{raw_item}"
            add_node(skill_node, "skill_level", skill="fishing", level=level)
            add_node(item_node, "item", name=item_name(raw_item))
            add_edge(skill_node, item_node, "enables_gathering", tool=method.get("tool_required"))

###############################################################################
# 2. PROCESSING SKILLS (smelting, smithing, cooking, crafting, fletching,
#    herblore, runecraft)
###############################################################################

print("Building processing edges...")

# Process all items with obtained_from data
for debugname, item_data in items.items():
    obtained = item_data.get("obtained_from", {})
    item_node = f"item:{debugname}"

    # Smelting
    if "smelting" in obtained:
        recipe = obtained["smelting"]
        level = recipe["level"]
        skill_node = f"skill:smithing:{level}"
        add_node(skill_node, "skill_level", skill="smithing", level=level)
        add_node(item_node, "item", name=item_name(debugname))
        add_edge(skill_node, item_node, "enables_smelting")

        # Primary ingredient
        ing = recipe.get("ingredient", "")
        if ing:
            ing_node = f"item:{ing}"
            add_node(ing_node, "item", name=item_name(ing))
            add_edge(ing_node, item_node, "ingredient", quantity=1)

        # Secondary ingredient (e.g., coal for steel)
        ing2 = recipe.get("ingredient_secondary", "")
        ing2_count = recipe.get("ingredient_secondary_count", 0)
        if ing2 and ing2_count > 0:
            ing2_node = f"item:{ing2}"
            add_node(ing2_node, "item", name=item_name(ing2))
            add_edge(ing2_node, item_node, "ingredient", quantity=ing2_count)

    # Smithing
    if "smithing" in obtained:
        recipe = obtained["smithing"]
        level = recipe["level"]
        skill_node = f"skill:smithing:{level}"
        add_node(skill_node, "skill_level", skill="smithing", level=level)
        add_node(item_node, "item", name=item_name(debugname))
        add_edge(skill_node, item_node, "enables_smithing")

        bar = recipe.get("bar", "")
        bar_amount = recipe.get("bar_amount", 1)
        if bar:
            bar_node = f"item:{bar}"
            add_node(bar_node, "item", name=item_name(bar))
            add_edge(bar_node, item_node, "ingredient", quantity=bar_amount)

    # Crafting
    if "crafting" in obtained:
        recipe = obtained["crafting"]
        level = recipe.get("level", 0)
        if level > 0:
            skill_node = f"skill:crafting:{level}"
            add_node(skill_node, "skill_level", skill="crafting", level=level)
            add_node(item_node, "item", name=item_name(debugname))
            add_edge(skill_node, item_node, "enables_crafting")

            ing = recipe.get("ingredient", "")
            if ing:
                ing_node = f"item:{ing}"
                add_node(ing_node, "item", name=item_name(ing))
                add_edge(ing_node, item_node, "ingredient", quantity=1)

# Cooking - from enriched_skills since items don't always have cooking in obtained_from
if "cooking" in skills:
    for method in skills["cooking"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        raw = method.get("raw_item", "")
        if product and level > 0:
            skill_node = f"skill:cooking:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="cooking", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_cooking")

            if raw:
                raw_node = f"item:{raw}"
                add_node(raw_node, "item", name=item_name(raw))
                add_edge(raw_node, item_node, "ingredient", quantity=1)

# Fletching - THIS WAS MISSING from graph
if "fletching" in skills:
    for method in skills["fletching"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        material = method.get("material", "")
        if product and level > 0:
            skill_node = f"skill:fletching:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="fletching", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_fletching")

            if material:
                mat_node = f"item:{material}"
                add_node(mat_node, "item", name=item_name(material))
                add_edge(mat_node, item_node, "ingredient", quantity=1)

# Herblore - THIS WAS MISSING from graph
if "herblore" in skills:
    for method in skills["herblore"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        ingredient = method.get("ingredient", "")
        if product and level > 0:
            skill_node = f"skill:herblore:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="herblore", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_brewing")

            if ingredient:
                ing_node = f"item:{ingredient}"
                add_node(ing_node, "item", name=item_name(ingredient))
                add_edge(ing_node, item_node, "ingredient", quantity=1)

# Runecraft - from enriched_skills
if "runecraft" in skills:
    for method in skills["runecraft"].get("training_methods", []):
        level = method["level_req"]
        product = method.get("product", "")
        talisman = method.get("talisman", "")
        if product and level > 0:
            skill_node = f"skill:runecraft:{level}"
            item_node = f"item:{product}"
            add_node(skill_node, "skill_level", skill="runecraft", level=level)
            add_node(item_node, "item", name=item_name(product))
            add_edge(skill_node, item_node, "enables_runecrafting")

            # Rune essence always required
            add_node("item:blankrune", "item", name="Rune essence")
            add_edge("item:blankrune", item_node, "ingredient", quantity=1)

            if talisman:
                tal_node = f"item:{talisman}"
                add_node(tal_node, "item", name=item_name(talisman))
                add_edge(tal_node, item_node, "tool_required")

# Firemaking - THIS WAS MISSING from graph
if "firemaking" in skills:
    for method in skills["firemaking"].get("training_methods", []):
        level = method["level_req"]
        material = method.get("material", "")
        if material and level > 0:
            skill_node = f"skill:firemaking:{level}"
            mat_node = f"item:{material}"
            add_node(skill_node, "skill_level", skill="firemaking", level=level)
            add_node(mat_node, "item", name=item_name(material))
            # Firemaking consumes logs, doesn't produce an item per se
            # but the skill level enables burning that log type
            add_edge(skill_node, mat_node, "enables_burning")

###############################################################################
# 3. WIELD REQUIREMENTS (fixed direction: skill -> item)
###############################################################################

print("Building wield requirement edges...")
for debugname, item_data in items.items():
    wield = item_data.get("wield_requirements", {})
    if wield:
        item_node = f"item:{debugname}"
        add_node(item_node, "item", name=item_name(debugname))
        for skill, level in wield.items():
            if level > 0:
                skill_node = f"skill:{skill}:{level}"
                add_node(skill_node, "skill_level", skill=skill, level=level)
                # Direction: skill is required to wield item
                # skill -> item means "this skill level unlocks wielding this item"
                add_edge(skill_node, item_node, "required_to_wield")

###############################################################################
# 4. SHOPS
###############################################################################

print("Building shop edges...")
for shop_id, shop_data in shops.items():
    shop_node = f"shop:{shop_id}"
    add_node(
        shop_node,
        "shop",
        name=shop_data.get("name", shop_id),
        npc=shop_data.get("npc_name", ""),
        location=shop_data.get("location", ""),
    )
    for stock in shop_data.get("stock", []):
        item_id = stock["item"]
        item_node = f"item:{item_id}"
        add_node(item_node, "item", name=item_name(item_id))
        add_edge(shop_node, item_node, "sells", price=stock.get("buy_price", 0), quantity=stock.get("quantity", 1))

###############################################################################
# 5. NPC DROPS
###############################################################################

print("Building NPC drop edges...")
# Use enriched_items drop data
for debugname, item_data in items.items():
    drops = item_data.get("obtained_from", {}).get("drops", [])
    if drops:
        item_node = f"item:{debugname}"
        add_node(item_node, "item", name=item_name(debugname))
        for drop in drops:
            npc_id = drop["npc"]
            npc_node = f"npc:{npc_id}"
            add_node(npc_node, "npc", name=drop.get("npc_name", npc_id))
            add_edge(
                npc_node,
                item_node,
                "drops",
                quantity=drop.get("quantity"),
                rarity=drop.get("rarity"),
                chance=drop.get("chance"),
            )

###############################################################################
# 6. QUESTS (fixed: now includes requirement edges)
###############################################################################

print("Building quest edges...")
for quest_id, quest_data in quests.items():
    quest_node = f"quest:{quest_id}"
    add_node(quest_node, "quest", name=quest_data["name"], members=quest_data.get("members", True))

    # Skill requirements - quest REQUIRES these skills
    for skill, level in quest_data.get("skill_requirements", {}).items():
        if skill == "quest_points":
            add_node(f"meta:quest_points:{level}", "quest_points", required=level)
            add_edge(f"meta:quest_points:{level}", quest_node, "required_for")
            continue
        if level > 0:
            skill_node = f"skill:{skill}:{level}"
            add_node(skill_node, "skill_level", skill=skill, level=level)
            add_edge(skill_node, quest_node, "required_for")

    # XP rewards - create skill nodes (level 0 = "the skill itself")
    for skill, xp in quest_data.get("rewards", {}).get("xp", {}).items():
        if xp > 0:
            skill_node = f"skill:{skill}"
            add_node(skill_node, "skill", skill=skill)
            add_edge(quest_node, skill_node, "rewards_xp", xp=xp / 10)

###############################################################################
# 7. THIEVING (was missing from graph)
###############################################################################

print("Building thieving edges...")
if "thieving" in skills:
    for method in skills["thieving"].get("training_methods", []):
        level = method["level_req"]
        activity = method.get("activity", "")
        if level > 0:
            skill_node = f"skill:thieving:{level}"
            add_node(skill_node, "skill_level", skill="thieving", level=level)
            add_edge(skill_node, f"activity:thieving:{method.get('type', 'unknown')}:{level}", "enables_thieving")
            add_node(
                f"activity:thieving:{method.get('type', 'unknown')}:{level}",
                "activity",
                name=activity,
                xp=method.get("xp", 0),
            )

###############################################################################
# 8. PRAYER (training methods)
###############################################################################

print("Building prayer edges...")
if "prayer" in skills:
    for milestone in skills["prayer"].get("milestones", []):
        level = milestone["level"]
        prayer_name = milestone["unlocks"]
        skill_node = f"skill:prayer:{level}"
        prayer_node = f"prayer:{prayer_name.lower().replace(' ', '_')}"
        add_node(skill_node, "skill_level", skill="prayer", level=level)
        add_node(prayer_node, "prayer", name=prayer_name)
        add_edge(skill_node, prayer_node, "unlocks_prayer")

###############################################################################
# 9. MAGIC (spells)
###############################################################################

print("Building magic edges...")
if "magic" in skills:
    for method in skills["magic"].get("training_methods", []):
        level = method["level_req"]
        spell = method.get("activity", "")
        if level > 0 and spell:
            skill_node = f"skill:magic:{level}"
            spell_node = f"spell:{spell}"
            add_node(skill_node, "skill_level", skill="magic", level=level)
            add_node(spell_node, "spell", name=spell, members=method.get("members", False))
            add_edge(skill_node, spell_node, "unlocks_spell")

###############################################################################
# DEDUPLICATE edges
###############################################################################

print("Deduplicating edges...")
seen = set()
unique_edges = []
for e in edges:
    key = (e["from"], e["to"], e["relation"])
    if key not in seen:
        seen.add(key)
        unique_edges.append(e)
edges = unique_edges

###############################################################################
# OUTPUT
###############################################################################

graph = {"nodes": list(nodes.values()), "edges": edges}

# Stats
from collections import Counter

rel_counts = Counter(e["relation"] for e in edges)
node_counts = Counter(n["type"] for n in nodes.values())

print(f"\n=== DEPENDENCY GRAPH ===")
print(f"Nodes: {len(nodes)}")
for ntype, count in sorted(node_counts.items(), key=lambda x: -x[1]):
    print(f"  {ntype}: {count}")
print(f"Edges: {len(edges)}")
for rel, count in sorted(rel_counts.items(), key=lambda x: -x[1]):
    print(f"  {rel}: {count}")

# Validate: trace a few known chains
print(f"\n=== VALIDATION ===")


def trace_incoming(target_id, depth=0, max_depth=3):
    if depth > max_depth:
        return
    incoming = [e for e in edges if e["to"] == target_id]
    for e in incoming:
        prefix = "  " * depth
        qty = f" (x{e['quantity']})" if "quantity" in e else ""
        print(f"{prefix}← {e['from']} [{e['relation']}{qty}]")
        if e["relation"] in ("ingredient", "enables_smelting", "enables_smithing", "enables_gathering"):
            trace_incoming(e["from"], depth + 1, max_depth)


print("Trace: item:rune_scimitar")
trace_incoming("item:rune_scimitar")
print()
print("Trace: item:runite_bar")
trace_incoming("item:runite_bar")
print()
print("Trace: item:swordfish (cooked)")
trace_incoming("item:swordfish")

with open(OUT / "dependency_graph.json", "w") as f:
    json.dump(graph, f, indent=2)

print(f"\nWritten to {OUT / 'dependency_graph.json'}")

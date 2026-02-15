# Enriched RuneScape 2004 (LostCity/rs-sdk) Game Data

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
Items obtainable only via: shops, skills, monster drops, quest rewards, spawns/gathering.

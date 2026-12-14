package dev.questgen.export;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.TreeSet;

/** Summarises an encoded loot table: which items, tags and other tables it can produce. */
final class LootWalker {
    private LootWalker() {}

    static JsonObject summarize(String id, JsonElement table) {
        TreeSet<String> items = new TreeSet<>();
        TreeSet<String> tags = new TreeSet<>();
        TreeSet<String> tables = new TreeSet<>();
        TreeSet<String> dynamic = new TreeSet<>();
        String type = null;
        if (table.isJsonObject()) {
            JsonObject t = table.getAsJsonObject();
            if (t.has("type")) type = t.get("type").getAsString();
            JsonArray pools = t.has("pools") && t.get("pools").isJsonArray() ? t.getAsJsonArray("pools") : new JsonArray();
            for (JsonElement p : pools) {
                if (!p.isJsonObject() || !p.getAsJsonObject().has("entries")) continue;
                for (JsonElement e : p.getAsJsonObject().getAsJsonArray("entries")) walkEntry(e, items, tags, tables, dynamic);
            }
        }
        JsonObject o = new JsonObject();
        o.addProperty("id", id);
        if (type != null) o.addProperty("type", type);
        o.add("items", toArray(items));
        o.add("tags", toArray(tags));
        o.add("tables", toArray(tables));
        if (!dynamic.isEmpty()) o.add("dynamic", toArray(dynamic));
        return o;
    }

    private static void walkEntry(JsonElement el, TreeSet<String> items, TreeSet<String> tags, TreeSet<String> tables, TreeSet<String> dynamic) {
        if (!el.isJsonObject()) return;
        JsonObject e = el.getAsJsonObject();
        String type = e.has("type") ? e.get("type").getAsString() : "";
        switch (type) {
            case "minecraft:item" -> add(e, "name", items);
            case "minecraft:tag" -> add(e, "name", tags);
            case "minecraft:loot_table" -> {
                if (e.has("value") && e.get("value").isJsonPrimitive()) tables.add(e.get("value").getAsString());
                else if (e.has("value") && e.get("value").isJsonObject()) {
                    JsonObject inner = summarize("<inline>", e.get("value"));
                    inner.getAsJsonArray("items").forEach(x -> items.add(x.getAsString()));
                    inner.getAsJsonArray("tags").forEach(x -> tags.add(x.getAsString()));
                    inner.getAsJsonArray("tables").forEach(x -> tables.add(x.getAsString()));
                }
            }
            case "minecraft:dynamic" -> add(e, "name", dynamic);
            default -> { }
        }
        if (e.has("children") && e.get("children").isJsonArray()) {
            for (JsonElement c : e.getAsJsonArray("children")) walkEntry(c, items, tags, tables, dynamic);
        }
    }

    private static void add(JsonObject e, String key, TreeSet<String> into) {
        if (e.has(key) && e.get(key).isJsonPrimitive()) into.add(e.get(key).getAsString());
    }

    private static JsonArray toArray(TreeSet<String> set) {
        JsonArray a = new JsonArray();
        set.forEach(a::add);
        return a;
    }
}

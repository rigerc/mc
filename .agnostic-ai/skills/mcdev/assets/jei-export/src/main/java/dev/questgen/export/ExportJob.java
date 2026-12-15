package dev.questgen.export;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;
import mezz.jei.api.gui.IRecipeLayoutDrawable;
import mezz.jei.api.gui.ingredient.IRecipeSlotView;
import mezz.jei.api.ingredients.IIngredientSupplier;
import mezz.jei.api.ingredients.ITypedIngredient;
import mezz.jei.api.recipe.IFocusGroup;
import mezz.jei.api.recipe.IRecipeManager;
import mezz.jei.api.recipe.RecipeIngredientRole;
import mezz.jei.api.recipe.category.IRecipeCategory;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.client.Minecraft;
import net.minecraft.core.Holder;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.RegistryOps;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.CreativeModeTabs;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.material.Fluid;
import net.minecraft.world.level.material.Fluids;
import net.minecraft.world.level.storage.loot.LootTable;
import net.neoforged.fml.ModList;
import net.neoforged.fml.loading.FMLPaths;
import net.neoforged.neoforgespi.language.IModInfo;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Collectors;

/** Incremental export; {@link #tick()} is called once per client tick and does a bounded amount of work. */
final class ExportJob {
    private static final int MAX_RECIPES_PER_TICK = 50;
    private static final int MAX_ROWS_PER_TICK = 1000;
    private static final long MAX_NANOS_PER_TICK = 15_000_000L;
    private static final int RECIPES_PER_CHUNK = 250;
    private static final int ROWS_PER_CHUNK = 2000;
    private static final int MAX_ALTERNATIVES = 512;
    private static final int MAX_RECORDED_ERRORS = 2000;
    static final int FORMAT = 1;

    private enum Phase { CATEGORIES, RECIPES, ITEMS, FLUIDS, LOOT, FINISH }

    private final IJeiRuntime runtime;
    private final IRecipeManager recipes;
    private final IFocusGroup emptyFocus;
    private final String jeiVersion;
    private final Path outDir;
    private final Instant started = Instant.now();
    private final JsonArray errors = new JsonArray();
    private int errorCount;
    private Phase phase = Phase.CATEGORIES;

    // categories / recipes
    private final List<IRecipeCategory<?>> categories = new ArrayList<>();
    private final JsonArray categoryJson = new JsonArray();
    private int catIdx = -1;
    private JsonObject curCat;
    private List<?> curRecipes = List.of();
    private int recipeIdx;
    private int chunkNo;
    private JsonArray chunk = new JsonArray();
    private JsonArray chunkFiles = new JsonArray();
    private int fallbackCount;
    private long recipeTotal;

    // registries
    private List<Holder.Reference<Item>> itemList;
    private Map<Item, TreeSet<String>> itemTabs;
    private int itemIdx;
    private int itemTotal;
    private List<Holder.Reference<Fluid>> fluidList;
    private int fluidIdx;
    private int fluidTotal;
    private JsonArray rows = new JsonArray();
    private int rowChunk;

    // loot
    private List<ResourceLocation> lootKeys;
    private int lootIdx;
    private int lootTotal;
    private String lootNote;
    private final Set<String> seenTags = new LinkedHashSet<>();

    ExportJob(IJeiRuntime runtime, String jeiVersion) {
        this.runtime = runtime;
        this.recipes = runtime.getRecipeManager();
        this.emptyFocus = runtime.getJeiHelpers().getFocusFactory().getEmptyFocusGroup();
        this.jeiVersion = jeiVersion;
        this.outDir = FMLPaths.GAMEDIR.get().resolve("questgen-export");
        try {
            ExportUtil.clearDirectory(outDir);
        } catch (IOException e) {
            throw new IllegalStateException("cannot prepare " + outDir, e);
        }
    }

    Path outDir() {
        return outDir;
    }

    String progress() {
        return switch (phase) {
            case CATEGORIES -> "listing categories";
            case RECIPES -> "recipes: category " + (catIdx + 1) + "/" + categories.size() + ", " + recipeTotal + " recipes so far, " + errorCount + " errors";
            case ITEMS -> "items " + itemIdx + "/" + itemTotal;
            case FLUIDS -> "fluids " + fluidIdx + "/" + fluidTotal;
            case LOOT -> "loot tables " + lootIdx + "/" + lootTotal;
            case FINISH -> "finishing";
        };
    }

    /** @return true when the export is complete. */
    boolean tick() throws IOException {
        long deadline = System.nanoTime() + MAX_NANOS_PER_TICK;
        int units = 0;
        while (System.nanoTime() < deadline) {
            switch (phase) {
                case CATEGORIES -> { listCategories(); phase = Phase.RECIPES; }
                case RECIPES -> {
                    if (units >= MAX_RECIPES_PER_TICK) return false;
                    units += stepRecipes();
                }
                case ITEMS -> {
                    if (units >= MAX_ROWS_PER_TICK) return false;
                    units += stepItems();
                }
                case FLUIDS -> {
                    if (units >= MAX_ROWS_PER_TICK) return false;
                    units += stepFluids();
                }
                case LOOT -> {
                    if (units >= MAX_ROWS_PER_TICK / 4) return false;
                    units += stepLoot();
                }
                case FINISH -> { finish(); return true; }
            }
        }
        return false;
    }

    private void error(String where, Throwable t) {
        errorCount++;
        if (errors.size() < MAX_RECORDED_ERRORS) {
            JsonObject e = new JsonObject();
            e.addProperty("where", where);
            e.addProperty("error", String.valueOf(t));
            errors.add(e);
        }
        QuestgenExport.LOGGER.warn("export error at {}: {}", where, t.toString());
    }

    // ---- categories and recipes -------------------------------------------------------------

    private void listCategories() {
        recipes.createRecipeCategoryLookup().includeHidden().get().forEach(categories::add);
        categories.sort(Comparator.comparing(c -> c.getRecipeType().getUid().toString()));
        QuestgenExport.LOGGER.info("{} recipe categories", categories.size());
    }

    private int stepRecipes() throws IOException {
        if (curCat == null) {
            catIdx++;
            if (catIdx >= categories.size()) {
                ExportUtil.writeJson(outDir.resolve("categories.json"), wrap("categories", categoryJson));
                phase = Phase.ITEMS;
                return 0;
            }
            startCategory(categories.get(catIdx));
            return 1;
        }
        int done = 0;
        while (recipeIdx < curRecipes.size() && done < MAX_RECIPES_PER_TICK) {
            exportOne(categories.get(catIdx), curRecipes.get(recipeIdx));
            recipeIdx++;
            done++;
            if (chunk.size() >= RECIPES_PER_CHUNK) flushRecipeChunk();
        }
        if (recipeIdx >= curRecipes.size()) {
            if (chunk.size() > 0) flushRecipeChunk();
            curCat.addProperty("recipe_count", curRecipes.size());
            curCat.add("files", chunkFiles);
            categoryJson.add(curCat);
            recipeTotal += curRecipes.size();
            curCat = null;
            curRecipes = List.of();
        }
        return Math.max(done, 1);
    }

    private <T> void startCategory(IRecipeCategory<T> category) {
        String uid = category.getRecipeType().getUid().toString();
        curCat = new JsonObject();
        curCat.addProperty("uid", uid);
        curCat.addProperty("recipe_class", category.getRecipeType().getRecipeClass().getName());
        try {
            curCat.addProperty("title", category.getTitle().getString());
        } catch (Throwable t) {
            error("category " + uid + " title", t);
        }
        JsonArray catalysts = new JsonArray();
        try {
            recipes.createRecipeCatalystLookup(category.getRecipeType()).includeHidden().get()
                    .filter(java.util.Objects::nonNull).forEach(i -> catalysts.add(Ingredients.toJson(runtime, i)));
        } catch (Throwable t) {
            error("category " + uid + " catalysts", t);
        }
        curCat.add("catalysts", catalysts);
        try {
            curRecipes = recipes.createRecipeLookup(category.getRecipeType()).includeHidden().get().collect(Collectors.toList());
        } catch (Throwable t) {
            error("category " + uid + " recipes", t);
            curRecipes = List.of();
        }
        recipeIdx = 0;
        chunkNo = 0;
        chunk = new JsonArray();
        chunkFiles = new JsonArray();
    }

    private void flushRecipeChunk() throws IOException {
        String uid = ExportUtil.safeName(categories.get(catIdx).getRecipeType().getUid().toString());
        String name = "recipes/" + uid + "." + chunkNo++ + ".json";
        JsonObject o = new JsonObject();
        o.addProperty("category", categories.get(catIdx).getRecipeType().getUid().toString());
        o.add("recipes", chunk);
        ExportUtil.writeJson(outDir.resolve(name), o);
        chunkFiles.add(name);
        chunk = new JsonArray();
    }

    @SuppressWarnings("unchecked")
    private <T> void exportOne(IRecipeCategory<?> rawCategory, Object rawRecipe) {
        IRecipeCategory<T> category = (IRecipeCategory<T>) rawCategory;
        T recipe = (T) rawRecipe;
        String where = "recipe " + category.getRecipeType().getUid() + " #" + recipeIdx;
        JsonObject r = new JsonObject();
        r.addProperty("index", recipeIdx);
        try {
            ResourceLocation id = category.getRegistryName(recipe);
            if (id != null) r.addProperty("id", id.toString());
        } catch (Throwable t) {
            error(where + " id", t);
        }
        try {
            List<ResourceLocation> sources = category.getSourceRecipeIds(recipe);
            if (sources != null && !sources.isEmpty()) {
                JsonArray a = new JsonArray();
                sources.forEach(s -> a.add(s.toString()));
                r.add("source_ids", a);
            }
        } catch (Throwable t) {
            // optional, ignore
        }
        JsonArray slots = null;
        try {
            Optional<IRecipeLayoutDrawable<T>> layout = recipes.createRecipeLayoutDrawable(category, recipe, emptyFocus);
            if (layout.isPresent()) {
                slots = new JsonArray();
                for (IRecipeSlotView view : layout.get().getRecipeSlotsView().getSlotViews()) {
                    slots.add(slotJson(view));
                }
            }
        } catch (Throwable t) {
            error(where + " layout", t);
            slots = null;
        }
        if (slots == null) {
            try {
                slots = fallbackSlots(category, recipe);
                r.addProperty("fallback", true);
                fallbackCount++;
            } catch (Throwable t) {
                error(where + " fallback", t);
                r.addProperty("failed", true);
                slots = new JsonArray();
            }
        }
        r.add("slots", slots);
        chunk.add(r);
    }

    private JsonObject slotJson(IRecipeSlotView view) {
        JsonObject s = new JsonObject();
        s.addProperty("role", view.getRole().name());
        view.getSlotName().ifPresent(n -> s.addProperty("name", n));
        view.getTagKey().ifPresent(t -> {
            JsonObject tag = new JsonObject();
            tag.addProperty("registry", t.registry().location().toString());
            tag.addProperty("id", t.location().toString());
            s.add("tag", tag);
        });
        List<ITypedIngredient<?>> all = view.getAllIngredientsList();
        JsonArray alts = new JsonArray();
        int empty = 0;
        for (ITypedIngredient<?> ing : all) {
            // JEI lists empty positions (e.g. an optional grindstone slot) as null.
            if (ing == null) { empty++; continue; }
            if (alts.size() >= MAX_ALTERNATIVES) break;
            alts.add(Ingredients.toJson(runtime, ing));
        }
        if (empty > 0) s.addProperty("empty_alternatives", empty);
        s.add("alternatives", alts);
        if (all.size() - empty > alts.size()) s.addProperty("alternatives_total", all.size() - empty);
        return s;
    }

    private <T> JsonArray fallbackSlots(IRecipeCategory<T> category, T recipe) {
        IIngredientSupplier sup = recipes.getRecipeIngredients(category, recipe);
        JsonArray slots = new JsonArray();
        for (RecipeIngredientRole role : RecipeIngredientRole.values()) {
            for (ITypedIngredient<?> ing : sup.getIngredients(role)) {
                if (ing == null) continue;
                JsonObject s = new JsonObject();
                s.addProperty("role", role.name());
                JsonArray alts = new JsonArray();
                alts.add(Ingredients.toJson(runtime, ing));
                s.add("alternatives", alts);
                slots.add(s);
            }
        }
        return slots;
    }

    // ---- registries -------------------------------------------------------------------------

    private int stepItems() throws IOException {
        if (itemList == null) {
            itemList = BuiltInRegistries.ITEM.holders().sorted(Comparator.comparing(h -> h.key().location().toString())).collect(Collectors.toList());
            itemTotal = itemList.size();
            itemTabs = creativeTabs();
            rows = new JsonArray();
            rowChunk = 0;
            return 1;
        }
        int done = 0;
        while (itemIdx < itemList.size() && done < MAX_ROWS_PER_TICK) {
            Holder.Reference<Item> h = itemList.get(itemIdx++);
            done++;
            try {
                JsonObject o = new JsonObject();
                ResourceLocation id = h.key().location();
                o.addProperty("id", id.toString());
                o.addProperty("name", h.value().getDescription().getString());
                o.addProperty("mod", id.getNamespace());
                o.add("tags", tagsJson(h));
                TreeSet<String> tabs = itemTabs.get(h.value());
                JsonArray ta = new JsonArray();
                if (tabs != null) tabs.forEach(ta::add);
                o.add("creative_tabs", ta);
                rows.add(o);
            } catch (Throwable t) {
                error("item " + h.key().location(), t);
            }
            if (rows.size() >= ROWS_PER_CHUNK) flushRows("items");
        }
        if (itemIdx >= itemList.size()) {
            flushRows("items");
            phase = Phase.FLUIDS;
        }
        return Math.max(done, 1);
    }

    private int stepFluids() throws IOException {
        if (fluidList == null) {
            fluidList = BuiltInRegistries.FLUID.holders().sorted(Comparator.comparing(h -> h.key().location().toString())).collect(Collectors.toList());
            fluidTotal = fluidList.size();
            rows = new JsonArray();
            rowChunk = 0;
            return 1;
        }
        int done = 0;
        while (fluidIdx < fluidList.size() && done < MAX_ROWS_PER_TICK) {
            Holder.Reference<Fluid> h = fluidList.get(fluidIdx++);
            done++;
            Fluid f = h.value();
            if (f == Fluids.EMPTY) continue;
            try {
                JsonObject o = new JsonObject();
                ResourceLocation id = h.key().location();
                o.addProperty("id", id.toString());
                o.addProperty("name", f.getFluidType().getDescription().getString());
                o.addProperty("mod", id.getNamespace());
                o.addProperty("source", f.isSource(f.defaultFluidState()));
                o.add("tags", tagsJson(h));
                rows.add(o);
            } catch (Throwable t) {
                error("fluid " + h.key().location(), t);
            }
        }
        if (fluidIdx >= fluidList.size()) {
            flushRows("fluids");
            phase = Phase.LOOT;
        }
        return Math.max(done, 1);
    }

    private void flushRows(String kind) throws IOException {
        if (rows.size() == 0 && rowChunk > 0) return;
        JsonObject o = new JsonObject();
        o.add(kind, rows);
        ExportUtil.writeJson(outDir.resolve("registries/" + kind + "." + rowChunk++ + ".json"), o);
        rows = new JsonArray();
    }

    private static JsonArray tagsJson(Holder.Reference<?> h) {
        JsonArray a = new JsonArray();
        h.tags().map(t -> t.location().toString()).sorted().forEach(a::add);
        return a;
    }

    private static Map<Item, TreeSet<String>> creativeTabs() {
        Map<Item, TreeSet<String>> map = new HashMap<>();
        try {
            Minecraft mc = Minecraft.getInstance();
            if (mc.level == null || mc.getConnection() == null) return map;
            CreativeModeTabs.tryRebuildTabContents(mc.getConnection().enabledFeatures(), true, mc.level.registryAccess());
            for (CreativeModeTab tab : CreativeModeTabs.allTabs()) {
                if (tab.getType() != CreativeModeTab.Type.CATEGORY) continue;
                ResourceLocation tabId = BuiltInRegistries.CREATIVE_MODE_TAB.getKey(tab);
                if (tabId == null) continue;
                for (ItemStack s : tab.getDisplayItems()) {
                    map.computeIfAbsent(s.getItem(), k -> new TreeSet<>()).add(tabId.toString());
                }
            }
        } catch (Throwable t) {
            QuestgenExport.LOGGER.warn("could not read creative tabs: {}", t.toString());
        }
        return map;
    }

    // ---- loot tables ------------------------------------------------------------------------

    private int stepLoot() throws IOException {
        MinecraftServer server = Minecraft.getInstance().getSingleplayerServer();
        if (lootKeys == null) {
            rows = new JsonArray();
            rowChunk = 0;
            if (server == null) {
                lootNote = "skipped: not in a singleplayer world (no integrated server)";
                lootKeys = List.of();
            } else {
                lootKeys = new ArrayList<>(server.reloadableRegistries().getKeys(Registries.LOOT_TABLE));
                lootKeys.sort(Comparator.naturalOrder());
            }
            lootTotal = lootKeys.size();
            return 1;
        }
        int done = 0;
        if (server != null) {
            Registry<LootTable> reg = server.reloadableRegistries().get().registryOrThrow(Registries.LOOT_TABLE);
            RegistryOps<JsonElement> ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
            while (lootIdx < lootKeys.size() && done < MAX_ROWS_PER_TICK / 4) {
                ResourceLocation id = lootKeys.get(lootIdx++);
                done++;
                try {
                    LootTable table = reg.get(id);
                    if (table == null) continue;
                    JsonElement json = LootTable.DIRECT_CODEC.encodeStart(ops, table).getOrThrow();
                    JsonObject o = LootWalker.summarize(id.toString(), json);
                    rows.add(o);
                } catch (Throwable t) {
                    error("loot table " + id, t);
                }
                if (rows.size() >= 500) flushRows("loot");
            }
        }
        if (lootIdx >= lootKeys.size()) {
            flushRows("loot");
            phase = Phase.FINISH;
        }
        return Math.max(done, 1);
    }

    // ---- meta -------------------------------------------------------------------------------

    private void finish() throws IOException {
        if (errors.size() > 0) {
            JsonObject e = new JsonObject();
            e.addProperty("total", errorCount);
            e.add("errors", errors);
            ExportUtil.writeJson(outDir.resolve("errors.json"), e);
        }
        List<IModInfo> mods = new ArrayList<>(ModList.get().getMods());
        mods.sort(Comparator.comparing(IModInfo::getModId));
        JsonArray modArr = new JsonArray();
        List<String> sigEntries = new ArrayList<>();
        String neo = "?";
        for (IModInfo m : mods) {
            JsonObject o = new JsonObject();
            o.addProperty("id", m.getModId());
            o.addProperty("version", m.getVersion().toString());
            modArr.add(o);
            sigEntries.add(m.getModId() + ":" + m.getVersion());
            if (m.getModId().equals("neoforge")) neo = m.getVersion().toString();
        }
        JsonObject meta = new JsonObject();
        meta.addProperty("format", FORMAT);
        meta.addProperty("minecraft", net.minecraft.SharedConstants.getCurrentVersion().getName());
        meta.addProperty("loader", "neoforge");
        meta.addProperty("neoforge", neo);
        meta.addProperty("jei", jeiVersion);
        meta.add("mods", modArr);
        meta.addProperty("signature", ExportUtil.signature(sigEntries));
        meta.addProperty("jar_signature", jarSignature());
        JsonObject counts = new JsonObject();
        counts.addProperty("categories", categories.size());
        counts.addProperty("recipes", recipeTotal);
        counts.addProperty("recipes_fallback", fallbackCount);
        counts.addProperty("items", itemTotal);
        counts.addProperty("fluids", fluidTotal);
        counts.addProperty("loot_tables", lootTotal);
        meta.add("counts", counts);
        if (lootNote != null) meta.addProperty("loot_note", lootNote);
        meta.addProperty("started", started.toString());
        meta.addProperty("finished", Instant.now().toString());
        meta.addProperty("errors", errorCount);
        ExportUtil.writeJson(outDir.resolve("meta.json"), meta);
        Files.writeString(outDir.resolve("done"), Instant.now().toString() + "\n");
    }

    /**
     * Signature of the mods folder: sha256 of sorted "filename:size" of top-level jars, ignoring dev tooling
     * (mc-mcp, spark, this exporter). tools/local/export_check.py computes the same value for --check.
     */
    private static String jarSignature() {
        List<String> entries = new ArrayList<>();
        File[] files = FMLPaths.MODSDIR.get().toFile().listFiles();
        if (files != null) {
            for (File f : files) {
                String n = f.getName();
                if (!f.isFile() || !n.endsWith(".jar")) continue;
                String lower = n.toLowerCase();
                if (lower.startsWith("mcmcp") || lower.startsWith("spark") || lower.startsWith("questgen-export")) continue;
                entries.add(n + ":" + f.length());
            }
        }
        return ExportUtil.signature(entries);
    }

    private static JsonObject wrap(String key, JsonElement value) {
        JsonObject o = new JsonObject();
        o.add(key, value);
        return o;
    }
}

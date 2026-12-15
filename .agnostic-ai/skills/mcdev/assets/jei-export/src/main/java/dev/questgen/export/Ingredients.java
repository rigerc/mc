package dev.questgen.export;

import com.google.gson.JsonObject;
import mezz.jei.api.ingredients.IIngredientHelper;
import mezz.jei.api.ingredients.ITypedIngredient;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.item.ItemStack;
import net.neoforged.neoforge.fluids.FluidStack;

/** Serialises JEI ingredients (items, fluids, anything else) to JSON. */
final class Ingredients {
    private Ingredients() {}

    static JsonObject toJson(IJeiRuntime runtime, ITypedIngredient<?> typed) {
        JsonObject j = new JsonObject();
        Object o = typed.getIngredient();
        j.addProperty("type", typed.getType().getUid());
        try {
            if (o instanceof ItemStack s) {
                j.addProperty("id", BuiltInRegistries.ITEM.getKey(s.getItem()).toString());
                j.addProperty("count", s.getCount());
                if (!s.getComponentsPatch().isEmpty()) j.addProperty("components", s.getComponentsPatch().toString());
            } else if (o instanceof FluidStack f) {
                j.addProperty("id", BuiltInRegistries.FLUID.getKey(f.getFluid()).toString());
                j.addProperty("amount", f.getAmount());
                if (!f.getComponentsPatch().isEmpty()) j.addProperty("components", f.getComponentsPatch().toString());
            } else {
                describeOther(runtime, typed, j);
            }
        } catch (Throwable t) {
            j.addProperty("error", t.toString());
        }
        return j;
    }

    private static <V> void describeOther(IJeiRuntime runtime, ITypedIngredient<V> typed, JsonObject j) {
        V ing = typed.getIngredient();
        j.addProperty("string", String.valueOf(ing));
        try {
            IIngredientHelper<V> helper = runtime.getIngredientManager().getIngredientHelper(typed.getType());
            j.addProperty("id", helper.getResourceLocation(ing).toString());
            long amount = helper.getAmount(ing);
            if (amount != 0) j.addProperty("amount", amount);
        } catch (Throwable t) {
            // no helper info; the plain string is all we have
        }
    }
}

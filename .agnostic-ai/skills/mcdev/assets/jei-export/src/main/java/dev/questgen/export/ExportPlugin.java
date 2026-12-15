package dev.questgen.export;

import mezz.jei.api.IModPlugin;
import mezz.jei.api.JeiPlugin;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.resources.ResourceLocation;

/** Captures the JEI runtime; the export itself is started by {@link QuestgenExport}. */
@JeiPlugin
public class ExportPlugin implements IModPlugin {
    @Override
    public ResourceLocation getPluginUid() {
        return ResourceLocation.fromNamespaceAndPath(QuestgenExport.MOD_ID, "export");
    }

    @Override
    public void onRuntimeAvailable(IJeiRuntime jeiRuntime) {
        QuestgenExport.runtime = jeiRuntime;
        QuestgenExport.LOGGER.info("JEI runtime available");
    }

    @Override
    public void onRuntimeUnavailable() {
        QuestgenExport.runtime = null;
    }
}

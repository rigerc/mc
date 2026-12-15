package dev.questgen.export;

import com.mojang.brigadier.Command;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.client.Minecraft;
import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.RegisterClientCommandsEvent;
import net.neoforged.neoforge.common.NeoForge;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Dev-only client mod. Exports what JEI shows to {@code <gameDir>/questgen-export/}.
 * Starts once in a world with the JEI runtime up when {@code <gameDir>/questgen-export.request} says export=true
 * (or {@code -Dquestgen.export=true}), or by hand with {@code /questgen export}.
 * quit=true (or {@code -Dquestgen.quit=true}) closes the game after the export.
 */
@Mod(value = QuestgenExport.MOD_ID, dist = Dist.CLIENT)
public class QuestgenExport {
    public static final String MOD_ID = "questgen_export";
    public static final Logger LOGGER = LoggerFactory.getLogger("questgen-export");

    static volatile IJeiRuntime runtime;
    private static ExportJob job;
    private static boolean autoDone;
    private static int worldTicks;

    public QuestgenExport() {
        NeoForge.EVENT_BUS.addListener(QuestgenExport::onClientTick);
        NeoForge.EVENT_BUS.addListener(QuestgenExport::onCommands);
    }

    private static java.util.Properties request;

    /** {@code <gameDir>/questgen-export.request}: a properties file (export=true, quit=true) written by mcdev. */
    static java.nio.file.Path requestFile() {
        return net.neoforged.fml.loading.FMLPaths.GAMEDIR.get().resolve("questgen-export.request");
    }

    private static boolean flag(String name) {
        if (Boolean.parseBoolean(System.getProperty(name, "false"))) return true;
        if (request == null) {
            request = new java.util.Properties();
            java.nio.file.Path f = requestFile();
            if (java.nio.file.Files.isRegularFile(f)) {
                try (java.io.Reader r = java.nio.file.Files.newBufferedReader(f)) {
                    request.load(r);
                    LOGGER.info("Export requested by {}: {}", f, request);
                } catch (java.io.IOException e) {
                    LOGGER.warn("Could not read {}", f, e);
                }
            }
        }
        String key = name.startsWith("questgen.") ? name.substring("questgen.".length()) : name;
        return Boolean.parseBoolean(request.getProperty(key, "false"));
    }

    private static void onCommands(RegisterClientCommandsEvent event) {
        event.getDispatcher().register(Commands.literal("questgen")
                .then(Commands.literal("export").executes(ctx -> {
                    String msg = start();
                    ctx.getSource().sendSuccess(() -> Component.literal("[questgen] " + msg), false);
                    return Command.SINGLE_SUCCESS;
                })));
    }

    /** Returns a human readable status; starts the job if possible. */
    private static String start() {
        Minecraft mc = Minecraft.getInstance();
        if (job != null) return "export already running: " + job.progress();
        if (runtime == null) return "JEI runtime is not available yet (join a world and wait for JEI to load)";
        if (mc.level == null || mc.player == null) return "join a world first";
        String jei = ModList.get().getModContainerById("jei").map(c -> c.getModInfo().getVersion().toString()).orElse("?");
        if (!jei.startsWith("19.")) {
            LOGGER.error("Unsupported JEI version {} (this exporter targets JEI 19.x); refusing to export", jei);
            return "unsupported JEI version " + jei + " (needs 19.x)";
        }
        try {
            job = new ExportJob(runtime, jei);
        } catch (RuntimeException e) {
            LOGGER.error("Could not start export", e);
            return "could not start export: " + e;
        }
        LOGGER.info("Export started into {}", job.outDir());
        return "export started into " + job.outDir();
    }

    private static void onClientTick(ClientTickEvent.Post event) {
        Minecraft mc = Minecraft.getInstance();
        if (job == null) {
            if (flag("questgen.export") && !autoDone && runtime != null && mc.level != null && mc.player != null) {
                // Give the world and JEI a moment to settle after joining.
                if (++worldTicks >= 100) {
                    autoDone = true;
                    // One request, one export: later launches of the dev instance play normally.
                    try { java.nio.file.Files.deleteIfExists(requestFile()); } catch (java.io.IOException ignored) { }
                    LOGGER.info(start());
                }
            }
            return;
        }
        if (runtime == null) {
            LOGGER.error("JEI runtime went away (left the world?); export aborted without a done marker");
            job = null;
            return;
        }
        try {
            if (job.tick()) {
                LOGGER.info("Export finished: {}", job.progress());
                job = null;
                if (flag("questgen.quit")) mc.stop();
            }
        } catch (Throwable t) {
            LOGGER.error("Export failed; no done marker written", t);
            job = null;
            if (flag("questgen.quit")) mc.stop();
        }
    }
}

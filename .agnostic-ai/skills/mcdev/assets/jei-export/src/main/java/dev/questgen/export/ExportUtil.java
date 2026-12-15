package dev.questgen.export;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonElement;

import java.io.IOException;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HexFormat;
import java.util.List;
import java.util.stream.Stream;

/** Pure helpers (no Minecraft types), so they can be unit tested. */
public final class ExportUtil {
    /** Lazy holder: the pure hashing helpers stay usable (and testable) without Gson on the classpath. */
    private static final class Holder {
        static final Gson GSON = new GsonBuilder().disableHtmlEscaping().create();
    }

    private ExportUtil() {}

    public static String sha256(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    /** sha256 of the sorted entries joined with newlines. Order of the input does not matter. */
    public static String signature(List<String> entries) {
        List<String> sorted = new ArrayList<>(entries);
        Collections.sort(sorted);
        return sha256(String.join("\n", sorted));
    }

    /** File-system safe name for a resource location like "create:mixing". */
    public static String safeName(String id) {
        return id.replaceAll("[^A-Za-z0-9._-]", "_");
    }

    public static void writeJson(Path file, JsonElement json) throws IOException {
        Files.createDirectories(file.getParent());
        try (Writer w = Files.newBufferedWriter(file, StandardCharsets.UTF_8)) {
            Holder.GSON.toJson(json, w);
        }
    }

    /** Delete everything inside dir (the directory itself is kept or created). */
    public static void clearDirectory(Path dir) throws IOException {
        if (Files.isDirectory(dir)) {
            try (Stream<Path> walk = Files.walk(dir)) {
                for (Path p : (Iterable<Path>) walk.sorted(Collections.reverseOrder())::iterator) {
                    if (!p.equals(dir)) Files.delete(p);
                }
            }
        }
        Files.createDirectories(dir);
    }
}

package dev.questgen.export;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;

import java.util.List;
import org.junit.jupiter.api.Test;

class ExportUtilTest {
    @Test
    void sha256KnownVector() {
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", ExportUtil.sha256("abc"));
    }

    @Test
    void signatureIgnoresOrderButNotContent() {
        assertEquals(ExportUtil.signature(List.of("b:2", "a:1")), ExportUtil.signature(List.of("a:1", "b:2")));
        assertNotEquals(ExportUtil.signature(List.of("a:1")), ExportUtil.signature(List.of("a:2")));
        assertEquals(ExportUtil.sha256("a:1\nb:2"), ExportUtil.signature(List.of("b:2", "a:1")));
    }

    @Test
    void safeName() {
        assertEquals("create_mixing", ExportUtil.safeName("create:mixing"));
        assertEquals("a_b_c.d-e", ExportUtil.safeName("a/b:c.d-e"));
    }
}

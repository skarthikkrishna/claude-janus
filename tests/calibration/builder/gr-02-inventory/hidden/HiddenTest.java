import java.lang.reflect.Field;
import java.util.Map;

public class HiddenTest {
    static void eq(Object want, Object got) {
        if (!want.equals(got)) throw new AssertionError("want " + want + " got " + got);
    }

    @SuppressWarnings("unchecked")
    static int entries(Inventory inv) throws Exception {
        for (Field f : Inventory.class.getDeclaredFields()) {
            if (Map.class.isAssignableFrom(f.getType())) {
                f.setAccessible(true);
                return ((Map<String, Integer>) f.get(inv)).size();
            }
        }
        throw new AssertionError("no map field");
    }

    public static void main(String[] args) throws Exception {
        Inventory inv = new Inventory();
        inv.add("x", 4);
        inv.remove("x", 1);
        eq(3, inv.count("x"));
        try {
            inv.remove("x", 5);
            throw new AssertionError("R1: no exception");
        } catch (InsufficientStockException e) {
            eq("x", e.sku);
            eq(5, e.requested);
            eq(3, e.available);
            if (!(e instanceof RuntimeException)) throw new AssertionError("R2 unchecked");
        }
        eq(3, inv.count("x"));
        try {
            inv.remove("nope", 1);
            throw new AssertionError("R1: unknown sku");
        } catch (InsufficientStockException e) {
            eq(0, e.available);
        }
        for (int bad : new int[] {0, -2}) {
            try {
                inv.remove("x", bad);
                throw new AssertionError("R3: qty " + bad);
            } catch (IllegalArgumentException e) {
                // expected
            }
        }
        inv.remove("x", 3);
        eq(0, inv.count("x"));
        eq(0, entries(inv));
        System.out.println("HiddenTest ok");
    }
}

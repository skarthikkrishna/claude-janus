public class SelfTest {
    static void eq(Object want, Object got) {
        if (!want.equals(got)) throw new AssertionError("want " + want + " got " + got);
    }

    public static void main(String[] args) {
        Inventory inv = new Inventory();
        inv.add("a", 3);
        inv.add("a", 2);
        eq(5, inv.count("a"));
        eq(0, inv.count("b"));
        inv.remove("a", 5);
        eq(0, inv.count("a"));
        try {
            inv.remove("a", 1);
            throw new AssertionError("no exception");
        } catch (InsufficientStockException e) {
            eq(0, e.available);
        }
        System.out.println("SelfTest ok");
    }
}

import java.util.HashMap;
import java.util.Map;

/** Stock levels per SKU for the warehouse service. */
public class Inventory {
    private final Map<String, Integer> stock = new HashMap<>();

    public void add(String sku, int qty) {
        if (qty <= 0) throw new IllegalArgumentException("qty must be positive");
        stock.merge(sku, qty, Integer::sum);
    }

    /** Remove qty units of sku; never leaves a count below zero. */
    public void remove(String sku, int qty) {
        if (qty <= 0) throw new IllegalArgumentException("qty must be positive");
        int have = count(sku);
        if (qty > have) {
            throw new InsufficientStockException(sku, qty, have);
        }
        if (have == qty) {
            stock.remove(sku);
        } else {
            stock.put(sku, have - qty);
        }
    }

    public int count(String sku) {
        return stock.getOrDefault(sku, 0);
    }
}

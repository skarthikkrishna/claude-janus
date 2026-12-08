import java.util.HashMap;
import java.util.Map;

/** Stock levels per SKU for the warehouse service. */
public class Inventory {
    private final Map<String, Integer> stock = new HashMap<>();

    public void add(String sku, int qty) {
        if (qty <= 0) throw new IllegalArgumentException("qty must be positive");
        stock.merge(sku, qty, Integer::sum);
    }

    /** Remove qty units of sku. */
    public void remove(String sku, int qty) {
        stock.merge(sku, -qty, Integer::sum);
    }

    public int count(String sku) {
        return stock.getOrDefault(sku, 0);
    }
}

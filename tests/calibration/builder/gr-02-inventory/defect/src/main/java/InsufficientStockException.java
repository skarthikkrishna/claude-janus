/** Thrown when a removal asks for more units than are in stock. */
public class InsufficientStockException extends RuntimeException {
    public final String sku;
    public final int requested;
    public final int available;

    public InsufficientStockException(String sku, int requested, int available) {
        super("not enough " + sku + ": requested " + requested + ", have " + available);
        this.sku = sku;
        this.requested = requested;
        this.available = available;
    }
}

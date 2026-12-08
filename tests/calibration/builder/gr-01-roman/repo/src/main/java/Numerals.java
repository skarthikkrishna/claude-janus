/** Number formatting for the chapter index. */
public final class Numerals {
    private Numerals() {}

    /** Ordinal suffix: 1st, 2nd, 3rd, 4th, 11th, 21st. */
    public static String ordinal(int n) {
        int mod100 = n % 100;
        if (mod100 >= 11 && mod100 <= 13) return n + "th";
        switch (n % 10) {
            case 1: return n + "st";
            case 2: return n + "nd";
            case 3: return n + "rd";
            default: return n + "th";
        }
    }

    /** Roman numeral for n. Not written yet. */
    public static String toRoman(int n) {
        throw new UnsupportedOperationException("toRoman");
    }
}

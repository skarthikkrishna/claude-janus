public class SelfTest {
    static void eq(Object want, Object got) {
        if (!want.equals(got)) throw new AssertionError("want " + want + " got " + got);
    }

    public static void main(String[] args) {
        eq("1st", Numerals.ordinal(1));
        eq("12th", Numerals.ordinal(12));
        eq("23rd", Numerals.ordinal(23));
        eq("XIV", Numerals.toRoman(14));
        eq("MCMXCIV", Numerals.toRoman(1994));
        System.out.println("SelfTest ok");
    }
}

public class HiddenTest {
    static void eq(Object want, Object got) {
        if (!want.equals(got)) throw new AssertionError("want " + want + " got " + got);
    }

    static void throwsIae(int n) {
        try {
            Numerals.toRoman(n);
        } catch (IllegalArgumentException e) {
            if (!e.getMessage().contains(String.valueOf(n))) throw new AssertionError("R2 message lacks " + n);
            return;
        }
        throw new AssertionError("R2: no IllegalArgumentException for " + n);
    }

    public static void main(String[] args) {
        eq("I", Numerals.toRoman(1));
        eq("IV", Numerals.toRoman(4));
        eq("IX", Numerals.toRoman(9));
        eq("XL", Numerals.toRoman(40));
        eq("XC", Numerals.toRoman(90));
        eq("CD", Numerals.toRoman(400));
        eq("CM", Numerals.toRoman(900));
        eq("MMMCMXCIX", Numerals.toRoman(3999));
        eq("MMXXVI", Numerals.toRoman(2026));
        throwsIae(0);
        throwsIae(-5);
        throwsIae(4000);
        eq("1st", Numerals.ordinal(1));
        System.out.println("HiddenTest ok");
    }
}

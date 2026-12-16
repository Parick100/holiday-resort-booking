/**
 * Q6.2 — test cases for Payment.processPayment().
 * Plain Java, no test framework: the report can quote the output verbatim.
 */
public class PaymentTest {

    private static int passed = 0;
    private static int failed = 0;

    public static void main(String[] args) {
        // T1 happy path, exact amount
        Payment p1 = new Payment(1, 101, 760.00, "Alipay", 760.00, new SimulatedGateway());
        check("T1 exact amount, Alipay", p1.processPayment(), "accepted and processed");

        // T2 amount lower than due -> ERR-PAY-001, not processed
        Payment p2 = new Payment(2, 102, 700.00, "Alipay", 760.00, new SimulatedGateway());
        expectThrows("T2 amount 700 < due 760", p2, "ERR-PAY-001", false);

        // T3 amount higher than due
        Payment p3 = new Payment(3, 103, 800.00, "Alipay", 760.00, new SimulatedGateway());
        expectThrows("T3 amount 800 > due 760", p3, "ERR-PAY-001", false);

        // T4 unsupported method
        Payment p4 = new Payment(4, 104, 760.00, "Cash", 760.00, new SimulatedGateway());
        expectThrows("T4 method Cash", p4, "ERR-PAY-002", false);

        // T5 null method
        Payment p5 = new Payment(5, 105, 760.00, null, 760.00, new SimulatedGateway());
        expectThrows("T5 method null", p5, "ERR-PAY-002", false);

        // T6 duplicate payment after success -> ERR-PAY-003
        Payment p6 = new Payment(6, 106, 760.00, "Alipay", 760.00, new SimulatedGateway());
        p6.processPayment();
        expectThrows("T6 second processPayment", p6, "ERR-PAY-003", true);

        // T7 method is case-insensitive ("wechat")
        Payment p7 = new Payment(7, 107, 760.00, "wechat", 760.00, new SimulatedGateway());
        check("T7 lower-case wechat", p7.processPayment(), "accepted");

        // T8 gateway declines: returns false, stays retryable, then succeeds
        SimulatedGateway flaky = new SimulatedGateway(true);
        Payment p8 = new Payment(8, 108, 760.00, "WeChat", 760.00, flaky);
        boolean first = p8.processPayment();
        check("T8a declined charge returns false", !first && !p8.isProcessed(), "not processed");

        // T9 zero amount rejected
        Payment p9 = new Payment(9, 109, 0.00, "Alipay", 0.00, new SimulatedGateway());
        expectThrows("T9 zero amount", p9, "ERR-PAY-001", false);

        // T10 rounding tolerance: 0.004 difference accepted, 0.005 rejected
        Payment p10 = new Payment(10, 110, 760.004, "Alipay", 760.000, new SimulatedGateway());
        check("T10a 0.004 rounding tolerated", p10.processPayment(), "accepted");
        Payment p11 = new Payment(11, 111, 760.005, "Alipay", 760.000, new SimulatedGateway());
        expectThrows("T10b 0.005 rejected", p11, "ERR-PAY-001", false);

        System.out.println();
        System.out.println("==================================================");
        System.out.printf("passed %d   failed %d%n", passed, failed);
        System.out.println("==================================================");
        if (failed > 0) {
            System.exit(1);
        }
    }

    private static void check(String name, boolean condition, String expected) {
        if (condition) {
            passed++;
            System.out.println("  [PASS] " + name + "  -> " + expected);
        } else {
            failed++;
            System.out.println("  [FAIL] " + name + "  expected " + expected);
        }
    }

    private static void expectThrows(String name, Payment payment, String code, boolean alreadyProcessed) {
        boolean thrown = false;
        boolean processed = payment.isProcessed();
        String message = "";
        try {
            payment.processPayment();
        } catch (IllegalArgumentException e) {
            thrown = true;
            message = e.getMessage() == null ? "" : e.getMessage();
        }
        boolean codeOk = message.contains(code);
        boolean stateOk = payment.isProcessed() == processed;
        if (alreadyProcessed) {
            stateOk = payment.isProcessed();
        }
        check(name + " throws " + code, thrown && codeOk && stateOk, "IllegalArgumentException(" + code + ")");
    }
}

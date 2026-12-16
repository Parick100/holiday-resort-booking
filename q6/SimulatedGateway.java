/** Development adapter: accepts every charge unless told to fail. */
public class SimulatedGateway implements PaymentGateway {

    private final boolean fail;
    private int calls;

    public SimulatedGateway() {
        this(false);
    }

    public SimulatedGateway(boolean fail) {
        this.fail = fail;
    }

    @Override
    public boolean charge(int bookingId, double amount, String method) {
        calls++;
        return !fail;
    }

    public int calls() {
        return calls;
    }
}

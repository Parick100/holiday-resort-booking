/** Outbound port: the only place the domain touches a payment provider. */
public interface PaymentGateway {
    boolean charge(int bookingId, double amount, String method);
}

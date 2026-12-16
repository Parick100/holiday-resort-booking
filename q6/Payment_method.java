// Payment.processPayment() --- validate before charging; the full class is in the repository.
    /** Template constructor: the amount is also treated as the amount due. */
    public Payment(int paymentID, int bookingID, double amount, String paymentMethod) {
        this(paymentID, bookingID, amount, paymentMethod, amount, new SimulatedGateway());
    }

    /** Production constructor: the amount due comes from the booking. */
    public Payment(int paymentID, int bookingID, double amount, String paymentMethod,
                   double dueAmount, PaymentGateway gateway) {
        this.paymentID = paymentID;
        this.bookingID = bookingID;
        this.amount = amount;
        this.paymentMethod = paymentMethod;
        this.isProcessed = false;
        this.dueAmount = dueAmount;
        this.gateway = gateway;
    }

    /**
     * Q6.1 — validate, then charge once.
     *
     * @return true when the gateway accepted the charge
     * @throws IllegalArgumentException with the ERR-PAY code in the message
     */
    public boolean processPayment() throws IllegalArgumentException {
        if (isProcessed) {
            throw new IllegalArgumentException("ERR-PAY-003: this payment is already processed");
        }
        if (paymentMethod == null || paymentMethod.trim().isEmpty()) {
            throw new IllegalArgumentException("ERR-PAY-002: payment method is required");
        }
        String method = paymentMethod.trim().toLowerCase();
        if (!method.equals("alipay") && !method.equals("wechat")) {
            throw new IllegalArgumentException(
                    "ERR-PAY-002: only Alipay or Wechat is accepted, got " + paymentMethod);
        }
        if (!Double.isFinite(amount) || amount <= 0) {
            throw new IllegalArgumentException("ERR-PAY-001: amount must be positive");
        }
        long amountCents = Math.round(amount * 100);        // compare to the cent, not to a double
        long dueCents = Math.round(dueAmount * 100);
        if (amountCents != dueCents) {
            throw new IllegalArgumentException(String.format(
                    "ERR-PAY-001: amount %.2f does not match the amount due %.2f", amount, dueAmount));
        }
        boolean accepted = gateway.charge(bookingID, amount, method);
        this.isProcessed = accepted;                        // a failed charge stays retryable
        return accepted;
    }

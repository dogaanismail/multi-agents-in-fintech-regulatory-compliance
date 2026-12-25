package org.banksolution.entity;

import jakarta.persistence.*;
import lombok.*;
import lombok.experimental.SuperBuilder;
import org.banksolution.enums.Currency;
import org.banksolution.enums.FixedSide;
import org.banksolution.enums.PaymentScheme;
import org.banksolution.enums.PaymentType;
import org.springframework.data.domain.Persistable;

import java.math.BigDecimal;
import java.util.UUID;

@Getter
@Setter
@SuperBuilder
@EqualsAndHashCode(callSuper = true)
@NoArgsConstructor
@AllArgsConstructor
@Entity(name = "payment_request")
@Table(name = "payment_request")
public class PaymentRequestEntity extends BaseEntity implements Persistable<UUID> {

    @Id
    @Column(name = "id", nullable = false, updatable = false)
    private UUID id;

    @Column(name = "idempotency_key", updatable = false)
    private String idempotencyKey;

    @Column(name = "request_fingerprint", length = 64, updatable = false)
    private String requestFingerprint;

    @Column(name = "customer_id", nullable = false)
    private UUID customerId;

    @Column(name = "source_account_id")
    private UUID sourceAccountId;

    @Column(name = "destination_account_id")
    private UUID destinationAccountId;

    @Column(name = "amount", nullable = false, precision = 19, scale = 4)
    private BigDecimal amount;

    @Column(name = "from_currency", nullable = false, length = 3)
    @Enumerated(EnumType.STRING)
    private Currency fromCurrency;

    @Column(name = "to_currency", length = 3)
    @Enumerated(EnumType.STRING)
    private Currency toCurrency;

    @Column(name = "converted_amount", precision = 19, scale = 4)
    private BigDecimal convertedAmount;

    @Column(name = "payment_type", nullable = false, length = 50)
    @Enumerated(EnumType.STRING)
    private PaymentType paymentType;

    @Column(name = "payment_scheme", nullable = false, length = 50)
    @Enumerated(EnumType.STRING)
    private PaymentScheme paymentScheme;

    @Column(name = "fixed_side", nullable = false, length = 10)
    @Enumerated(EnumType.STRING)
    private FixedSide fixedSide;

    @Column(name = "description", length = 500)
    private String description;

    @Column(name = "applied_exchange_rate", precision = 19, scale = 8)
    private BigDecimal appliedExchangeRate;

    // The id is derived from the Idempotency-Key, so Spring Data would merge (select, then update) a new payment.
    // persist makes a concurrent duplicate fail on the primary key, which IdempotentPaymentService replays.
    @Transient
    @Builder.Default
    @Getter(AccessLevel.NONE)
    @Setter(AccessLevel.NONE)
    @EqualsAndHashCode.Exclude
    private boolean newPaymentRequest = true;

    @Override
    public boolean isNew() {
        return newPaymentRequest;
    }

    @PostLoad
    @PostPersist
    void markPersisted() {
        newPaymentRequest = false;
    }
}


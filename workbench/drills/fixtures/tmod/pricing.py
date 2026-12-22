def discounted(price, rate):
    """Return price reduced by rate (0..1)."""
    return price * (1 - rate)


def total_with_tax(amount, tax_rate):
    return amount * (1 + tax_rate)

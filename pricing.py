"""Prices and generator payments for one dispatch interval."""
import numpy as np


def calculate_prices(balance, products, dt):
    # Read these duals after minimizing cost, before the dispatch tie-break.
    energy_price = balance.Pi / dt                  # $/MWh
    product_prices = {name: row.Pi for name, row in products.items()}  # $/MW/interval
    return energy_price, product_prices


def calculate_payments(output, energy_price, product_prices, quantities, dt):
    energy_payment = dt * energy_price * output
    product_payment = np.zeros(len(output))
    for name, price in product_prices.items():
        awarded_mw = np.array([q.X for q in quantities[name]])
        product_payment += price * awarded_mw
    return energy_payment, product_payment

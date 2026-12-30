"""Coins one can meet in circulation, with their diameters in mm and metals -- pure data and three questions about it.

It catches answers of the recogniser that cannot be right: a value that does not exist as a coin (5 euro is only made for
collectors), or a coin of another size. Coins no longer valid are left out: they are answered with in_use false, which is
not looked up. One pair for each version of a coin; None: its size was not verified. A currency not listed here is not checked.
Metal: C copper, Y yellow, S silver-coloured, B two metals; two letters where versions of one size differ, or it is not
clear how one would call it. Metals: from the same pages, or where these say nothing from general knowledge.
"Checked": compared in December 2026 with the page named.
"""
from decimal import Decimal

COINS = {
    # European Central Bank; checked: Wikipedia "Euro coins". 2 euro commemoratives have the normal size.
    "EUR": {"0.01": ((16.25, "C"),), "0.02": ((18.75, "C"),), "0.05": ((21.25, "C"),), "0.10": ((19.75, "Y"),),
            "0.20": ((22.25, "Y"),), "0.50": ((24.25, "Y"),),
            "1": ((23.25, "B"),), "2": ((25.75, "B"),)},
    # Bank of Russia; checked: cbr.ru catalogue of commemoratives (2, 5, 10 steel, 25), Wikipedia "Russian ruble".
    # 10 roubles: 22 = steel, plain or commemorative; 27 = two metals, also those of plated steel since 2024.
    "RUB": {"0.01": ((15.5, "S"),), "0.05": ((18.5, "S"),), "0.10": ((17.5, "Y"),), "0.50": ((19.5, "Y"),),
            "1": ((20.5, "S"),), "2": ((23.0, "S"),), "5": ((25.0, "S"),),
            "10": ((22.0, "Y"), (27.0, "B")), "25": ((27.0, "S"),)},
    # National Bank of Poland; checked: Wikipedia "Polish złoty" (up to 0.50, and 2). 2 zł: 27 = "Nordic gold" commemoratives.
    "PLN": {"0.01": ((15.5, "Y"),), "0.02": ((17.5, "Y"),), "0.05": ((19.5, "Y"),), "0.10": ((16.5, "S"),),
            "0.20": ((18.5, "S"),), "0.50": ((20.5, "S"),),
            "1": ((23.0, "S"),), "2": ((21.5, "B"), (27.0, "Y")), "5": ((24.0, "B"),)},
    # US Mint; checked: Wikipedia "Coins of the United States dollar". 1 dollar: 38.1 = Eisenhower, 1971-1978.
    "USD": {"0.01": ((19.05, "C"),), "0.05": ((21.21, "S"),), "0.10": ((17.91, "S"),), "0.25": ((24.26, "S"),),
            "0.50": ((30.61, "S"),), "1": ((26.49, "SY"), (38.1, "S"))},
    # Royal Mint; checked: Wikipedia "Coins of the pound sterling". 5 pounds is only made for collectors.
    "GBP": {"0.01": ((20.3, "C"),), "0.02": ((25.9, "C"),), "0.05": ((18.0, "S"),), "0.10": ((24.5, "S"),),
            "0.20": ((21.4, "S"),), "0.50": ((27.3, "S"),),
            "1": ((23.43, "B"),), "2": ((28.4, "B"),)},
    # Swissmint; checked: Wikipedia "Swiss franc"
    "CHF": {"0.05": ((17.15, "SY"),), "0.10": ((19.15, "S"),), "0.20": ((21.05, "S"),), "0.50": ((18.2, "S"),),
            "1": ((23.2, "S"),), "2": ((27.4, "S"),), "5": ((31.45, "S"),)},
    # Czech National Bank; checked: Wikipedia "Czech koruna"
    "CZK": {"1": ((20.0, "S"),), "2": ((21.5, "S"),), "5": ((23.0, "S"),), "10": ((24.5, "C"),), "20": ((26.0, "Y"),),
            "50": ((27.5, "B"),)},
    # Magyar Nemzeti Bank; checked: mnb.hu "Coins"; commemoratives: Wikipedia "Coins of the Hungarian forint"
    "HUF": {"5": ((21.2, "Y"),), "10": ((24.8, "S"),), "20": ((26.3, "Y"),), "50": ((27.4, "S"),),
            "100": ((23.8, "B"),), "200": ((28.3, "B"),)},
    # National Bank of Romania; checked: bnr.ro "Coins and banknotes in circulation"
    "RON": {"0.01": ((16.75, "Y"),), "0.05": ((18.25, "C"),), "0.10": ((20.5, "S"),), "0.50": ((23.75, "Y"),)},
    # Sveriges Riksbank; checked: Wikipedia "Swedish krona"
    "SEK": {"1": ((19.5, "C"),), "2": ((22.5, "C"),), "5": ((23.75, "Y"),), "10": ((20.5, "Y"),)},
    # Norges Bank; checked: Wikipedia "Norwegian krone"
    "NOK": {"1": ((21.0, "S"),), "5": ((26.0, "S"),), "10": ((24.0, "Y"),), "20": ((27.5, "Y"),)},
    # Danmarks Nationalbank; checked: Wikipedia "Danish krone"
    "DKK": {"0.50": ((21.5, "C"),), "1": ((20.25, "S"),), "2": ((24.5, "S"),), "5": ((28.5, "S"),),
            "10": ((23.35, "Y"),), "20": ((27.0, "Y"),)},
    # National Bank of Ukraine; checked: Wikipedia "Ukrainian hryvnia". 1 hryvnia: 26 = until 2016, 18.9 = since 2018.
    "UAH": {"0.10": ((16.3, "Y"),), "0.50": ((23.0, "Y"),), "1": ((18.9, "S"), (26.0, "Y")), "2": ((20.2, "S"),),
            "5": ((22.1, "S"),), "10": ((23.5, "S"),)},
    # Turkish State Mint; checked: Wikipedia "Turkish lira"
    "TRY": {"0.01": ((16.5, "Y"),), "0.05": ((17.5, "S"),), "0.10": ((18.5, "S"),), "0.25": ((20.5, "S"),),
            "0.50": ((23.85, "B"),), "1": ((26.15, "B"),), "5": ((28.15, "B"),)},
    # Royal Canadian Mint; checked: Wikipedia "Coins of the Canadian dollar" (0.05 to 1). 0.01 is no longer made, but valid.
    "CAD": {"0.01": ((19.05, "C"),), "0.05": ((21.2, "S"),), "0.10": ((18.03, "S"),), "0.25": ((23.88, "S"),),
            "0.50": ((27.13, "S"),), "1": ((26.5, "Y"),), "2": ((28.0, "B"),)},
    # Royal Australian Mint; checked: Wikipedia "Australian dollar", "Australian fifty-cent coin"
    "AUD": {"0.05": ((19.41, "S"),), "0.10": ((23.6, "S"),), "0.20": ((28.65, "S"),), "0.50": ((31.65, "S"),),
            "1": ((25.0, "Y"),), "2": ((20.5, "Y"),)},
    # Japan Mint; checked: Wikipedia "Japanese yen"
    "JPY": {"1": ((20.0, "S"),), "5": ((22.0, "Y"),), "10": ((23.5, "C"),), "50": ((21.0, "S"),),
            "100": ((22.6, "S"),), "500": ((26.5, "SYB"),)},
    # People's Bank of China; checked: Wikipedia "Renminbi", all series still valid. 5 and 10 yuan are commemoratives.
    "CNY": {"0.01": ((18.0, "S"),), "0.02": ((21.0, "S"),), "0.05": ((24.0, "S"),),
            "0.1": ((19.0, "S"), (20.0, "Y"), (22.5, "S")), "0.2": ((23.0, "Y"),), "0.5": ((20.5, "SY"), (26.0, "Y")),
            "1": ((22.25, "S"), (25.0, "SY"), (30.0, "S")), "5": ((None, "CY"),), "10": ((None, "B"),)},
}
_COINS = {c: {Decimal(v): versions for v, versions in coins.items()} for c, coins in COINS.items()}
OFF_MM, OFF = 1.5, 0.08     # the measurement is about 1 mm off, on large coins and with a shadow more


def exists(currency, amount):
    """Whether there is such a coin. None = this currency is not in the table."""
    return Decimal(amount) in _COINS[currency] if currency in _COINS else None


def _fitting(currency, amount, mm):
    """The metals of the versions that can measure `mm` across; of all of them if it was not measured."""
    return [metal for d, metal in _COINS.get(currency, {}).get(Decimal(amount), ())
            if not mm or not d or abs(mm - d) <= max(OFF_MM, d * OFF)]


def fits(currency, amount, mm):
    """Whether a coin measured `mm` across can be this one. True if it is not in the table."""
    return exists(currency, amount) is not True or bool(_fitting(currency, amount, mm))


def metal_fits(currency, amount, metal, mm=None):
    """Whether this coin can look like `metal` ("copper", "yellow", "silver" or "bimetal..."). True if not in the table.

    Only what the recogniser can tell even in a bad photo: one metal or two, and copper or not. It takes worn brass for silver.
    """
    if exists(currency, amount) is not True:
        return True
    kinds = "B" if metal.startswith("bimetal") else "C" if metal == "copper" else "YS"
    return any(set(kinds) & set(own) for own in _fitting(currency, amount, mm))

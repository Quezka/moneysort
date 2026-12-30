"""Coins one can meet in circulation, with their diameters in mm -- pure data and two questions about it.

It catches answers of the recogniser that cannot be right: a value that does not exist as a coin (5 euro is only made for
collectors), or a coin of another size. Coins no longer valid are left out: they are answered with in_use false, which is
not looked up. An empty tuple: the value exists, its size was not verified. A currency not listed here is not checked.
"Checked": compared in December 2026 with the page named.
"""
from decimal import Decimal

COINS = {
    # European Central Bank; checked: Wikipedia "Euro coins". 2 euro commemoratives have the normal size.
    "EUR": {"0.01": (16.25,), "0.02": (18.75,), "0.05": (21.25,), "0.10": (19.75,), "0.20": (22.25,), "0.50": (24.25,),
            "1": (23.25,), "2": (25.75,)},
    # Bank of Russia; checked: cbr.ru catalogue of commemoratives (2, 5, 10 steel, 25), Wikipedia "Russian ruble".
    # 10 roubles: 22 = steel, plain or commemorative; 27 = two metals, and the larger steel ones since 2024.
    "RUB": {"0.01": (15.5,), "0.05": (18.5,), "0.10": (17.5,), "0.50": (19.5,), "1": (20.5,), "2": (23.0,), "5": (25.0,),
            "10": (22.0, 27.0), "25": (27.0,)},
    # National Bank of Poland; checked: Wikipedia "Polish złoty" (up to 0.50, and 2). 2 zł: 27 = "Nordic gold" commemoratives.
    "PLN": {"0.01": (15.5,), "0.02": (17.5,), "0.05": (19.5,), "0.10": (16.5,), "0.20": (18.5,), "0.50": (20.5,),
            "1": (23.0,), "2": (21.5, 27.0), "5": (24.0,)},
    # US Mint; checked: Wikipedia "Coins of the United States dollar". 1 dollar: 38.1 = Eisenhower, 1971-1978.
    "USD": {"0.01": (19.05,), "0.05": (21.21,), "0.10": (17.91,), "0.25": (24.26,), "0.50": (30.61,), "1": (26.49, 38.1)},
    # Royal Mint; checked: Wikipedia "Coins of the pound sterling". 5 pounds is only made for collectors.
    "GBP": {"0.01": (20.3,), "0.02": (25.9,), "0.05": (18.0,), "0.10": (24.5,), "0.20": (21.4,), "0.50": (27.3,),
            "1": (23.43,), "2": (28.4,)},
    # Swissmint; checked: Wikipedia "Swiss franc"
    "CHF": {"0.05": (17.15,), "0.10": (19.15,), "0.20": (21.05,), "0.50": (18.2,), "1": (23.2,), "2": (27.4,), "5": (31.45,)},
    # Czech National Bank; checked: Wikipedia "Czech koruna"
    "CZK": {"1": (20.0,), "2": (21.5,), "5": (23.0,), "10": (24.5,), "20": (26.0,), "50": (27.5,)},
    # Magyar Nemzeti Bank; checked: mnb.hu "Coins"; commemoratives: Wikipedia "Coins of the Hungarian forint"
    "HUF": {"5": (21.2,), "10": (24.8,), "20": (26.3,), "50": (27.4,), "100": (23.8,), "200": (28.3,)},
    # National Bank of Romania; checked: bnr.ro "Coins and banknotes in circulation"
    "RON": {"0.01": (16.75,), "0.05": (18.25,), "0.10": (20.5,), "0.50": (23.75,)},
    # Sveriges Riksbank; checked: Wikipedia "Swedish krona"
    "SEK": {"1": (19.5,), "2": (22.5,), "5": (23.75,), "10": (20.5,)},
    # Norges Bank; checked: Wikipedia "Norwegian krone"
    "NOK": {"1": (21.0,), "5": (26.0,), "10": (24.0,), "20": (27.5,)},
    # Danmarks Nationalbank; checked: Wikipedia "Danish krone"
    "DKK": {"0.50": (21.5,), "1": (20.25,), "2": (24.5,), "5": (28.5,), "10": (23.35,), "20": (27.0,)},
    # National Bank of Ukraine; checked: Wikipedia "Ukrainian hryvnia". 1 hryvnia: 26 = until 2016, 18.9 = since 2018.
    "UAH": {"0.10": (16.3,), "0.50": (23.0,), "1": (18.9, 26.0), "2": (20.2,), "5": (22.1,), "10": (23.5,)},
    # Turkish State Mint; checked: Wikipedia "Turkish lira"
    "TRY": {"0.01": (16.5,), "0.05": (17.5,), "0.10": (18.5,), "0.25": (20.5,), "0.50": (23.85,), "1": (26.15,), "5": (28.15,)},
    # Royal Canadian Mint; checked: Wikipedia "Coins of the Canadian dollar" (0.05 to 1). 0.01 is no longer made, but valid.
    "CAD": {"0.01": (19.05,), "0.05": (21.2,), "0.10": (18.03,), "0.25": (23.88,), "0.50": (27.13,), "1": (26.5,), "2": (28.0,)},
    # Royal Australian Mint; checked: Wikipedia "Australian dollar", "Australian fifty-cent coin"
    "AUD": {"0.05": (19.41,), "0.10": (23.6,), "0.20": (28.65,), "0.50": (31.65,), "1": (25.0,), "2": (20.5,)},
    # Japan Mint; checked: Wikipedia "Japanese yen"
    "JPY": {"1": (20.0,), "5": (22.0,), "10": (23.5,), "50": (21.0,), "100": (22.6,), "500": (26.5,)},
    # People's Bank of China; checked: Wikipedia "Renminbi", all series still valid. 5 and 10 yuan are commemoratives.
    "CNY": {"0.01": (18.0,), "0.02": (21.0,), "0.05": (24.0,), "0.1": (19.0, 20.0, 22.5), "0.2": (23.0,), "0.5": (20.5, 26.0),
            "1": (22.25, 25.0, 30.0), "5": (), "10": ()},
}
_SIZES = {c: {Decimal(v): d for v, d in coins.items()} for c, coins in COINS.items()}
OFF_MM, OFF = 1.5, 0.08     # the measurement is about 1 mm off, on large coins and with a shadow more


def exists(currency, amount):
    """Whether there is such a coin. None = this currency is not in the table."""
    return Decimal(amount) in _SIZES[currency] if currency in _SIZES else None


def fits(currency, amount, mm):
    """Whether a coin measured `mm` across can be this one. True if its size is not known."""
    sizes = _SIZES.get(currency, {}).get(Decimal(amount))
    return not sizes or any(abs(mm - d) <= max(OFF_MM, d * OFF) for d in sizes)

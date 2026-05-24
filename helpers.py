import os
from unittest import result
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import requests
import pandas as pd
import numpy as np
from time import sleep


def create_client():
    from dotenv import load_dotenv

    load_dotenv()

    username = os.getenv("MILLISTREAM_USERNAME")
    password = os.getenv("MILLISTREAM_PASSWORD")

    if not username or not password:
        raise ValueError("MILLISTREAM_USERNAME och MILLISTREAM_PASSWORD måste finnas i .env")

    return MillistreamClient(username, password)


def _redact_url(url):
    parts = urlsplit(url)
    query = []

    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() in {"pwd", "password"}:
            value = "***"
        query.append((key, value))

    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


class MillistreamClient:
    """
    Klient för att hämta finansiell data från Millistream Web Services.
    """

    def __init__(self, username, password):
        self.username = username
        self.password = password
        self.base_url = "https://mws-2.millistream.com/mws.fcgi"

    def _get(self, **params):
        """
        Intern hjälpfunktion för GET-anrop.
        """
        auth_params = {
            "usr": self.username,
            "pwd": self.password,
            "filetype": "json"
        }

        all_params = {**auth_params, **params}

        response = requests.get(self.base_url, params=all_params)
        
        if response.status_code != 200:
            print("URL:", _redact_url(response.url))
            print("Status code:", response.status_code)
            print("Response:", response.text[:1000])

            if response.status_code == 403:
                raise PermissionError("Millistream nekade inloggningen. Kontrollera USERNAME och PASSWORD i .env.")

            return None

        try:
            return response.json()
        except Exception:
            print("Kunde inte tolka JSON.")
            print(response.text[:1000])
            return None

    def requests(self, **kwargs):
        """
        Skickar valfritt GET-anrop och returnerar DataFrame.
        """
        data = self._get(**kwargs)

        if data is None:
            return None

        return pd.DataFrame(data)

    def get_insref_ticker(
        self,
        ticker,
        marketplace=None,
        print_results=False,
        instrumenttype=4,
        instrumentsubtype=None,
        exact=True
    ):
        """
        Söker efter en ticker och returnerar insref för vanlig aktie.

        instrumenttype=4      -> Equity
        instrumentsubtype=0   -> Common Stock
        """

        ticker = str(ticker).upper().strip()

        request_kwargs = dict(
            cmd="search",
            symbol=ticker,
            instrumenttype=instrumenttype,
            fields=(
                "insref,name,symbol,isin,marketplace,tradecurrency,"
                "instrumenttype,instrumentsubtype"
            )
        )

        if instrumentsubtype is not None:
            request_kwargs["instrumentsubtype"] = instrumentsubtype

        df = self.requests(**request_kwargs)

        if df is None or df.empty:
            print(f"No data found for ticker: {ticker}")
            return None

        if "symbol" not in df.columns:
            print(f"No symbol column returned for ticker: {ticker}")
            return None

        # Exakt symbolmatch
        if exact:
            df = df[df["symbol"].astype(str).str.upper().str.strip() == ticker]

        if marketplace is not None:
            df = df[df["marketplace"].astype(str) == str(marketplace)]

        if df.empty:
            print(f"No exact match found for ticker: {ticker}")
            return None

        # Prioritera USD om det finns flera träffar
        if "tradecurrency" in df.columns:
            usd = df[df["tradecurrency"].astype(str).str.upper() == "USD"]
            if not usd.empty:
                df = usd

        if print_results:
            print(df)

        if len(df) > 1:
            print(f"Multiple matches found for {ticker}. Returning all matches.")
            return df

        return df.iloc[0]
    
    def get_insref_from_name(
        self,
        name,
        marketplace=None,
        print_results=False,
        instrumenttype=4,
        instrumentsubtype=None,
        exact=False
    ):
        """
        Söker efter ett bolagsnamn och returnerar insref.

        Exempel:
        get_insref_from_name("Volvo")
        get_insref_from_name("Apple Inc")
        """

        name = str(name).strip()

        request_kwargs = dict(
            cmd="search",
            name=name,
            instrumenttype=instrumenttype,
            fields=(
                "insref,name,symbol,isin,marketplace,tradecurrency,"
                "instrumenttype,instrumentsubtype"
            )
        )

        if instrumentsubtype is not None:
            request_kwargs["instrumentsubtype"] = instrumentsubtype

        df = self.requests(**request_kwargs)

        if df is None or df.empty:
            print(f"No data found for name: {name}")
            return None

        if "name" not in df.columns:
            print(f"No name column returned for search: {name}")
            return None

        if exact:
            df = df[df["name"].astype(str).str.upper().str.strip() == name.upper()]
        else:
            df = df[
                df["name"]
                .astype(str)
                .str.upper()
                .str.contains(name.upper(), na=False, regex=False)
            ]

        if marketplace is not None:
            df = df[df["marketplace"].astype(str) == str(marketplace)]

        if df.empty:
            print(f"No matching company name found for: {name}")
            return None

        # Prioritera SEK för svenska aktier
        if "tradecurrency" in df.columns:
            sek = df[df["tradecurrency"].astype(str).str.upper() == "SEK"]
            if not sek.empty:
                df = sek

        if print_results:
            print(df)

        if len(df) > 1:
            print(f"Multiple matches found for {name}. Returning all matches.")
            return df

        return df.iloc[0]
    
    def get_insref_value_from_name(self, name, **kwargs):
        result = self.get_insref_from_name(name, **kwargs)

        if result is None:
            return None

        if isinstance(result, pd.DataFrame):
            return result.iloc[0]["insref"]

        return result["insref"]

    def get_insrefs_from_symbols(self, symbols, instrumenttype=4, instrumentsubtype=0, exact=False, marketplace=None, sleep_time=0.1):
        """
        Hämtar insref för flera tickers.

        Returnerar:
        - matches: DataFrame med matchade instrument
        - failed: lista med tickers som inte matchades
        - ambiguous: dict med tickers som gav flera träffar
        """
        matches = []
        failed = []
        ambiguous = {}

        for symbol in symbols:
            result = self.get_insref(
                symbol=symbol,
                instrumenttype=instrumenttype,
                instrumentsubtype=instrumentsubtype,
                exact=exact,
                marketplace=marketplace,
                print_results=False
            )

            if result is None:
                failed.append(symbol)

            elif isinstance(result, pd.DataFrame):
                ambiguous[symbol] = result

                # Tar första träffen tillfälligt, men sparar ambiguity
                first = result.iloc[0].copy()
                first["input_symbol"] = symbol
                matches.append(first)

            else:
                row = result.copy()
                row["input_symbol"] = symbol
                matches.append(row)

            sleep(sleep_time)

        matches_df = pd.DataFrame(matches)

        return matches_df, failed, ambiguous

    def get_insrefs_from_names(self, names, instrumenttype=4, instrumentsubtype=0, exact=False,marketplace=None):
        """
        Hämtar insref för flera bolagsnamn.

        Returnerar:
        - matches_df: DataFrame med matchade instrument
        - failed: lista med namn som inte matchades
        - ambiguous: dict med namn som gav flera träffar
        """

        matches = []
        failed = []
        ambiguous = {}

        for name in names:
            result = self.get_insref_from_name(
                name=name,
                instrumenttype=instrumenttype,
                instrumentsubtype=instrumentsubtype,
                exact=exact,
                marketplace=marketplace,
                print_results=False
            )

            if result is None:
                failed.append(name)

            elif isinstance(result, pd.DataFrame):
                ambiguous[name] = result

                # Tar första träffen tillfälligt, men sparar ambiguity
                first = result.iloc[0].copy()
                first["input_name"] = name
                matches.append(first)

            else:
                row = result.copy()
                row["input_name"] = name
                matches.append(row)

        matches_df = pd.DataFrame(matches)

        return matches_df, failed, ambiguous

    def get_quotes(self, insrefs, fields=None):
        """
        Hämtar quote-data för flera insrefs.
        """
        if fields is None:
            fields = (
                "insref,name,symbol,isin,marketplace,tradecurrency,"
                "lastprice,bidprice,askprice,closeprice,openprice,"
                "mcap,numtrades"
            )

        insref_string = ",".join(map(str, insrefs))

        return self.requests(
            cmd="quote",
            insref=insref_string,
            fields=fields
        )

    def get_history(self, insrefs, startdate, enddate=None, adjusted=1, fields=None):
        """
        Hämtar historisk prisdata för flera insrefs.
        """
        if fields is None:
            fields = (
                "date,insref,name,symbol,tradecurrency,"
                "openprice,closedayhighprice,closedaylowprice,"
                "closeprice,closequantity,mcap"
            )

        params = {
            "cmd": "history",
            "insref": ",".join(map(str, insrefs)),
            "startdate": startdate,
            "adjusted": adjusted,
            "fields": fields
        }

        if enddate is not None:
            params["enddate"] = enddate

        return self.requests(**params)
    
    def get_fundamentals(self, insref, fields, currency="SEK", latestyearendreport=1):
        return self.requests(
            cmd="fundamentals",
            insref=insref,
            currency=currency,
            latestyearendreport=latestyearendreport,
            fields=fields
        )
    
    def get_fundamentals_many(self, insrefs, fields, currency="SEK", sleep_time=0.1):
        rows = []
        failed = []

        for insref in insrefs:
            df = self.get_fundamentals(
                insref=insref,
                fields=fields,
                currency=currency
            )

            if df is None or df.empty or "fundamentals" not in df.columns:
                failed.append(insref)
                continue

            fundamentals_list = df.loc[0, "fundamentals"]

            if not fundamentals_list:
                failed.append(insref)
                continue

            row = pd.DataFrame(fundamentals_list).iloc[0].copy()
            row["insref"] = insref
            rows.append(row)

            sleep(sleep_time)

        return pd.DataFrame(rows), failed


import argparse
import importlib.util
from pathlib import Path

import pandas as pd

import helpers


def load_python_file(path):
    path = Path(path).resolve()
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_names(module):
    if not hasattr(module, "names"):
        raise ValueError("Filen måste innehålla en lista som heter names.")

    return list(getattr(module, "names"))


def get_fundamental_fields(module):
    if not hasattr(module, "fundamental_fields"):
        raise ValueError("Filen måste innehålla variabeln fundamental_fields.")

    fields = getattr(module, "fundamental_fields")

    if isinstance(fields, (list, tuple)):
        return ",".join(fields)

    return fields


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_file", help="Python-fil med tickers och fundamental_fields.")
    parser.add_argument("--output", default="fundamentals.csv", help="CSV-fil att spara till.")
    parser.add_argument("--currency", default="SEK")
    parser.add_argument("--sleep-time", type=float, default=0.1)
    args = parser.parse_args()

    input_module = load_python_file(args.input_file)
    names = get_names(input_module)
    fundamental_fields = get_fundamental_fields(input_module)

    client = helpers.create_client()

    matches, failed, ambiguous = client.get_insrefs_from_names(names)
    insrefs = matches["insref"].dropna().astype(int).tolist()

    matches["insref"] = matches["insref"].astype(int)
    insref_to_symbol = matches.set_index("insref")["symbol"].to_dict()

    fundamentals, fundamental_failed = client.get_fundamentals_many(
        insrefs,
        fields=fundamental_fields,
        currency=args.currency,
        sleep_time=args.sleep_time,
    )

    if not fundamentals.empty:
        fundamentals["ticker"] = fundamentals["insref"].map(insref_to_symbol)
        fundamentals = fundamentals.set_index("ticker")

    fundamentals.to_csv(args.output, encoding="utf-8-sig")

    print(f"Sparade {len(fundamentals)} bolag till {args.output}")
    print(f"Misslyckade namnmatchningar: {len(failed)}")
    print(f"Tvetydiga namnmatchningar: {len(ambiguous)}")
    print(f"Misslyckade fundamentals-anrop: {len(fundamental_failed)}")


if __name__ == "__main__":
    main()

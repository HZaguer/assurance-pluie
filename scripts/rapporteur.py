"""Rapporteur meteo : lit la pluie reelle et la depose dans l'oracle.

Lire la meteo, sans rien envoyer (aucune installation) :
    python rapporteur.py Bordeaux 2026-12-28

La deposer dans l'oracle (reseau de test Shadownet) :
    pip install pytezos
    Definir la variable d'environnement TEZOS_KEY (cle d'un compte de TEST)
    python rapporteur.py Bordeaux 2026-12-28 --contract KT1...
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.open-meteo.com/v1/forecast"
RPC = "https://rpc.shadownet.teztnets.com"

# Meme orthographe que dans les offres du contrat Assurance
CITIES = {
    "Bordeaux": (44.84, -0.58),
    "Paris": (48.85, 2.35),
    "Lyon": (45.76, 4.84),
}


def parse_day(text):
    """'2026-12-28' -> ce jour a minuit UTC, comme dans les contrats."""
    return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def to_tenths(mm):
    """5.1 mm -> 51 (il n'y a pas de nombres a virgule sur Tezos)."""
    return round(mm * 10)


def fetch_rain(city, day):
    """Pluie totale du jour (UTC), en dixiemes de mm."""
    latitude, longitude = CITIES[city]
    date = day.strftime("%Y-%m-%d")
    query = urllib.parse.urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "daily": "precipitation_sum",
        "timezone": "GMT",
        "start_date": date,
        "end_date": date,
    })
    with urllib.request.urlopen(f"{API}?{query}", timeout=30) as response:
        daily = json.load(response)["daily"]
    if daily["time"] != [date] or daily["precipitation_sum"][0] is None:
        raise ValueError("pas de donnee meteo pour ce jour")
    return to_tenths(daily["precipitation_sum"][0])


def submit(contract, city, day, rain):
    """Appelle oracle.submit et renvoie l'identifiant de l'operation."""
    from pytezos import pytezos

    client = pytezos.using(shell=RPC, key=os.environ["TEZOS_KEY"])
    call = client.contract(contract).submit(
        city=city, day=int(day.timestamp()), rain=rain
    )
    return call.send(min_confirmations=1).hash()


def main():
    parser = argparse.ArgumentParser(description="Rapporteur meteo")
    parser.add_argument("city", choices=sorted(CITIES))
    parser.add_argument("day", type=parse_day, help="AAAA-MM-JJ")
    parser.add_argument("--contract", help="adresse KT1... de l'oracle")
    args = parser.parse_args()

    # Meme regle que l'oracle : le jour doit etre termine
    if datetime.now(timezone.utc) < args.day + timedelta(days=1):
        sys.exit("Erreur : ce jour n'est pas encore termine (heure UTC).")
    if args.contract and "TEZOS_KEY" not in os.environ:
        sys.exit("Erreur : la variable TEZOS_KEY n'est pas definie.")

    try:
        rain = fetch_rain(args.city, args.day)
    except urllib.error.HTTPError as e:
        sys.exit(f"Erreur de l'API meteo : {e.read().decode()}")
    except (urllib.error.URLError, ValueError) as e:
        sys.exit(f"Erreur : {e}")

    print(f"{args.city}, {args.day:%Y-%m-%d} : {rain / 10} mm")
    print(f"Valeur pour l'oracle : rain={rain}")
    if args.contract:
        print("Operation :", submit(args.contract, args.city, args.day, rain))


if __name__ == "__main__":
    main()

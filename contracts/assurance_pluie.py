import smartpy as sp


@sp.module
def main():
    class RainOracle(sp.Contract):
        """Oracle de pluie : 5 rapporteurs fixes, validation au 3e rapport.

        La pluie est en dixiemes de mm (50 = 5,0 mm).
        "day" est toujours le jour a minuit UTC.
        """

        def __init__(self, reporters):
            # Liste fixee au deploiement : aucun admin ne peut la changer
            sp.cast(reporters, sp.set[sp.address])
            assert sp.len(reporters) == 5, "NEED_5_REPORTERS"
            self.data.reporters = reporters
            # (ville, jour) -> {rapporteur: pluie}
            self.data.reports = sp.big_map()
            # (ville, jour) -> pluie validee
            self.data.results = sp.big_map()

        @sp.entrypoint
        def submit(self, city, day, rain):
            sp.cast(city, sp.string)
            # nat : une pluie negative est impossible
            sp.cast(rain, sp.nat)
            assert sp.amount == sp.mutez(0), "NO_TEZ"
            assert sp.sender in self.data.reporters, "NOT_REPORTER"
            # On ne rapporte que la pluie d'un jour termine
            assert sp.now >= sp.add_days(day, 1), "DAY_NOT_OVER"
            key = sp.record(city=city, day=day)
            assert not (key in self.data.results), "ALREADY_FINAL"

            reports = self.data.reports.get(key, default={})
            assert not (sp.sender in reports), "ALREADY_REPORTED"
            reports[sp.sender] = rain
            self.data.reports[key] = reports

            if sp.len(reports) == 3:
                # Mediane de 3 valeurs = somme - min - max
                values = reports.values()
                total = sp.sum(values)
                low = rain
                high = rain
                for value in values:
                    low = sp.min(low, value)
                    high = sp.max(high, value)
                self.data.results[key] = sp.as_nat(total - (low + high))

        @sp.onchain_view
        def get_rain(self, city, day):
            # None tant que le resultat n'est pas valide
            return self.data.results.get_opt(sp.record(city=city, day=day))

    class RainInsurance(sp.Contract):
        """Assurance pluie entre particuliers, sans administrateur.

        Etats d'une offre : "open" -> "accepted" -> "closed".
        """

        def __init__(self, oracle):
            # Adresse de l'oracle, fixee au deploiement
            self.data.oracle = sp.cast(oracle, sp.address)
            self.data.next_id = sp.nat(0)
            # id -> offre
            self.data.offers = sp.big_map()
            # adresse -> argent a retirer avec withdraw
            self.data.balances = sp.big_map()

        @sp.private(with_storage="read-write")
        def credit(self, who, amount):
            # Note qu'on doit de l'argent a "who" (sans l'envoyer)
            old = self.data.balances.get(who, default=sp.mutez(0))
            self.data.balances[who] = old + amount

        @sp.private(with_storage="read-only")
        def read_rain(self, city, day):
            # Some(pluie) si l'oracle a valide un resultat, None sinon
            answer = sp.view(
                "get_rain",
                self.data.oracle,
                sp.record(city=city, day=day),
                sp.option[sp.nat],
            )
            return answer.unwrap_some(error="ORACLE_ERROR")

        @sp.entrypoint
        def create_offer(self, city, day, threshold, payout):
            sp.cast(city, sp.string)
            assert sp.amount > sp.mutez(0), "NO_PREMIUM"
            assert payout > sp.mutez(0), "NO_PAYOUT"
            # Avant que les previsions meteo ne soient fiables
            assert sp.now < sp.add_days(day, -7), "TOO_LATE"
            self.data.offers[self.data.next_id] = sp.record(
                organizer=sp.sender,
                insurer=None,
                city=city,
                day=day,
                threshold=threshold,
                premium=sp.amount,
                payout=payout,
                state="open",
            )
            self.data.next_id += 1

        @sp.entrypoint
        def accept_offer(self, offer_id):
            offer = self.data.offers.get(offer_id, error="NO_OFFER")
            assert offer.state == "open", "NOT_OPEN"
            assert sp.sender != offer.organizer, "SAME_PERSON"
            assert sp.now < sp.add_days(offer.day, -7), "TOO_LATE"
            assert sp.amount == offer.payout, "WRONG_AMOUNT"
            offer.insurer = sp.Some(sp.sender)
            offer.state = "accepted"
            self.data.offers[offer_id] = offer

        @sp.entrypoint
        def cancel_offer(self, offer_id):
            assert sp.amount == sp.mutez(0), "NO_TEZ"
            offer = self.data.offers.get(offer_id, error="NO_OFFER")
            assert offer.state == "open", "NOT_OPEN"
            assert sp.sender == offer.organizer, "NOT_ORGANIZER"
            offer.state = "closed"
            self.data.offers[offer_id] = offer
            self.credit(sp.record(who=offer.organizer, amount=offer.premium))

        @sp.entrypoint
        def settle(self, offer_id):
            assert sp.amount == sp.mutez(0), "NO_TEZ"
            offer = self.data.offers.get(offer_id, error="NO_OFFER")
            assert offer.state == "accepted", "NOT_ACCEPTED"
            result = self.read_rain(
                sp.record(city=offer.city, day=offer.day)
            )
            rain = result.unwrap_some(error="NO_RESULT")
            winner = offer.insurer.unwrap_some()
            if rain > offer.threshold:
                winner = offer.organizer
            offer.state = "closed"
            self.data.offers[offer_id] = offer
            self.credit(
                sp.record(who=winner, amount=offer.premium + offer.payout)
            )

        @sp.entrypoint
        def refund(self, offer_id):
            assert sp.amount == sp.mutez(0), "NO_TEZ"
            offer = self.data.offers.get(offer_id, error="NO_OFFER")
            assert offer.state == "accepted", "NOT_ACCEPTED"
            assert sp.now >= sp.add_days(offer.day, 7), "TOO_EARLY"
            result = self.read_rain(
                sp.record(city=offer.city, day=offer.day)
            )
            assert result.is_none(), "RESULT_EXISTS"
            offer.state = "closed"
            self.data.offers[offer_id] = offer
            self.credit(sp.record(who=offer.organizer, amount=offer.premium))
            self.credit(
                sp.record(
                    who=offer.insurer.unwrap_some(), amount=offer.payout
                )
            )

        @sp.entrypoint
        def withdraw(self):
            assert sp.amount == sp.mutez(0), "NO_TEZ"
            amount = self.data.balances.get(sp.sender, error="NOTHING")
            # On efface la dette AVANT d'envoyer (contre la reentrance)
            del self.data.balances[sp.sender]
            sp.send(sp.sender, amount)


@sp.add_test()
def test_oracle():
    sc = sp.test_scenario("Oracle")
    sc.h1("Oracle de pluie")

    r1 = sp.test_account("r1")
    r2 = sp.test_account("r2")
    r3 = sp.test_account("r3")
    r4 = sp.test_account("r4")
    r5 = sp.test_account("r5")
    eve = sp.test_account("eve")
    reporters = sp.set(
        [r1.address, r2.address, r3.address, r4.address, r5.address]
    )

    c = main.RainOracle(reporters)
    sc += c

    day = sp.timestamp_from_utc(2027, 6, 20, 0, 0, 0)
    next_day = sp.add_days(day, 1)
    bordeaux = sp.record(city="Bordeaux", day=day)
    paris = sp.record(city="Paris", day=day)

    sc.h2("1. Le jour doit etre termine (limite exacte)")
    c.submit(
        city="Bordeaux", day=day, rain=80,
        _sender=r1, _now=sp.add_seconds(next_day, -1),
        _valid=False, _exception="DAY_NOT_OVER",
    )
    c.submit(city="Bordeaux", day=day, rain=80, _sender=r1, _now=next_day)
    sc.verify(c.data.reports[bordeaux][r1.address] == 80)

    sc.h2("2. Appels refuses")
    c.submit(
        city="Bordeaux", day=day, rain=80, _sender=eve, _now=next_day,
        _valid=False, _exception="NOT_REPORTER",
    )
    c.submit(
        city="Bordeaux", day=day, rain=90, _sender=r1, _now=next_day,
        _valid=False, _exception="ALREADY_REPORTED",
    )

    c.submit(
        city="Bordeaux", day=day, rain=82, _sender=r2, _now=next_day,
        _amount=sp.mutez(1), _valid=False, _exception="NO_TEZ",
    )

    sc.h2("3. Deux rapports : pas encore de resultat")
    # r2 ment : 999,9 mm
    c.submit(city="Bordeaux", day=day, rain=9999, _sender=r2, _now=next_day)
    sc.verify(sp.len(c.data.reports[bordeaux]) == 2)
    sc.verify(~c.data.results.contains(bordeaux))
    sc.verify(c.get_rain(bordeaux) == sp.none)

    sc.h2("4. Troisieme rapport : la mediane ecarte le menteur")
    c.submit(city="Bordeaux", day=day, rain=82, _sender=r3, _now=next_day)
    sc.verify(c.data.results[bordeaux] == 82)
    sc.verify(c.get_rain(bordeaux) == sp.some(82))

    sc.h2("5. Un resultat valide ne change plus")
    c.submit(
        city="Bordeaux", day=day, rain=0, _sender=r4, _now=next_day,
        _valid=False, _exception="ALREADY_FINAL",
    )

    sc.h2("6. Autre ville, independante, avec un menteur vers le bas")
    sc.verify(c.get_rain(paris) == sp.none)
    c.submit(city="Paris", day=day, rain=0, _sender=r5, _now=next_day)
    c.submit(city="Paris", day=day, rain=31, _sender=r4, _now=next_day)
    c.submit(city="Paris", day=day, rain=30, _sender=r1, _now=next_day)
    sc.verify(c.get_rain(paris) == sp.some(30))

    sc.h2("7. Trois valeurs identiques")
    lyon = sp.record(city="Lyon", day=day)
    c.submit(city="Lyon", day=day, rain=50, _sender=r1, _now=next_day)
    c.submit(city="Lyon", day=day, rain=50, _sender=r2, _now=next_day)
    c.submit(city="Lyon", day=day, rain=50, _sender=r3, _now=next_day)
    sc.verify(c.get_rain(lyon) == sp.some(50))

    sc.h2("8. Ce qui ne doit pas changer n'a pas change")
    sc.verify_equal(c.data.reporters, reporters)
    sc.verify(c.data.results[bordeaux] == 82)
    sc.verify(sp.len(c.data.reports[bordeaux]) == 3)


@sp.add_test()
def test_deploiement():
    sc = sp.test_scenario("Deploiement")
    sc.h1("Le contrat exige exactement 5 rapporteurs")
    a = [sp.test_account("r" + str(i)).address for i in range(6)]

    sc.h2("4 et 6 rapporteurs : refuse")
    # L'erreur survient des la construction du contrat, donc avant tout appel
    for n in [4, 6]:
        refused = False
        try:
            main.RainOracle(sp.set(a[:n]))
        except Exception as e:
            refused = "NEED_5_REPORTERS" in str(e)
        assert refused, "Le deploiement aurait du etre refuse"

    sc.h2("5 rapporteurs : accepte")
    c = main.RainOracle(sp.set(a[:5]))
    sc += c
    sc.verify(sp.len(c.data.reporters) == 5)


# ---------------------------------------------------------------------
# Tests de l'assurance : un scenario par use case
# ---------------------------------------------------------------------

DAY = sp.timestamp_from_utc(2027, 6, 20, 0, 0, 0)
LIMIT = sp.add_days(DAY, -7)  # derniere limite pour s'engager
BEFORE = sp.add_seconds(LIMIT, -1)  # juste a temps
AFTER = sp.add_days(DAY, 1)  # le jour est termine
REFUND = sp.add_days(DAY, 7)  # remboursement possible

lina = sp.test_account("lina")
karim = sp.test_account("karim")
eve = sp.test_account("eve")
R = [sp.test_account("r" + str(i)) for i in range(1, 6)]


def setup(name):
    """Deploie l'oracle et l'assurance."""
    sc = sp.test_scenario(name.split(" - ")[0])
    sc.h1(name)
    oracle = main.RainOracle(sp.set([r.address for r in R]))
    sc += oracle
    c = main.RainInsurance(oracle.address)
    sc += c
    return sc, oracle, c


def create(c, **kw):
    """Lina : prime 10 tez, indemnite 100 tez si pluie > 5,0 mm."""
    args = dict(_sender=lina, _amount=sp.tez(10), _now=BEFORE)
    args.update(kw)
    c.create_offer(
        city="Bordeaux", day=DAY, threshold=50, payout=sp.tez(100), **args
    )


def accept(c, offer_id, **kw):
    args = dict(_sender=karim, _amount=sp.tez(100), _now=BEFORE)
    args.update(kw)
    c.accept_offer(offer_id, **args)


def report(oracle, values):
    """Un rapporteur different envoie chaque valeur."""
    for r, rain in zip(R, values):
        oracle.submit(
            city="Bordeaux", day=DAY, rain=rain, _sender=r, _now=AFTER
        )


def check_unchanged(sc, oracle, c, offer_id):
    """Les champs qui ne doivent jamais changer."""
    offer = c.data.offers[offer_id]
    sc.verify(c.data.oracle == oracle.address)
    sc.verify(offer.organizer == lina.address)
    sc.verify(offer.city == "Bordeaux")
    sc.verify(offer.day == DAY)
    sc.verify(offer.threshold == 50)
    sc.verify(offer.premium == sp.tez(10))
    sc.verify(offer.payout == sp.tez(100))


@sp.add_test()
def test_uc1_pluie():
    sc, oracle, c = setup("UC1 - Il pleut, Lina est indemnisee")
    create(c)
    sc.verify(c.data.next_id == 1)
    sc.verify(c.data.offers[0].state == "open")
    sc.verify(c.data.offers[0].insurer.is_none())
    sc.verify(c.balance == sp.tez(10))
    accept(c, 0)
    sc.verify(c.data.offers[0].state == "accepted")
    sc.verify(c.data.offers[0].insurer == sp.some(karim.address))
    sc.verify(c.balance == sp.tez(110))

    sc.h2("Pas de reglement tant que l'oracle n'a pas valide")
    report(oracle, [51, 51])
    c.settle(0, _sender=eve, _now=AFTER, _valid=False, _exception="NO_RESULT")
    oracle.submit(city="Bordeaux", day=DAY, rain=51, _sender=R[2], _now=AFTER)

    sc.h2("5,1 mm : juste au-dessus du seuil. N'importe qui peut regler")
    c.settle(0, _sender=eve, _now=AFTER)
    sc.verify(c.data.offers[0].state == "closed")
    sc.verify(c.data.balances[lina.address] == sp.tez(110))
    sc.verify(~c.data.balances.contains(karim.address))
    sc.verify(~c.data.balances.contains(eve.address))
    sc.verify(c.balance == sp.tez(110))

    sc.h2("Pas de double reglement ni de remboursement ensuite")
    c.settle(0, _sender=lina, _now=AFTER, _valid=False, _exception="NOT_ACCEPTED")
    c.refund(0, _sender=karim, _now=REFUND, _valid=False, _exception="NOT_ACCEPTED")

    sc.h2("Retrait : une seule fois, et seulement par Lina")
    c.withdraw(_sender=karim, _valid=False, _exception="NOTHING")
    c.withdraw(_sender=lina)
    sc.verify(c.balance == sp.tez(0))
    sc.verify(~c.data.balances.contains(lina.address))
    c.withdraw(_sender=lina, _valid=False, _exception="NOTHING")
    check_unchanged(sc, oracle, c, 0)
    sc.verify(c.data.next_id == 1)


@sp.add_test()
def test_uc2_pas_assez_de_pluie():
    sc, oracle, c = setup("UC2 - Pas assez de pluie, Karim gagne")
    create(c)
    accept(c, 0)
    sc.h2("5,0 mm : pile le seuil, donc pas d'indemnite")
    report(oracle, [50, 50, 50])
    c.settle(0, _sender=karim, _now=AFTER)
    sc.verify(c.data.balances[karim.address] == sp.tez(110))
    sc.verify(~c.data.balances.contains(lina.address))
    c.withdraw(_sender=karim)
    sc.verify(c.balance == sp.tez(0))
    check_unchanged(sc, oracle, c, 0)


@sp.add_test()
def test_uc3_annulation():
    sc, oracle, c = setup("UC3 - Personne n'accepte, Lina annule")
    create(c)
    create(c)
    sc.verify(c.data.next_id == 2)
    c.cancel_offer(0, _sender=eve, _valid=False, _exception="NOT_ORGANIZER")
    c.cancel_offer(9, _sender=lina, _valid=False, _exception="NO_OFFER")
    c.cancel_offer(0, _sender=lina)
    sc.verify(c.data.offers[0].state == "closed")
    sc.verify(c.data.balances[lina.address] == sp.tez(10))
    c.cancel_offer(0, _sender=lina, _valid=False, _exception="NOT_OPEN")
    accept(c, 0, _valid=False, _exception="NOT_OPEN")

    sc.h2("L'offre 1 est intacte ; les soldes s'additionnent")
    sc.verify(c.data.offers[1].state == "open")
    c.cancel_offer(1, _sender=lina, _now=AFTER)
    sc.verify(c.data.balances[lina.address] == sp.tez(20))
    c.withdraw(_sender=lina)
    sc.verify(c.balance == sp.tez(0))
    check_unchanged(sc, oracle, c, 0)
    check_unchanged(sc, oracle, c, 1)

    sc.h2("Impossible d'annuler une offre acceptee")
    create(c)
    accept(c, 2)
    c.cancel_offer(2, _sender=lina, _valid=False, _exception="NOT_OPEN")


@sp.add_test()
def test_uc4_oracle_muet():
    sc, oracle, c = setup("UC4 - Oracle muet, tout le monde est rembourse")
    create(c)
    c.refund(0, _sender=lina, _now=REFUND, _valid=False, _exception="NOT_ACCEPTED")
    accept(c, 0)
    report(oracle, [80, 80])  # seulement 2 rapports : pas de resultat
    c.refund(
        0, _sender=lina, _now=sp.add_seconds(REFUND, -1),
        _valid=False, _exception="TOO_EARLY",
    )
    c.refund(0, _sender=eve, _now=REFUND)
    sc.verify(c.data.offers[0].state == "closed")
    sc.verify(c.data.balances[lina.address] == sp.tez(10))
    sc.verify(c.data.balances[karim.address] == sp.tez(100))
    c.withdraw(_sender=lina)
    c.withdraw(_sender=karim)
    sc.verify(c.balance == sp.tez(0))
    check_unchanged(sc, oracle, c, 0)

    sc.h2("Pas de remboursement si un resultat existe")
    create(c, _now=BEFORE)
    accept(c, 1)
    oracle.submit(city="Bordeaux", day=DAY, rain=80, _sender=R[2], _now=AFTER)
    c.refund(1, _sender=karim, _now=REFUND, _valid=False, _exception="RESULT_EXISTS")
    c.settle(1, _sender=lina, _now=REFUND)
    sc.verify(c.data.balances[lina.address] == sp.tez(110))


@sp.add_test()
def test_uc5_rapporteur_menteur():
    sc, oracle, c = setup("UC5 - Un rapporteur ment, la mediane l'ecarte")
    create(c)
    accept(c, 0)
    sc.h2("Il a plu environ 8 mm, mais un rapporteur annonce 0")
    report(oracle, [80, 0, 82])
    c.settle(0, _sender=lina, _now=AFTER)
    sc.verify(c.data.balances[lina.address] == sp.tez(110))
    sc.verify(~c.data.balances.contains(karim.address))


@sp.add_test()
def test_appels_refuses():
    sc, oracle, c = setup("Refus - Appels qui doivent echouer")
    sc.h2("Creation")
    create(c, _now=LIMIT, _valid=False, _exception="TOO_LATE")
    create(c, _amount=sp.tez(0), _valid=False, _exception="NO_PREMIUM")
    c.create_offer(
        city="Bordeaux", day=DAY, threshold=50, payout=sp.tez(0),
        _sender=lina, _amount=sp.tez(10), _now=BEFORE,
        _valid=False, _exception="NO_PAYOUT",
    )
    sc.h2("Les plus petits montants possibles passent")
    c.create_offer(
        city="Paris", day=DAY, threshold=0, payout=sp.mutez(1),
        _sender=lina, _amount=sp.mutez(1), _now=BEFORE,
    )
    create(c)

    sc.h2("Acceptation")
    accept(c, 9, _valid=False, _exception="NO_OFFER")
    accept(c, 1, _sender=lina, _valid=False, _exception="SAME_PERSON")
    accept(c, 1, _now=LIMIT, _valid=False, _exception="TOO_LATE")
    for amount in [sp.mutez(99999999), sp.mutez(100000001)]:
        accept(c, 1, _amount=amount, _valid=False, _exception="WRONG_AMOUNT")
    c.settle(1, _sender=lina, _now=AFTER, _valid=False, _exception="NOT_ACCEPTED")
    accept(c, 1)
    accept(c, 1, _sender=eve, _valid=False, _exception="NOT_OPEN")

    sc.h2("Offre inexistante")
    c.settle(9, _sender=eve, _now=AFTER, _valid=False, _exception="NO_OFFER")
    c.refund(9, _sender=eve, _now=REFUND, _valid=False, _exception="NO_OFFER")

    sc.h2("On ne peut pas envoyer d'argent par erreur")
    extra = dict(_sender=lina, _amount=sp.mutez(1), _now=AFTER)
    refused = dict(_valid=False, _exception="NO_TEZ")
    c.cancel_offer(0, **extra, **refused)
    c.settle(1, **extra, **refused)
    c.refund(1, **extra, **refused)
    c.withdraw(**extra, **refused)

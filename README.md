# Assurance pluie entre particuliers

Mini-projet de la mineure Blockchain (ENSEIRB-MATMECA), par Halima, Meryem et Assia.
À rendre au plus tard le **lundi 18 janvier 2027**.

## L'idée

Lina organise un concert en plein air et craint la pluie. Karim accepte de l'assurer :

- Lina dépose une **prime** de 10 tez et Karim bloque une **indemnité** de 100 tez ;
- s'il pleut **plus de 5 mm** ce jour-là, Lina reçoit les 110 tez ;
- sinon, c'est Karim qui les reçoit.

Un smart contract garde l'argent et applique la règle. Aucun administrateur ne peut toucher aux fonds.

## Architecture

```mermaid
flowchart LR
    M[API météo Open-Meteo] --> S[Script rapporteur.py]
    S -- submit --> O[Contrat RainOracle]
    O -- get_rain --> A[Contrat RainInsurance]
    L[Lina, organisatrice] -- prime --> A
    K[Karim, assureur] -- indemnité --> A
```

| Dossier | Contenu |
|---|---|
| `contracts/assurance_pluie.py` | Les deux contrats SmartPy et tous les tests |
| `scripts/rapporteur.py` | Le script qui lit la pluie réelle et peut la déposer dans l'oracle |
| `rapport/` | Le rapport |

## Lancer les tests

**Dans l'IDE SmartPy** (c'est là que le rendu doit fonctionner) :

1. ouvrir <https://smartpy.io/ide> ;
2. coller tout le contenu de `contracts/assurance_pluie.py` ;
3. lancer : les 8 scénarios doivent aller jusqu'au bout.

**Sur son ordinateur** (facultatif) :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install smartpy-tezos
python contracts/assurance_pluie.py
```

Si aucune erreur ne s'affiche, tous les tests passent.

## Lancer le script météo

Depuis la racine du dépôt, sans rien installer :

```bash
python3 scripts/rapporteur.py Bordeaux 2026-12-28
```

Exemple de résultat :

```
Bordeaux, 2026-12-28 : 0.0 mm
Valeur pour l'oracle : rain=0
```

- Villes disponibles : Bordeaux, Paris, Lyon (à compléter dans `CITIES`).
- Le jour demandé doit être terminé, en heure UTC.
- Sur Mac, en cas d'erreur `CERTIFICATE_VERIFY_FAILED`, lancer `Install Certificates.command`, dans le dossier Python de `/Applications`.

L'option `--contract KT1...` envoie la valeur à un oracle déployé sur le réseau de test Shadownet. **Cet envoi n'a pas encore été testé en conditions réelles.** Il utilise une clé lue dans la variable `TEZOS_KEY` : prendre un compte de test et ne jamais mettre la clé dans le dépôt.

## Les contrats

### `RainOracle`

Cinq rapporteurs sont fixés au déploiement. Le résultat est validé au 3e rapport, en prenant la **médiane** : un seul menteur ne peut pas imposer une valeur aberrante.

| Élément | Rôle |
|---|---|
| `submit(city, day, rain)` | Un rapporteur dépose sa valeur, une seule fois, quand le jour est terminé |
| `get_rain(city, day)` | Vue : renvoie la pluie validée, ou `None` |

### `RainInsurance`

| Point d'entrée | Qui | Effet |
|---|---|---|
| `create_offer` | l'organisatrice | Dépose la prime, plus de 7 jours avant |
| `accept_offer` | l'assureur | Dépose l'indemnité exacte, plus de 7 jours avant |
| `cancel_offer` | l'organisatrice | Annule une offre que personne n'a acceptée |
| `settle` | tout le monde | Lit l'oracle et attribue l'argent au gagnant |
| `refund` | tout le monde | Rembourse chacun si l'oracle est resté muet 7 jours après la date |
| `withdraw` | chacun | Retire l'argent qui lui est dû |

États d'une offre : `open` → `accepted` → `closed`, ou `open` → `closed` en cas d'annulation.

### Conventions

- La pluie et le seuil sont en **dixièmes de mm** : `50` = 5,0 mm.
- `day` est toujours le jour à **minuit UTC**.
- Le nom de la ville doit être écrit exactement pareil partout.

## Use cases et tests

| Scénario | Ce qu'il montre |
|---|---|
| `UC1` | Il pleut 5,1 mm : Lina est indemnisée |
| `UC2` | Il pleut 5,0 mm, pile le seuil : Karim gagne |
| `UC3` | Personne n'accepte : Lina annule |
| `UC4` | L'oracle est muet : tout le monde est remboursé |
| `UC5` | Un rapporteur ment : la médiane l'écarte |
| `Oracle` | Droits, dates limites, double vote, médiane |
| `Deploiement` | Il faut exactement 5 rapporteurs |
| `Refus` | Mauvais montants, mauvaises dates, offres inexistantes |

## Limites connues

- Deux rapporteurs complices parmi les trois premiers peuvent fausser un résultat.
- Les rapports sont publics : un rapporteur peut copier les autres, ou avoir un intérêt dans une offre.
- Si tous les rapporteurs utilisent la même API météo, une erreur de cette API les trompe tous.
- La liste des rapporteurs est fixe. Si trois d'entre eux disparaissent, l'oracle ne répond plus et les participants sont remboursés.

## Avancement

- [x] Contrat oracle et tests
- [x] Contrat assurance et tests
- [x] Script météo (lecture)
- [ ] Réponse du prof : faut-il rendre le script ?
- [ ] Rapport (3 à 5 pages)
- [ ] Dernière vérification dans l'IDE SmartPy

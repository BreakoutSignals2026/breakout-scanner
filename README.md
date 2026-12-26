# BreakoutSignals2026 — BREAKOUT, FAST a FAST MICRO

Repozitár od 28.10.2026 obsahuje iba tri vybrané skenery.

| Skener | Program | GitHub Actions | Režim |
| --- | --- | --- | --- |
| Klasický BREAKOUT V2.5.2 | `scanner_v25_2.py` | `.github/workflows/scanner.yml` | Alpaca PAPER, 10 US akcií, pevný SL a TP 1:2 |
| FAST V3.3.1 | `scanner_fast.py` | `.github/workflows/fast_scanner.yml` | Alpaca PAPER, 28 US akcií, trailing stop 1,2 % |
| FAST MICRO V1.1 | `scanner_fast_micro_v1.py` + `fast_micro_paper.py` + `fast_micro_v1.py` | `.github/workflows/fast_micro_scanner.yml` | Spoločný Alpaca PAPER účet, vlastné akcie + oddelená virtuálna simulácia |

## Fungovanie

- Klasický BREAKOUT používa päťminútové dáta Twelve Data. Odhadované riziko je 5 USD na obchod.
- FAST používa päťminútové IEX dáta. Odhadované riziko je 3 USD na obchod, trailing stop 1,2 %. Nemá pevný limit počtu súčasných pozícií, celkového počtu denných vstupov ani dennú stratovú brzdu. Ochrana duplicitných signálov a najviac jeden vstup do toho istého symbolu za deň ostáva zachovaná. Platia limity brokera a buying power.
- FAST MICRO má nový PAPER modul na spoločnom účte FAST/BREAKOUT, odhadované riziko 1 USD, brokerový bracket SL 0,50 % a TP 2,5R. Limity: 12 pokusov denne, 2 súčasné MICRO pozície, 1 pokus na symbol/deň a denná stratová ochrana 6 USD (realizovaný plus záporný otvorený PnL). Pôvodný virtuálny simulátor ostáva oddelený s vlastnými modelovými nákladmi a výsledkami. Používa existujúce `ALPACA_API_KEY` a `ALPACA_SECRET_KEY`.
- `equity_candle_guard.py` je spoločná kontrola uzavretých a súvislých päťminútových sviečok. `scripts/fast_micro_session.sh` spúšťa a ukladá FAST MICRO.
- Samostatný FAST virtuálny tracker bol odstránený. FAST analyzuje pôvodné technické signály priamo; FAST MICRO má potrebné funkcie na spracovanie sviečok vo vlastnom module.

PAPER workflow používajú výhradne `https://paper-api.alpaca.markets`. Rizikové rozpočty nie sú garantovaným stropom straty. Virtuálne výsledky FAST MICRO nie sú skutočné plnenia Alpaca PAPER.

### Opačný vstup FAST v Alpaca Paper

Workflow FAST používa `FAST_ENTRY_DIRECTION: "inverse"`. Po overení pôvodného signálu otvorí opačný smer. Signál BUY otvorí SHORT a signál SELL otvorí LONG. Veľkosť pozície sa počíta z ceny pre odoslanú stranu a kontrola shortovateľnosti používa tiež odoslanú stranu. Trailing stop a zatváranie na konci seansy sledujú smer skutočnej pozície.

V Alpaca majú tieto objednávky príponu `_INV`. Denník a denný súhrn rozlišujú pôvodné a opačné Paper obchody. Pre návrat na pôvodný smer nastavte `FAST_ENTRY_DIRECTION: "original"` vo workflow FAST pred nasledujúcim spustením.

## Automatické spustenie

Hlavný plánovaný štart je **09:20 America/New_York**, desať minút pred otvorením. Nové obchody sú povolené až od 09:30 NY. Keďže GitHub `schedule` opakovane nevytvoril beh načas, primárny spúšťač je pripravený cez externý HTTP časovač: [EXTERNAL_START.md](EXTERNAL_START.md). **Kým sa externé úlohy nevytvoria a neotestujú, externé spúšťanie nie je aktívne.**

Tri externé úlohy majú časové pásmo New York a časy 09:20, 09:25 a 09:30 v pracovné dni; posielajú `workflow_dispatch` bez vstupných polí. Na Slovensku hlavný štart 30.10.2026 zodpovedá 14:20, od 2.11.2026 15:20. Natívne GitHub crony 13:20/14:20 UTC zostávajú ako záloha. Workflow nemajú `preflight`; idú priamo do prvej relácie a potom do druhej. Časové, kalendárové, vstupné a EOD ochrany v programoch zostávajú zachované.

Samostatné concurrency skupiny zabraňujú dvom súčasným behom toho istého skenera; záložný štart neruší aktívny. Žiadna úloha neprekračuje 360 minút. GitHub aj externá služba môžu meškať; ani úspešný dispatch nezaručuje okamžité pridelenie runnera.

PAPER skenery zachovávajú monitorovanie, ochranu sledovaných pozícií a pokus o ich uzatvorenie približne 15 minút pred skutočným koncom seansy podľa kalendára Alpaca. Výpadok runnera alebo API môže zabrániť uzatvoreniu.

Pri manuálnom spustení vyberte vetvu `main` a kliknite na **Run workflow**. Nie sú potrebné žiadne políčka: BREAKOUT, FAST aj MICRO automaticky povoľujú bežnú PAPER seansu. MICRO používa rovnaké PAPER kľúče ako FAST/BREAKOUT a vlastný zoznam akcií.

## Akcie MICRO na spoločnom účte

MICRO PAPER aj jeho virtuálny zber používajú: **PFE, T, LYFT, UPST, KGC, CDE, HPQ, XPEV, NCLH, AG, HBAN, KEY**. Žiadna sa neprekrýva s FAST alebo BREAKOUT. Pri prekrytí po budúcej úprave zoznamov sa MICRO zastaví. Pred vstupom kontroluje existujúce pozície/objednávky; cudzie nepreberá. Vlastné objednávky rozlišuje prefixom `MICRO1_` a výsledky ukladá oddelene. Na týchto symboloch neobchodujte ručne súčasne s MICRO.

Stratégie zdieľajú buying power. Výsledky na rôznych akciách nie sú čistým porovnaním samotných stratégií. Staré virtuálne výsledky zostali zachované a patria pôvodnému zoznamu; nový zoznam platí od nasadenia tejto zmeny 30.10.2026.

## Zachované stavy a výsledky

| Skener | Súbory |
| --- | --- |
| BREAKOUT | `breakout_state_v252.json`, `breakout_results_v252.csv` |
| FAST | `breakout_state_fast_v31.json`, `breakout_trades_fast_v31.jsonl` |
| FAST MICRO virtuálny | `fast_micro_state_v1.json`, `fast_micro_signals_v1.jsonl`, `fast_micro_events_v1.jsonl`, `fast_micro_results_v1.csv` |
| FAST MICRO PAPER | `fast_micro_paper_state_v1.json`, `fast_micro_paper_results_v1.csv` |

Tieto súbory sa aktualizujú automaticky. História a stav ponechaných skenerov zostali zachované; názov `v31` pri FAST je historický a naďalej používaný. Stavové súbory nemažte počas prevádzky.

## Nastavenie

Python 3.12 a balík `requests`; workflow ho inštalujú automaticky.

GitHub Actions Secrets: `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `TELEGRAM_TOKEN`, `CHAT_ID` a pre klasický BREAKOUT aj `TWELVE_API_KEY`. Všetky tri stratégie používajú ten istý PAPER účet; MICRO nepotrebuje ďalšie kľúče. Hodnoty kľúčov nepatria do kódu. Podrobná aktivácia je v [EXTERNAL_START.md](EXTERNAL_START.md).

## Záloha pred čistením

Pred zmenou bola vytvorená vetva `backup/2026-10-28-before-keep-breakout-fast-micro`. Obsahuje pôvodný kód a commitnuté dáta. História GitHub Actions, Secrets a pozície či objednávky v Alpaca nie sú súčasťou tejto gitovej zálohy. Čistenie repozitára samo osebe neuzatvára broker pozície.

## Overenie zmien

Offline regresné testy: `python -m unittest discover -s tests -v`. Testy nepoužívajú skutočné API kľúče a neposielajú objednávky.

"""Světelný indikátor CO2 — barevný pásek, který ukazuje, jak je vydýcháno.

Čisté rozhodování bez Home Assistantu. Koordinátor dodá CO2 oblasti,
prahy a výchozí barvu s jasem; odsud se dozví, jakou barvu poslat,
nebo že výstraha skončila a co s páskem udělat potom.

**Cesta nahoru.** Výstraha začne kus pod prahem „Otevřít nad CO2"
(o délku náběhu) a k samotnému prahu dojede barva z výchozí do plné
červené a jas z desetiny na výchozí jas. Plná červená tedy svítí
přesně tehdy, kdy integrace otevírá okno.

**Cesta dolů.** Barva se nevrací zpátky k výchozí, i když CO2 klesá
— to by při vyvětrání pásek nejdřív zbělal a teprve potom zezelenal.
Pamatuje se nejvyšší hodnota výstrahy a od ní se jede plynule do
zelené, kterou pásek dosáhne na prahu „Zavřít pod CO2". Tam svítí
jeden cyklus zeleně a výstraha končí.

**Nedotažené vyvětrání.** Když CO2 klesne pod začátek náběhu, ale na
práh zavření se ani po půl hodině nedostane, výstraha skončí potichu,
bez zelené. Jinak by pásek večer zezelenal kvůli větrání, které
skončilo odpoledne.

**Po výstraze.** Pásek, který integrace kvůli výstraze rozsvítila, po
ní zase zhasne. Když ho ale mezitím zapnul někdo jiný (automatizace
po západu slunce, člověk z dashboardu), zůstane svítit a vrátí se do
normálu. Pásek, který svítil už před výstrahou, se jen vrátí.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

# Výchozí délka náběhu. Šoupátko v místnosti ji přebije.
NABEH_PPM = 55.0
# Jak dlouho smí CO2 zůstat mezi začátkem náběhu a prahem zavření,
# než se výstraha ukončí bez vyvětrání.
NEDOTAZENO_S = 30 * 60
# Odkud náběh jasu začíná, jako díl plného jasu (0–255).
JAS_ZACATEK = 26

CERVENA = (255, 0, 0)
ZELENA = (0, 255, 0)
# Teplá bílá kolem 2700 K. Jen náhrada, když pásek barvu nehlásí.
TEPLA = (255, 167, 87)


@dataclass(frozen=True)
class Prahy:
    start: float     # od tady výstraha a náběh
    plna: float      # plná červená
    konec: float     # vyvětráno


def prahy(otevrit: float, zavrit: float, nabeh: float) -> Prahy:
    """Tři hranice z prahů okna.

    Náběh delší než mezera mezi prahy by posunul začátek výstrahy pod
    práh zavření a cesta dolů by neměla kudy vést. Začátek se proto
    zastaví na prahu zavření.
    """
    return Prahy(start=max(otevrit - max(nabeh, 0.0), zavrit),
                 plna=otevrit, konec=zavrit)


@dataclass
class Stav:
    """Co si indikátor pamatuje mezi cykly. Ukládá se na disk, aby
    restart uprostřed výstrahy nenechal pásek červený napořád."""

    aktivni: bool = False
    vrchol: float = 0.0
    # od kdy je CO2 pod začátkem náběhu (cesta dolů)
    pod_startem_od: float | None = None
    # zelená už svítí, příští cyklus výstrahu ukončí
    dobiha: bool = False
    # Pásek před výstrahou nesvítil, rozsvítila ho integrace.
    rozsvitili_jsme: bool = False
    # Během výstrahy ho zapnul někdo jiný — po ní má zůstat svítit.
    cizi_zapnuti: bool = False
    # Výchozí stav pásku z doby před výstrahou. Bere se jen tam, kde
    # není Adaptive Lighting, které výchozí barvu a jas říká samo.
    puvodni_rgb: list[int] | None = None
    puvodni_jas: int | None = None
    puvodni_kelvin: int | None = None
    # Který pásek a které Adaptive Lighting výstraha drží. Když ho
    # člověk z nastavení odebere nebo vymění, je podle čeho ho vrátit.
    svetlo: str | None = None
    al: str | None = None
    # naposled odeslaná barva a jas, ať se neposílá pořád totéž
    posledni: list[int] | None = field(default=None)

    def uloz(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def nacti(cls, data: dict[str, Any] | None) -> "Stav":
        pole = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (data or {}).items() if k in pole})


@dataclass(frozen=True)
class Povel:
    """Co s páskem udělat.

    `rgb` a `jas` jsou vyplněné, když má pásek svítit barvou. `konec`
    znamená vrátit pásek do normálu; `zhasnout` k tomu říká, jestli ho
    po výstraze zhasnout.
    """

    rgb: tuple[int, int, int] | None = None
    jas: int | None = None
    konec: bool = False
    zhasnout: bool = False
    duvod: str = ""


def _omez(x: float) -> float:
    return min(max(x, 0.0), 1.0)


def _mix(a: tuple[int, ...] | list[int], b: tuple[int, ...] | list[int],
         podil: float) -> tuple[int, int, int]:
    return tuple(int(round(x + (y - x) * podil))  # type: ignore[return-value]
                 for x, y in zip(a, b))


def barva(s: Stav, co2: float, p: Prahy, zaklad_rgb: tuple[int, ...],
          zaklad_jas: int) -> tuple[tuple[int, int, int], int]:
    """Barva a jas pro aktivní výstrahu.

    Jeden vzorec pro obě cesty: dokud CO2 roste, je aktuální hodnota
    zároveň vrcholem a cesta dolů je nulová.
    """
    sirka = p.plna - p.start
    r = 1.0 if sirka <= 0 else _omez((s.vrchol - p.start) / sirka)
    dolu = s.vrchol - p.konec
    t = 0.0 if co2 >= s.vrchol or dolu <= 0 else _omez(
        (s.vrchol - co2) / dolu)
    nizky = min(JAS_ZACATEK, zaklad_jas)
    vrchol_rgb = _mix(zaklad_rgb, CERVENA, r)
    vrchol_jas = nizky + (zaklad_jas - nizky) * r
    return (_mix(vrchol_rgb, ZELENA, t),
            int(round(vrchol_jas + (zaklad_jas - vrchol_jas) * t)))


def konec(s: Stav, duvod: str) -> Povel:
    zhasnout = s.rozsvitili_jsme and not s.cizi_zapnuti
    return Povel(konec=True, zhasnout=zhasnout, duvod=duvod)


def krok(s: Stav, co2: float, p: Prahy, spanek: bool, cas_s: float,
         zaklad_rgb: tuple[int, ...], zaklad_jas: int,
         svetlo_sviti: bool) -> Povel:
    """Jeden cyklus. Mění `s` na místě a vrátí, co s páskem udělat.

    Volající po `konec` stav vynuluje sám, až pásek vrátí — do té doby
    z něj potřebuje vědět, jak pásek před výstrahou vypadal.
    """
    if spanek:
        # Ve spánku pásek nesvítí. Rozdělaná výstraha končí hned
        # a bez zelené, nikdo se na ni nedívá.
        return konec(s, "spánek") if s.aktivni else Povel()

    if not s.aktivni:
        if co2 < p.start:
            return Povel()
        s.aktivni = True
        s.vrchol = co2
        s.pod_startem_od = None
        s.dobiha = False
        s.rozsvitili_jsme = not svetlo_sviti
        s.cizi_zapnuti = False
        s.posledni = None

    if s.dobiha:
        return konec(s, "vyvětráno")
    if co2 < p.konec:
        s.dobiha = True
        return Povel(rgb=ZELENA, jas=zaklad_jas, duvod="vyvětráno")

    if co2 >= p.start:
        s.pod_startem_od = None
    elif s.pod_startem_od is None:
        s.pod_startem_od = cas_s
    elif cas_s - s.pod_startem_od >= NEDOTAZENO_S:
        return konec(s, "vyvětrání se nedotáhlo")

    s.vrchol = max(s.vrchol, co2)
    rgb, jas = barva(s, co2, p, zaklad_rgb, zaklad_jas)
    return Povel(rgb=rgb, jas=jas,
                 duvod="nahoru" if co2 >= s.vrchol else "dolů")

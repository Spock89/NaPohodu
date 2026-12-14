"""Rozhodovací jádro chytrého větrání.

Čistý Python bez závislosti na Home Assistantu, aby šlo testovat samostatně.
Logika je přenesená z odladěného Node-RED flow.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

# ---------------------------------------------------------------- konstanty

# Pojmenovaná čísla rozhodování. Zadrátovaná do výrazu jsou
# k nenalezení a nikdo neví, proč tam jsou.
# Kontrola účinku: o kolik se měřená hodnota musí zlepšit, aby se
# otevřené okno dalo považovat za užitečné. Pod tím je to v šumu čidla.
UCINEK_CO2_PPM = 50.0
UCINEK_TEPLOTA = 0.3
# Nejmenší pokles prachu, který se bere za postup. Není to odstup, na
# který se větrání spouští: ten říká, kdy se to vyplatí začít, kdežto
# tady jde o to, jestli se za jeden úsek vůbec něco pohnulo. Prach
# klesá řádově mikrogram za dvě minuty, takže po celém odstupu by se
# každý úsek jevil jako marný a prachové větrání by nikdy neuspělo.
UCINEK_PM = 1.0

# Couvání po neúspěšném pulzu: když větrání nezabírá, zkoušet to pořád
# dokola nemá cenu. Netýká se teplotního kmitání, to řeší tloušťka
# smyčky.
PAUZA_PO_PULZU_S = 15 * 60

# Na kolik dílů se doba držení polohy dělí pro další úseky sledování
# účinku. První úsek čeká celou dobu, protože dřív se zavřít nedá;
# další je kratší, aby obrat poznal dřív. Pod dvacet minut ale nemá
# smysl chodit: za kratší dobu se CO2 ani teplota v pokoji nestihnou
# posunout tak, aby se dalo poznat, jestli se něco hýbe, nebo jen
# šumí čidlo.
UCINEK_DILU = 3
UCINEK_NEJKRATSI_S = 20 * 60

PM10_NASOBEK = 1.4       # PM10 bývá tolikrát vyšší než PM2.5
PM_VYHLAZENI = 0.15      # jak rychle průměr prachu reaguje
# O kolik musí prach klesnout, aby se to počítalo za pokrok. Míň je
# šum čidla, ne zásluha větrání.
PM_POKROK = 0.5

MAGNUS_A = 17.27
MAGNUS_B = 237.7


class Akce(Enum):
    NIC = "nic"
    OTEVRIT = "otevrit"
    ZAVRIT = "zavrit"


@dataclass(frozen=True)
class Nastaveni:
    """Ladicí parametry zóny. Vše, co bylo v Node-REDu konstantou."""

    co2_otevrit: float = 800.0
    co2_zavrit: float = 700.0
    co2_noc: float = 1000.0
    co2_noc_krize: float = 1250.0

    # Hysterezní pásmo kolem cíle, zvlášť pro den a pro noc. Otevře se
    # při odchylce od cíle o „otevrit", zavře až za cílem o „zavrit" —
    # při chlazení pod cílem, při ohřevu nad ním. Obě hodnoty platí
    # souměrně pro chlazení i pro topení.
    hyst_den_otevrit: float = 2.5
    hyst_den_zavrit: float = 1.0
    hyst_noc_otevrit: float = 2.5
    hyst_noc_zavrit: float = 1.0
    # Absolutní pojistky: zavřou okno bez ohledu na to, proč je
    # otevřené. Obchází je jen ruční žádost o vyvětrání.
    mez_dolni: float = 18.0
    mez_horni: float = 27.0
    # Smí se otevřít i tehdy, když k tomu není důvod, jen pro pohodu?
    pro_pohodu: bool = True

    pm_prah: float = 35.0
    pm_prah_bez_ventilatoru: float = 50.0
    pm_prah_cisto: float = 20.0
    # o kolik musí být venku lepší, aby mělo smysl otevřít
    pm_rozdil: float = 5.0
    # bez venkovního čidla se to pozná z toho, jak prach reaguje
    # na otevřené okno
    pm_uceni_s: float = 8 * 60      # než se vzduch v místnosti promíchá
    pm_poznatek_s: float = 2 * 3600  # jak dlouho poznatek platí
    # od kterého stupně se vzduch bere za vyvětraný; „moderate" jinak
    # drží okno otevřené, i kdyby bylo CO2 na čtyřech stovkách
    pm_skok: float = 15.0
    pm_skok_min: float = 25.0

    dest_prah: float = 0.3     # nad tímhle se zavírá, i když je vynuceno
    projezd_s: int = 120
    min_drzeni_s: int = 20 * 60
    # Nárazové větrání je na čas: po téhle době se zavře, i když
    # vzduch ještě vyvětraný není.
    narazove_max_s: int = 30 * 60
    # Po marném větrání se další pokus čeká na změnu venkovních
    # podmínek, ne na hodiny. Čas je jen zástupná veličina — skutečný
    # důvod, proč to nešlo, bylo venku.
    # Jak daleko smí být venkovní teplota od cíle, než se přestane
    # otvírat pro pohodu a větrá se jen z důvodu. Platí i při vypnutém
    # nárazovém větrání — jinak by v mrazu zůstalo okno otevřené.
    narazove_odstup: float = 15.0
    zmena_podminek: float = 2.0      # o kolik °C venku, nula vypne
    nejdriv_znovu_s: float = 60 * 60  # nebo nejpozději za tuhle dobu
    obnova_s: int = 30 * 60

    # Vzduch musí dosáhnout za dojezd pásma, ne jen být lepší než
    # v pokoji. Bez té rezervy se cyklus doplazí k hraně a nikdy ji
    # nepřejde, takže větrání dojezd nikdy nedokončí.
    rezerva_venku: float = 2.0
    # Pod touhle venkovní teplotou se nechladí. Dolní hrana pásma by
    # pokoj zastavila, jenže zavření není okamžité — drží se nejkratší
    # doba držení polohy — a chlazení se řídí nejteplejším čidlem,
    # takže u okna je mezitím výrazně chladněji.
    chlazeni_min_venku: float = 7.0

    # Denní mez se odvozuje od cíle, ne od stavu při otevření ani
    # absolutně. Cíl je vidět, takže mez je předvídatelná, a zároveň
    # sleduje sezónu: v zimě s cílem 21 zavře na 19,5, v létě s cílem
    # 26 na 24,5, aniž by se muselo cokoli přenastavovat.
    # Denní hysterezní pásmo kolem cíle. Kvůli teplotě se otevře nad
    # cíl + hystereze (chlazení) nebo pod cíl − hystereze (ohřev)
    # a dojede se na protější hranu pásma, ne na cíl — po zavření přesně
    # na cíli se teplota hned vrací a cyklus začíná znovu.
    # Tloušťka noční hysterezní smyčky: o kolik se musí pokoj prohřát
    # nad noční mez, než se v noci otevře znovu, a jak těsně nad mezí
    # se ještě neotvírá. Ve dne se nepoužívá — tam je hysterezí sám
    # hystereze kolem cíle: otevírá o ni od cíle, zavírá na protější
    # dál. Dřív platila i ve dne a obě pásma se sčítala.

    noc_od: float = 22.0
    noc_do: float = 6.5


    rozpocet_stupnominut: float = 200.0
    rucni_klid_s: float = 30 * 60


@dataclass
class Vstup:
    """Naměřený stav v jednom okamžiku."""

    co2: float = 500.0
    pm25: float = 0.0
    pm10: float = 0.0
    pm_platny: bool = True
    # prach venku — bez něj se nepozná, jestli větrání pomůže
    pm25_venku: float | None = None
    pm10_venku: float | None = None

    t_in: float = 21.0          # nejchladnější místo — kondenzace, topení
    t_in_max: float | None = None   # nejteplejší místo — přehřívání, chlazení
    # Nevyplněno znamená, že venkovní teplotu neznáme — po restartu,
    # nebo když čidlo vypadlo. Není to důvod něco dělat.
    t_out: float | None = None
    # Nevyplněno znamená, že venkovní vlhkost neznáme. Rosný bod se
    # pak nepočítá, místo aby se odhadoval z vymyšleného čísla.
    rh_out: float | None = None
    cil: float = 22.0

    dest: float = 0.0
    vitr_blokuje: bool = False
    # Naměřené hodnoty větru a jeho prahy, v metrech za sekundu.
    # Jen k vypsání: rozhoduje `vitr_blokuje`, které má svou
    # hysterezi a dobu klidu. Bez čísel byla hláška „zavírám kvůli
    # větru" neověřitelná — při pohledu z okna na klid vypadala jako
    # porucha a nedalo se poznat, jestli zavřely nárazy nebo rychlost.
    vitr: float | None = None
    naraz: float | None = None
    vitr_prah: float | None = None
    naraz_prah: float | None = None
    smog: bool = False
    doma: bool = True
    spanek: bool = False
    # řídí se tahle místnost nočním klidem? Kuchyň, kde se nespí ani
    # neruší, má větrat v noci stejně jako přes den
    vetrat: bool = False
    vynuceno: bool = False
    # Plán hlásí, že se blíží návštěva. Větrá se dopředu, dokud je
    # čas — začínat na osmi stovkách CO2 ve chvíli, kdy se byt zaplní,
    # je pozdě.
    predvetrat: bool = False
    # Plán říká „zavřená okna". Je to povel, ne informace o tom, kdo
    # kde je: platí i tam, kde je povolené větrat při prázdném bytě,
    # a nepustí k oknu zónu, nárazové větrání ani pojistky. Přebít ho
    # smí jen ruka na okně.
    plan_zavreno: bool = False

    hodina: float = 12.0
    cas_s: float = 0.0

    # větrá za nás jiná zóna, takže se sami otevřeme až při krizi
    zastupce: bool = False
    # společné nárazové větrání: v mrazu otevřít všude naráz a krátce
    narazove: bool = False
    # Nárazový režim je možný: venku je tak daleko od cíle, že je každá
    # minuta otevřeného okna drahá. Narozdíl od `narazove` to neříká nic
    # o vzduchu — platí i pro větrání kvůli teplotě, které nárazové
    # větrání nespouští, ale zavřít hned se po něm chce stejně.
    narazove_mozne: bool = False
    # Žádost od místnosti v zóně, která sama okno nemá. Zóna sdílí
    # vzduch, a tím i teplo — jedno okno má obsloužit obě.
    cizi_chlazeni: bool = False
    cizi_ohrev: bool = False


@dataclass
class Pamet:
    """Stav, který přežívá mezi rozhodnutími."""

    otevreno: bool = False
    cas_povelu_s: float = -1e9
    pm_prumer: float | None = None
    vetra_se: bool = False
    rezim: str = "pulz"
    komfort_start: float | None = None
    # učení bez venkovního čidla: prach při otevření a jak dlouho
    # ještě platí poznatek, že venku je horší
    pm_pri_otevreni: float | None = None
    pm_otevreno_od_s: float | None = None
    pm_venku_horsi_do_s: float = 0.0
    # zrovna se zjistilo, že se prach tahá zvenčí
    pm_tahne_zvenci: bool = False
    # ...nebo se jen ukázalo, že větráním prach dolů nejde
    pm_bez_pokroku: bool = False
    # Nejnižší prach, na který se za tohohle otevření dostalo, a kdy
    # to bylo. Z toho se pozná, jestli větrání ještě něco dělá: jedno
    # číslo z okamžiku otevření nestačí, protože po krátkém poklesu
    # se prach umí zastavit a dál už jen stát.
    pm_nejlepsi: float | None = None
    pm_nejlepsi_od_s: float = 0.0
    # běží větrání kvůli prachu? Podle toho se pozná „začít" od
    # „dojet": začít se vyplatí až s odstupem, dojet i bez něj
    prach_se_resi: bool = False
    # po ručním zásahu se čeká na nový podnět, ať se s člověkem
    # automatika nepřetahuje
    rucni_do_s: float = 0.0
    # kdy se ruční klid nastavil. Bez toho se nepozná, jestli odpočet
    # začal teď, nebo pokračuje z dřívějška.
    rucni_od_s: float = 0.0
    # kolik pulzů po sobě skončilo, aniž by se vzduch dostal pod práh.
    # Když větrání nezabírá, nemá cenu zkoušet to pořád dokola stejně.
    pulzy_za_sebou: int = 0
    # při jaké teplotě se zavřelo kvůli chladu; znovu se otevře až po
    # návratu o tloušťku smyčky
    chladi: bool = False
    # a totéž pro opačný směr: teplejší vzduch zvenčí dohání cíl
    ohrivam: bool = False
    # kontrola účinku: kdy a s jakými hodnotami se otevřelo
    ucinek_od_s: float = 0.0
    # podmínky při marném pokusu, aby se čekalo na jejich změnu
    # Do kdy couváme po marném pulzu. Dřív se kvůli tomu posouval čas
    # posledního povelu do budoucnosti, takže se couvání tvářilo jako
    # držení stavu a drželo i den po zavření kvůli větru.
    pauza_do_s: float = 0.0
    marne_od_s: float = 0.0
    # Venkovní teplota při marném pokusu. Rozhodování se bez ní
    # nespustí, takže je tu vždycky známá — a prázdno znamená
    # „žádný marný pokus se nepamatuje".
    marne_t_out: float | None = None
    # Kvůli čemu bylo okno marně otevřené: "chlazeni", "ohrev",
    # "vzduch" (CO2 nebo prach), "pohoda" (nic nevadilo, jen bylo venku
    # příjemně). Prázdno znamená, že žádný marný pokus neproběhl.
    #
    # Rozhoduje dvě věci. Změna venku pomůže jen tím směrem, který by
    # ten důvod zachránil: chlazení chladnější vzduch, ohřev teplejší.
    # A zapomíná se podle toho, jestli ten konkrétní důvod zmizel;
    # u pohody není co zmizet, tak se nezapomíná vůbec — jinak by si
    # okno v příjemném dni otevíralo a zavíralo pořád dokola.
    marne_proc: str = ""
    # Čím pokus skončil. Důvod otevření (`marne_proc`) a důvod konce
    # jsou dvě různé věci: pulz kvůli CO2 může utnout pojistka na
    # chlad, a pak je „se vzduchem to nepomohlo" lež — vzduch k tomu
    # nestihl říct nic.
    marne_konec: str = ""
    ucinek_co2: float = 0.0
    ucinek_t_in: float = 0.0
    # prach na začátku úseku. Větrá-li se kvůli prachu, posuzuje se
    # účinek na něm: CO2 a teplota o prachovém větrání nevypovídají nic
    # a vycházelo z nich, že nezabírá, i když prach pěkně klesal.
    ucinek_pm: float = 0.0
    # kolikátý úsek sledování běží; první čeká na dobu držení, další
    # jsou kratší, aby se obrat poznal včas
    ucinek_kolikaty: int = 0
    # kolik úseků po sobě se nic nezlepšilo; po prvním se dává ještě
    # jedna šance, po druhém se zavírá
    ucinek_bez_zlepseni: int = 0
    # běží právě pulz zkrácený kvůli nárazovému větrání? Spouštěcí
    # podmínka zmizí hned, jak CO2 klesne, ale okno běží dál.
    narazove_pulz: bool = False
    # poslední skutečné rozhodnutí, ať jde dohledat, co se dělo
    posledni_akce: str = ""
    posledni_duvod: str = ""
    posledni_kdy_s: float = 0.0
    # kdy se naposledy poslala obnova. Zvlášť od času povelu, protože
    # obnova není pohyb okna — dřív restartovala dobu držení, takže se
    # při delším držení na jeho konec nikdy nedošlo.
    obnova_kdy_s: float = 0.0
    posledni_co2: float = 0.0
    posledni_t_in: float = 0.0


@dataclass
class Rozhodnuti:
    akce: Akce
    duvod: str
    # Strojový kód důvodu. Rozhodovat se podle českého textu je past:
    # „vyvětráno" obsahuje „větr" a zpráva o čistém vzduchu se pak pošle
    # jako varování před větrem.
    kod: str = ""
    limit_s: float | None = None
    t_in_korig: float = 0.0
    rosny_bod: float = 0.0
    co2: float = 0.0


# ---------------------------------------------------------------- pomocné


def teplota_skla(t_in: float, t_out: float, podil: float) -> float:
    """Teplota vnitřního povrchu zasklení.

    Sklo je vždycky chladnější než vzduch v pokoji, protože jím teplo
    uniká. Podíl říká, jakou část rozdílu teplot sklo „sežere" — horší
    okno větší. Pro trojsklo to je okolo osmi procent, pro běžné
    dvojsklo pětina, pro starší dvojsklo třetina, pro jednoduché
    zasklení přes polovinu.
    """
    return t_in - max(0.0, podil) * (t_in - t_out)


def max_vlhkost(t_in: float, t_out: float, podil: float,
                rezerva: float = 1.0) -> float:
    """Nejvyšší vlhkost v pokoji, při které se okno ještě neorosí.

    V mrazu má sklo okolo pěti stupňů a při vnitřních dvaceti dvou
    a šedesáti procentech je rosný bod kolem čtrnácti — okno se tedy
    orosí, přestože vlhkost sama o sobě vypadá rozumně. Správná horní
    mez proto není jedno číslo, ale závisí na venkovní teplotě.

    Rezerva je odstup rosného bodu od skla; bez ní by se zvlhčovalo
    přesně na hranici orosení.
    """
    povrch = teplota_skla(t_in, t_out, podil)
    if povrch >= t_in:
        # sklo je teplejší než vzduch v pokoji, orosit se nemůže
        return 100.0
    sklo = povrch - max(0.0, rezerva)
    if sklo >= t_in:
        return 100.0
    # obrácený Magnusův vzorec: jaká vlhkost dá rosný bod na skle
    horni = (MAGNUS_A * sklo) / (MAGNUS_B + sklo)
    dolni = (MAGNUS_A * t_in) / (MAGNUS_B + t_in)
    return round(min(100.0, max(0.0, 100.0 * math.exp(horni - dolni))), 1)


def rosny_bod(t: float, rh: float) -> float:
    """Magnusův vzorec. Vlhkost se ořízne, aby logaritmus nespadl."""
    rh = min(100.0, max(1.0, rh))
    g = (MAGNUS_A * t) / (MAGNUS_B + t) + math.log(rh / 100.0)
    return (MAGNUS_B * g) / (MAGNUS_A - g)


def _v_pasmu(hodina: float, od: float, do: float) -> bool:
    """Je hodina v pásmu? Pásmo může přecházet přes půlnoc."""
    if od == do:
        return False
    if od < do:
        return od <= hodina < do
    return hodina >= od or hodina < do


def nocni_utlum(hodina: float, noc_od: float, noc_do: float, utlum: float,
                predstih_min: float = 60.0, spanek: bool = False) -> float:
    """O kolik v noci posunout cíl. Kladné číslo znamená ubrat.

    Klesá se s předstihem před začátkem noci, aby to nebyl skok —
    hlavice i zdivo reagují pomalu a náhlá změna se stejně nestihne
    projevit. Zapnutý spánek platí hned, bez ohledu na hodinu, a po
    skončení noci se útlum pouští.
    """
    if utlum == 0:
        return 0.0
    if spanek:
        return round(utlum, 2)

    if _v_pasmu(hodina, noc_od, noc_do):
        return round(utlum, 2)

    predstih_h = max(predstih_min, 0.0) / 60.0
    if predstih_h <= 0:
        return 0.0

    zacatek = (noc_od - predstih_h) % 24.0
    if not _v_pasmu(hodina, zacatek, noc_od):
        return 0.0
    od_zacatku = (hodina - zacatek) % 24.0
    return round(utlum * od_zacatku / predstih_h, 2)


def cil_adaptivni(prumer_venku: float, posun: float = 0.0,
                  dolni: float = 20.0, horni: float = 27.0,
                  pritopit: float = 0.0) -> float:
    """Adaptivní komfortní teplota podle EN 16798-1."""
    zaklad = 0.33 * prumer_venku + 18.8 + posun
    return round(min(max(zaklad, dolni) + pritopit, horni), 1)


def konflikt_mezi(cil: float, otevrit: float, zavrit: float,
                  mez_dolni: float, mez_horni: float,
                  t_out: float | None = None, rezerva: float = 0.0,
                  chlazeni_min: float | None = None) -> list[str]:
    """Nesrovnalosti v nastavení pásma a pojistek.

    Každé nastavení samo o sobě vypadá rozumně, teprve dohromady dají
    chování, které nikdo nechtěl — a není to nikde vidět.

    Pojistky jsou pevná čísla, ale **cíl se hýbe**: adaptivní norma ho
    posouvá podle venkovního průměru. Hrana pásma se tedy posouvá taky
    a dvojice „pojistka uvnitř pásma" vzniká a mizí sama, aniž by se
    cokoli nastavovalo. Hlásit to pokaždé znamená budit člověka kvůli
    něčemu, co nezavinil a co ho většinu roku nestojí nic.
    #
    Proto se tyhle dvě hlásí, jen když venkovní vzduch ten směr
    doopravdy umožňuje — tedy ve chvíli, kdy by se bez pojistky
    opravdu větralo a ona to překazí. V mrazu se kvůli zablokovanému
    ohřevu venkovním vzduchem neozve nic, protože ohřívat venkovním
    vzduchem stejně nejde.
    """
    potize = []
    if otevrit <= 0 and zavrit <= 0:
        potize.append(
            "Obě hodnoty pásma jsou nulové: "
            "okno by se kvůli teplotě otevřelo i zavřelo na cíli a "
            "jezdilo by sem a tam. Zvyš aspoň jedno z nich.")
    if mez_dolni >= cil:
        potize.append(
            f"Pojistka „nevychladit pod“ {mez_dolni:.1f} °C je nad cílem "
            f"{cil:.1f} °C, takže zavře okno dřív, než se dá něco "
            f"vyvětrat. Sniž ji pod cíl.")
    if mez_horni <= cil:
        potize.append(
            f"Pojistka „nepřehřát nad“ {mez_horni:.1f} °C je pod cílem "
            f"{cil:.1f} °C, takže se okno kvůli teplu nikdy neotevře. "
            f"Zvyš ji nad cíl.")
    # Šlo by teď vůbec ohřívat, respektive chladit venkovním vzduchem?
    # Bez venkovní teploty se nedá říct nic, tak se mlčí.
    ohrev_by_sel = t_out is not None and t_out > cil + zavrit + rezerva
    chlazeni_by_slo = (t_out is not None
                       and t_out < cil - zavrit - rezerva
                       and (chlazeni_min is None or t_out > chlazeni_min))

    if ohrev_by_sel and mez_dolni > cil - otevrit:
        potize.append(
            f"Venku je {t_out:.1f} °C, dalo by se přitopit větráním, ale "
            f"pojistka „nevychladit pod“ {mez_dolni:.1f} °C je nad dolní "
            f"hranou pásma {cil - otevrit:.1f} °C (cíl {cil:.1f} °C). "
            f"Kvůli chladu se proto neotevře — pojistka zasáhne dřív.")
    if chlazeni_by_slo and mez_horni < cil + otevrit:
        potize.append(
            f"Venku je {t_out:.1f} °C, dalo by se chladit větráním, ale "
            f"pojistka „nepřehřát nad“ {mez_horni:.1f} °C je pod horní "
            f"hranou pásma {cil + otevrit:.1f} °C (cíl {cil:.1f} °C). "
            f"Chlazení se proto nerozjede — pojistka zasáhne dřív.")
    return potize


def zimni_pritapeni(prumer_venku: float, prah: float = 7.0,
                    o_kolik: float = 1.0, nabeh: float = 2.5) -> float:
    """O kolik přitopit, když je venku zima.

    Adaptivní norma je psaná na letní komfort v přirozeně větraných
    budovách: čím tepleji venku, tím vyšší teplotu lidé doma snesou.
    V zimě se jen opře o dolní hranici a dál nic.

    Přitom v mrazu chladnou stěny a okna, klesá střední radiační
    teplota a člověku je při stejném vzduchu chladněji, protože do
    studených ploch vyzařuje vlastní teplo.

    Parametry říkají: pod prahem se začne přitápět a po náběhu se
    dojde na plnou hodnotu, kde to zůstane. Dál už se nepřidává —
    hlubší mrazy na tom nic nemění a v našich šířkách se stejně
    málokdy objeví.

    Práh nula znamená vypnuto.
    """
    if prah <= 0 or o_kolik <= 0 or prumer_venku >= prah:
        return 0.0
    pod = prah - prumer_venku
    if nabeh <= 0:
        return round(o_kolik, 2)
    return round(min(pod / nabeh, 1.0) * o_kolik, 2)


def _hyst(v: "Vstup", n: "Nastaveni") -> tuple[float, float]:
    """Platné pásmo: v noci noční, jinak denní.

    Vrací odchylku pro otevření a pro zavření. Zavření je za cílem,
    tedy při chlazení pod ním a při ohřevu nad ním — proto se obě
    hodnoty používají souměrně.
    """
    if _je_noc(v.hodina, n, v.spanek):
        return n.hyst_noc_otevrit, n.hyst_noc_zavrit
    return n.hyst_den_otevrit, n.hyst_den_zavrit


def _je_noc(hodina: float, n: Nastaveni, spanek: bool) -> bool:
    """Platí noční pravidla?

    Zapnutý spánek platí vždycky, i mimo noční hodiny. Noční hodiny
    platí pro každou místnost — vyšší práh CO2 a klid v bytě nejsou
    věc jedné místnosti. Dřív se to dalo místnosti vypnout a vznikaly
    tím tři různé „klidy", u kterých nešlo poznat, který platí.
    """
    if spanek:
        return True
    if n.noc_od > n.noc_do:          # přes půlnoc
        return hodina >= n.noc_od or hodina < n.noc_do
    return n.noc_od <= hodina < n.noc_do


# ---------------------------------------------------------------- jádro


# o kolik pod původní teplotu smí místnost zůstat, než se znovu otevře


def prah_otevreni(v: Vstup, p: Pamet, n: Nastaveni) -> float:
    """Nad jakým CO2 se okno otevře.

    Jedno místo pro rozhodování i pro hlášky. Dřív si každá hláška
    počítala práh sama zjednodušeným pravidlem a slibovala jiné číslo,
    než podle kterého se rozhodovalo — ve spánku, při zastupování
    i rozdělaném větrání.
    """
    if _je_noc(v.hodina, n, v.spanek):
        # Ve spánku a při zastupování se v noci otevírá až při krizi:
        # rámus okna vzbudí spolehlivěji než oxid uhličitý.
        return n.co2_noc_krize if (v.spanek or v.zastupce) else n.co2_noc
    # Rozdělané větrání pokračuje k prahu zavření, ne k prahu otevření
    # — ale jen dokud je okno **otevřené**. Zavřené okno nic
    # rozdělaného nemá, a tak se znovu otevírá až na svém prahu.
    # Dokud tahle podmínka chyběla, pokoj, kterému se větrání
    # nedotáhlo do konce, se otevíral o celou hysterezi dřív a v
    # hlášce stálo „CO2 799 nad prahem 650".
    prah = (n.co2_zavrit if (p.vetra_se and p.otevreno)
            else n.co2_otevrit)
    if v.predvetrat:
        # Před návštěvou se větrá až na čistou hodnotu.
        prah = n.co2_zavrit
    if v.zastupce and not v.narazove:
        # větrá za nás soused, sami otevřeme až když to nestačí
        prah = max(prah, n.co2_noc)
    return prah


# O kolik musí být náraz vyšší než ustálená rychlost, aby se vyplatilo
# psát ho zvlášť. Čidlo, které nárazy nehlásí, za ně dosazuje rychlost
# a psát dvakrát totéž je jen delší hláška.
NARAZ_ROZDIL = 0.1


def _vitr_cisla(v: "Vstup") -> str:
    """Naměřený vítr do závorky, ať je hláška ověřitelná.

    Nárazy se píšou jen tehdy, když jsou doopravdy vyšší — u čidla,
    které je nehlásí, se za ně dosazuje rychlost a psát dvakrát totéž
    nemá smysl. Prahy se připojí, aby šlo poznat, které z čísel
    okno zavřelo.
    """
    if v.vitr is None and v.naraz is None:
        return ""
    casti = []
    if v.vitr is not None:
        casti.append(f"{v.vitr:.1f} m/s")
    if v.naraz is not None and (v.vitr is None or v.naraz > v.vitr + NARAZ_ROZDIL):
        casti.append(f"nárazy {v.naraz:.1f}")
    prahy = [f"{x:.0f}" for x in (v.vitr_prah, v.naraz_prah)
             if x is not None]
    if prahy:
        casti.append("práh " + " a ".join(dict.fromkeys(prahy)))
    return " (" + ", ".join(casti) + ")"


def _co_drzi(v: Vstup, pm_spatne: bool) -> str | None:
    """Co kromě CO2 drží okno otevřené — nebo ho otevřelo.

    Ruční žádost a nouzové větrání se o CO2 nestarají, takže u nich
    stojí v hlášce číslo, které samo o sobě říká opak: „větrá se,
    CO2 583" u prahu zavření 700 vypadá jako chyba, dokud není vidět,
    že to drží něco jiného.
    """
    if v.vynuceno:
        return "nouzové větrání"
    if v.vetrat:
        return "ruční žádost"
    if pm_spatne:
        return "prach"
    return None


def prah_zavreni(v: Vstup, n: Nastaveni) -> float:
    """Pod kterou hodnotou se vzduch bere za vyvětraný.

    Před návštěvou se otevírá už na prahu zavření, aby bylo čisto
    dřív, než se byt zaplní. Kdyby se na tomtéž prahu i zavíralo,
    mělo by pásmo **nulovou šířku**: o jedno ppm výš otevřít, o jedno
    níž zavřít — a okno by kmitalo, jak rychle dovolí nejkratší doba
    držení polohy. Pásmo se proto celé posune dolů o svoji šířku:
    „vyvětrat před návštěvou do čista" znamená dojet níž, ne zavřít
    hned. Šířku pásma si pořád určuješ ty, svými dvěma prahy.
    """
    if v.predvetrat:
        return n.co2_zavrit - (n.co2_otevrit - n.co2_zavrit)
    return n.co2_zavrit


def duvody(v: Vstup, p: Pamet, n: Nastaveni = Nastaveni()) -> list[str]:
    """Vyjmenuje všechno, co právě brání větrání.

    Popisek pod rozhodnutím ukáže jen ten první důvod, takže se snadno
    stane, že člověk jednu překážku odstraní a nic se nezmění. Tohle
    ukáže celý seznam.
    """
    seznam = []
    if v.t_out is None:
        # Bez venkovní teploty se nerozhoduje, takže ostatní důvody
        # nemá cenu vypisovat — nic z nich teď neplatí.
        return ["venkovní teplotu neznám, čekám na čidlo"]
    if v.vitr_blokuje:
        seznam.append("vítr" + _vitr_cisla(v))
    if v.dest > n.dest_prah:
        seznam.append(f"déšť {v.dest:.1f}")
    if not v.doma:
        seznam.append("nikdo není doma")
    if v.plan_zavreno:
        seznam.append("plán: zavřená okna")

    tin = v.t_in
    noc = _je_noc(v.hodina, n, v.spanek)

    if noc:
        seznam.append("noční klid")
        if v.zastupce:
            seznam.append("větrá za nás soused")

    # Pojistky platí celý den, ne jen v noci — a platí jen proti
    # vzduchu, který tlačí špatným směrem. Vypisovaly se dřív jen
    # v nočním bloku, takže přes den se okno nehnulo a v seznamu
    # překážek nestálo nic.
    if not v.vetrat and v.t_out is not None:
        if tin < n.mez_dolni and v.t_out < tin:
            seznam.append(f"pojistka: {tin:.1f} °C pod mezí "
                          f"{n.mez_dolni:.1f} °C")
        elif (v.t_in_max or tin) > n.mez_horni and v.t_out > (v.t_in_max
                                                              or tin):
            seznam.append(f"pojistka: {(v.t_in_max or tin):.1f} °C nad "
                          f"mezí {n.mez_horni:.1f} °C")

    prah = prah_otevreni(v, p, n)

    if v.co2 <= prah:
        seznam.append(f"CO2 {v.co2:.0f} pod prahem {prah:.0f}")
    if (v.t_out is not None and v.rh_out is not None
            and rosny_bod(v.t_out, v.rh_out) > tin - 2):
        seznam.append("rosný bod")
    if v.smog:
        seznam.append("smog venku")
    if v.cas_s < p.pm_venku_horsi_do_s:
        kolik = int((p.pm_venku_horsi_do_s - v.cas_s) / 60)
        seznam.append(f"kvůli prachu nevětrám ještě {kolik} min "
                      f"(z posledního větrání vyšlo, že se tahá "
                      f"zvenčí) — na CO2 ani teplotu to vliv nemá")
    if (v.pm25_venku is not None and v.pm25 > 0
            and v.pm25_venku > v.pm25 - n.pm_rozdil):
        seznam.append(f"prach venku je horší nebo stejný "
                      f"({v.pm25_venku:.0f} proti {v.pm25:.0f}), "
                      f"větráním to nespravím")
    if v.cas_s - p.cas_povelu_s < n.min_drzeni_s:
        zbyva = int((n.min_drzeni_s - (v.cas_s - p.cas_povelu_s)) / 60)
        seznam.append(f"drží se stav ještě {zbyva} min")

    return seznam


def _pod_cilem(v: Vstup, n: Nastaveni, t_in: float) -> bool:
    """Je v pokoji doopravdy chladno, nebo jen spadlo čidlo v okně?

    Při zavřeném okně stačí porovnat s cílem. Při otevřeném ne: čidlo
    ve okenním rámu se okamžitě stáhne k venkovní teplotě a vypadá to,
    že se místnost vychladila, přestože se nestalo nic. Proto se měří
    pokles od teploty, na které se otevíralo — stejně jako u pulzu
    a u nočního režimu.
    """
    # Jedna mez, tvoje nastavená. Dřív tu byla pevná půlstupňová pro
    # zavřené okno a nastavená pro otevřené — dvě pravidla pro totéž,
    # takže nastavení nad půl stupně se nikdy neprojevilo.
    return t_in <= v.cil - _hyst(v, n)[1]


def posledni(p: Pamet, cas_s: float) -> list[str]:
    """Co a proč se naposledy stalo. Doplněk k tomu, co teprve bude."""
    if not p.posledni_akce:
        return ["zatím nic, integrace jen sleduje"]
    pred = int((cas_s - p.posledni_kdy_s) / 60)
    kdy = f"před {pred} min" if pred else "právě teď"
    radky = [f"{p.posledni_akce} — {p.posledni_duvod} ({kdy})",
             f"tehdy CO2 {p.posledni_co2:.0f}, uvnitř "
             f"{p.posledni_t_in:.1f} °C"]
    if p.pulzy_za_sebou > 1:
        radky.append(f"{p.pulzy_za_sebou}. pulz po sobě bez vyvětrání; "
                     f"u větrání kvůli CO2 se tím prodlužují pauzy")
    return radky


def ocekavani(v: Vstup, p: Pamet, n: Nastaveni = Nastaveni()) -> list[str]:
    """Na co se čeká a co příští změnu spustí.

    Popisek říká, co se stalo. Tohle říká, co se stane — bez toho člověk
    kouká na otevřené okno u vyvětrané místnosti a neví, jestli se
    zavře za minutu, nebo za hodinu.
    """
    seznam = []
    t_in = v.t_in

    if v.cas_s < p.rucni_do_s:
        # Dokud platí ruční zásah, automatika do okna nemluví — další
        # řádky o zavírání by slibovaly něco, co se nestane. Nouzové
        # větrání je jediné, co to obchází, takže patří k tomu.
        return [f"sáhl jsi na okno, čekám na nový podnět "
                f"(ještě {int((p.rucni_do_s - v.cas_s) / 60)} min)",
                f"dřív jen při nouzovém větrání nad "
                f"{n.co2_noc_krize:.0f} ppm (teď {v.co2:.0f})"]

    zbyva = n.min_drzeni_s - (v.cas_s - p.cas_povelu_s)
    # Doba držení hlídá vždycky jen ten jeden pohyb, který přichází
    # v úvahu: u otevřeného okna zavření, u zavřeného otevření. Bez
    # pojmenování to byla věta bez podmětu — „nejdřív za 15 minut co?"
    # A v nárazovém počasí se zavírá hned, takže u otevřeného okna
    # nehlídá nic a nemá cenu ji vypisovat.
    hned_zavru = p.otevreno and (v.narazove_mozne or v.narazove
                                 or p.narazove_pulz)
    if zbyva > 0 and not hned_zavru:
        seznam.append(f"{'zavřu' if p.otevreno else 'otevřu'} nejdřív "
                      f"za {int(zbyva / 60)} min (držím stav)")
    elif p.pauza_do_s > v.cas_s and not p.otevreno:
        # Couvání se týká dalšího otevření. U otevřeného okna slibovalo
        # pokus za hodinu, zatímco se zrovna větralo — dvě věty, které
        # si přímo odporují.
        seznam.append(f"couvám po marném větrání, zkusím za "
                      f"{int((p.pauza_do_s - v.cas_s) / 60)} min")

    if p.otevreno:
        h_otevrit, h_zavrit = _hyst(v, n)
        # Že se dojíždí kus ZA cíl, musí být z řádku poznat. Jinak
        # člověk vidí teplotu pod cílem, okno pořád otevřené a nechápe,
        # na co se čeká — přitom je to celá podstata pásma: zavřít
        # přesně na cíli znamená, že se teplota hned vrátí zpátky.
        if p.chladi:
            seznam.append(f"chladím až na {v.cil - h_zavrit:.1f} °C, "
                          f"tedy kus za cíl {v.cil:.1f} (teď {t_in:.1f})")
        elif p.ohrivam:
            seznam.append(f"ohřívám až na {v.cil + h_zavrit:.1f} °C, "
                          f"tedy kus za cíl {v.cil:.1f} (teď {t_in:.1f})")
        else:
            # Větrání kvůli vzduchu čeká na vyvětrání; o teplotu se
            # starají pojistky, ne hrana pásma.
            seznam.append(f"pojistky {n.mez_dolni:.1f} a "
                          f"{n.mez_horni:.1f} °C (teď {t_in:.1f})")
        # Zavření nebrání jen CO2. „Vyvětráno" znamená všechno naráz,
        # takže se musí vyjmenovat, co zbývá — jinak člověk kouká na
        # nízké CO2 a nechápe, proč je pořád otevřeno.
        chybi = []
        # Totéž co v rozhodování: stačí běžící pulz nebo samotné
        # počasí. Zavřít hned se po chlazení chce stejně jako po CO2.
        if v.narazove or p.narazove_pulz or v.narazove_mozne:
            seznam.append("nárazový režim: zavřu hned, jak důvod "
                          "pomine")
        if v.co2 >= prah_zavreni(v, n):
            chybi.append(f"CO2 pod {prah_zavreni(v, n):.0f} "
                         f"(teď {v.co2:.0f})")
        if v.vetrat:
            chybi.append("vypnout ruční žádost o vyvětrání")
        venku_lepsi = (v.pm25_venku is None
                       or v.pm25_venku <= v.pm25 - n.pm_rozdil)
        if v.pm_platny and venku_lepsi and v.pm25 >= n.pm_prah_cisto:
            chybi.append(f"PM2.5 pod {n.pm_prah_cisto:.0f} "
                         f"(teď {v.pm25:.0f})")
        if (v.pm_platny and venku_lepsi
                and v.pm10 >= n.pm_prah_cisto * PM10_NASOBEK):
            chybi.append(f"PM10 pod 30 (teď {v.pm10:.0f})")

        if chybi:
            seznam.append("k vyvětráno chybí: " + ", ".join(chybi))
        elif p.chladi or p.ohrivam:
            # Vzduch je hotový a otevřeno drží jen teplota. Obecné
            # „čekám na pokles teploty nebo na dojezd větrání" tady
            # jen opakovalo řádek o chlazení a navíc slibovalo dojezd
            # větrání, které už žádné neběží.
            seznam.append("vzduch vyvětraný, otevřeno drží už jen "
                          + ("chlazení" if p.chladi else "ohřev"))
        else:
            seznam.append("vyvětráno, čekám na pokles teploty "
                          "nebo na dojezd větrání")
    else:
        prah = prah_otevreni(v, p, n)
        seznam.append(f"otevřu nad CO2 {prah:.0f} (teď {v.co2:.0f})")
        if (v.pm25_venku is not None and v.pm25 > 0
                and v.pm25_venku > v.pm25 - n.pm_rozdil):
            seznam.append(f"kvůli prachu neotevřu, venku je horší "
                          f"({v.pm25_venku:.0f} proti {v.pm25:.0f}) — "
                          f"větráním to nespravím")
        elif v.cas_s < p.pm_venku_horsi_do_s:
            kolik = int((p.pm_venku_horsi_do_s - v.cas_s) / 60)
            seznam.append(f"kvůli prachu nevětrám ještě {kolik} min — při "
                          f"posledním větrání stoupal, takže se tahá "
                          f"zvenčí; kvůli CO2 nebo teplotě se otevře dál")
    return seznam


def rucni_zasah(p: Pamet, n: Nastaveni | None, cas_s: float,
                otevreno: bool, klid_s: float | None = None) -> None:
    """Někdo sáhl na okno rukou. Rozdělaná akce se ruší.

    Bez tohohle by automatika po uplynutí doby držení stavu poslala
    povel znovu a přetahovala se s člověkem. Rozdělané větrání tedy
    zahodíme a počkáme na nový podnět — vyšší CO2, jiná teplota, noc.
    Ochrana proti větru a dešti se tím neruší, ta stojí nad vším.
    """
    p.otevreno = otevreno
    p.rezim = "pulz"
    p.komfort_start = None
    p.vetra_se = otevreno
    p.cas_povelu_s = cas_s
    # Délka klidu se dá předat rovnou, aby si kvůli ní nikdo nemusel
    # skládat celé nastavení — tak vznikl odpočet, který neodpovídal
    # šoupátku na dashboardu.
    # Když nepřijde ani délka klidu, ani nastavení, není z čeho ji
    # vzít — klid se pak nedrží vůbec. Dřív se v tom případě sahalo
    # na nastavení, které nebylo, a spadlo to na AttributeError.
    if klid_s is None:
        klid_s = n.rucni_klid_s if n is not None else 0.0
    p.rucni_do_s = cas_s + klid_s
    p.rucni_od_s = cas_s


def _marne_proc(p: Pamet) -> str:
    """Kvůli čemu bylo okno otevřené, když se pokus ukázal marný.

    Bere se z příznaků, kterými se otevíralo, ne z toho, na které straně
    cíle teplota zrovna je: větrání kvůli CO2 v teplém pokoji není marné
    chlazení a čekat kvůli němu na chladnější vzduch nemá smysl.

    Kontrola účinku běží před sekcí komfortu, takže příznaky ještě drží
    hodnoty z chvíle, kdy se otevíralo.
    """
    if p.chladi:
        return "chlazeni"
    if p.ohrivam:
        return "ohrev"
    return "vzduch" if p.rezim == "pulz" else "pohoda"


def rozhodni(v: Vstup, p: Pamet, n: Nastaveni = Nastaveni()) -> Rozhodnuti:
    """Vrátí, co se má s oknem stát. Paměť se upravuje na místě."""

    # Teplota se bere tak, jak ji čidlo hlásí: dopočítávaná korekce
    # by neodpovídala ničemu, co jde ověřit.
    t_in = v.t_in
    # V zimě rozhoduje nejchladnější čidlo (kondenzace, topení), v horku
    # naopak nejteplejší — nechceme pouštět vedro do přehřáté místnosti.
    t_max = v.t_in_max if v.t_in_max is not None else v.t_in
    dew = (rosny_bod(v.t_out, v.rh_out)
           if v.t_out is not None and v.rh_out is not None else -99.0)

    # Nárazový režim: zavírá se hned, bez čekání na nejkratší dobu
    # držení polohy. Čte se dřív, než si to některá větev stihne přepsat: pulz se
    # při zavření ruší, a to je právě ten okamžik, kdy se ptáme.
    # Stačí jedna ze tří věcí: běžící nárazové větrání, pulz, který
    # se s ním otevřel, nebo samotné počasí. To poslední přibylo
    # kvůli chlazení a ohřevu: ty nárazové větrání nespouští, protože
    # to je věc vzduchu — ale jakmile důvod doběhne, je v mrazu každá
    # minuta navíc stejně drahá, ať se větralo kvůli čemukoli.
    narazove = bool(v.narazove or p.narazove_pulz or v.narazove_mozne)

    def hotovo(akce: Akce, duvod: str, limit_s: float | None = None,
               kod: str = "") -> Rozhodnuti:
        return Rozhodnuti(akce, duvod, kod, limit_s, round(t_in, 2),
                          round(dew, 1), v.co2)

    def otevri(duvod: str, limit_s: float | None, *, hned: bool = False,
               kod: str = "") -> Rozhodnuti:
        return _povel(True, duvod, limit_s, hned, kod)

    def zavri(duvod: str, *, hned: bool = False, kod: str = "") -> Rozhodnuti:
        return _povel(False, duvod, None, hned, kod)

    def _povel(chci_otevreno: bool, duvod: str, limit_s: float | None,
               hned: bool, kod: str = "") -> Rozhodnuti:
        limit = n.projezd_s if hned else max(n.projezd_s, n.min_drzeni_s)
        # Couvání po marném pulzu brzdí jen otevírání; zavřít se smí
        # vždycky, jinak by okno zůstalo otevřené kvůli pauze.
        if (chci_otevreno and not hned and p.pauza_do_s > v.cas_s
                and v.co2 <= n.co2_noc_krize and not v.vetrat):
            zbyva_p = int((p.pauza_do_s - v.cas_s) / 60)
            return hotovo(Akce.NIC,
                          f"couvám po marném větrání, zkusím za "
                          f"{zbyva_p} min", kod="pauza")
        if v.cas_s - p.cas_povelu_s < limit:
            zbyva = int(limit - (v.cas_s - p.cas_povelu_s))
            chci = "otevřít" if chci_otevreno else "zavřít"
            if zbyva >= 60:
                kolik = f"{zbyva // 60} min"
            else:
                kolik = f"{zbyva} s"
            return hotovo(Akce.NIC, f"chci {chci}, držím stav ještě {kolik}",
                          kod="drzeni")
        if chci_otevreno and not p.otevreno:
            # od čeho se měří, jestli větrání zabírá
            p.ucinek_od_s = v.cas_s
            p.ucinek_co2 = v.co2
            p.ucinek_t_in = t_in
            p.ucinek_pm = v.pm25
        elif not chci_otevreno:
            # Pozorování patří k jednomu otevření. Bez nulování se
            # počítalo od prvního otevření v historii a vycházely z toho
            # stovky minut.
            p.ucinek_od_s = 0.0
            p.ucinek_kolikaty = 0
            p.ucinek_bez_zlepseni = 0
            p.chladi = False
            p.prach_se_resi = False
            # Rozdělané větrání skončilo. Dokud se příznak držel i po
            # zavření, počítal se příští práh otevření z prahu
            # zavírání — pokoj se pak otevíral o celou hysterezi dřív,
            # než má, a v hlášce stálo „CO2 846 nad prahem 625",
            # přestože se otevírat má až nad osmi sty.
            p.vetra_se = False
        p.otevreno = chci_otevreno
        p.cas_povelu_s = v.cas_s
        p.posledni_akce = "otevřít" if chci_otevreno else "zavřít"
        p.posledni_duvod = duvod
        p.posledni_kdy_s = v.cas_s
        p.posledni_co2 = v.co2
        p.posledni_t_in = t_in
        return hotovo(Akce.OTEVRIT if chci_otevreno else Akce.ZAVRIT,
                      duvod, limit_s, kod)

    def _marny(duvod: str, kod: str = "bez_ucinku",
               konec: str = "") -> Rozhodnuti:
        """Zavření pro marné větrání i s tím, co si k němu pamatujeme.

        Počítadlo marných pulzů a čas posledního pokusu se zapisují
        **až když povel opravdu projde**. Dokud se zapisovaly rovnou,
        přičítalo se každou minutu, co zavření čekalo na nejkratší
        dobu držení polohy — za tři minuty držení narostlo počítadlo
        o tři a pauzy před dalším pokusem se tím zbytečně natahovaly.

        Důvod marnosti se bere ještě před povelem: zavření shazuje
        příznak chlazení, takže potom už by se nepoznal.
        """
        proc = _marne_proc(p)
        # V nárazovém režimu se zavírá hned, stejně jako u všech
        # ostatních důvodů. Marné větrání je k tomu ten nejsilnější
        # důvod: stojí teplo a nevrací za to nic. Dřív tu doba držení
        # platila dál, takže karta slibovala „zavřu hned, jak důvod
        # pomine" a přitom čekala — a nešlo poznat, proč.
        r = zavri(duvod, hned=narazove, kod=kod)
        if r.akce is Akce.ZAVRIT:
            p.pulzy_za_sebou += 1
            p.marne_od_s = v.cas_s
            p.marne_t_out = v.t_out
            p.marne_proc = proc
            p.marne_konec = konec or "bez_ucinku"
        return r

    def beze_zmeny(duvod: str, chci_otevreno: bool | None = None) -> Rozhodnuti:
        # obnova povelu, kdyby se stav rozešel se skutečností (ne v noci)
        if (chci_otevreno is not None
                and not _je_noc(v.hodina, n, v.spanek)
                and v.cas_s - max(p.cas_povelu_s,
                                  p.obnova_kdy_s) > n.obnova_s):
            p.obnova_kdy_s = v.cas_s
            # Skutečný důvod se veze s sebou. Bez něj se v diagnostice
            # objevilo jen „obnova povelu" a nebylo poznat, proč je
            # okno vlastně otevřené.
            return hotovo(Akce.OTEVRIT if chci_otevreno else Akce.ZAVRIT,
                          ("obnova povelu: "
                           + ("otevřít" if chci_otevreno else "zavřít")
                           + f" — {duvod}"),
                          kod="obnova")
        return hotovo(Akce.NIC, duvod)

    # --- 1. vítr ---------------------------------------------------
    if v.vitr_blokuje:
        if not p.otevreno:
            return beze_zmeny("vítr, zavřeno" + _vitr_cisla(v), False)
        p.rezim = "pulz"
        return zavri("zavírám kvůli větru" + _vitr_cisla(v),
                     hned=True, kod="vitr")

    # --- 1b. déšť ---------------------------------------------------
    # Ochrana bytu stojí nad ručním rozhodnutím stejně jako vítr.
    if v.dest > n.dest_prah:
        if not p.otevreno:
            return beze_zmeny("prší, zavřeno", False)
        p.rezim = "pulz"
        return zavri(f"zavírám kvůli dešti ({v.dest:.1f} mm/h)",
                     hned=True, kod="dest")

    # --- 2. nikdo doma ---------------------------------------------
    if not v.doma:
        if not p.otevreno:
            return beze_zmeny("nikdo není doma")
        p.rezim = "pulz"
        return zavri("nikdo není doma", hned=True, kod="pryc")

    # --- 2b. čerstvý ruční zásah ------------------------------------
    # Ochrana výš už proběhla, takže vítr a déšť okno zavřou i tak.
    if v.cas_s < p.rucni_do_s:
        zbyva = int((p.rucni_do_s - v.cas_s) / 60)
        return hotovo(Akce.NIC,
                      f"sáhl jsi na okno, nechávám to na tobě "
                      f"(ještě {zbyva} min)", kod="rucni_zasah")

    # --- 2c. plán: zavřená okna --------------------------------------
    # Povel z kalendáře, ne informace o obsazenosti. Stojí tady, tedy
    # hned za ručním zásahem: ruka na okně ho na nastavenou dobu
    # přebije, všechno ostatní pod ním — vynucené větrání, pojistky,
    # zóna i nárazové větrání — už ne. Zavírá se hned, bez čekání na
    # nejkratší dobu držení: zavřené okno nikoho neobtěžuje a o nic
    # jiného u prázdného patra nejde.
    if v.plan_zavreno:
        if not p.otevreno:
            return beze_zmeny("plán: zavřená okna")
        p.rezim = "pulz"
        return zavri("plán: zavřená okna", hned=True, kod="plan_zavreno")

    # --- 3. ruční otevření -----------------------------------------
    if v.vynuceno:
        if p.otevreno:
            return beze_zmeny("ručně otevřeno", True)
        return otevri("ručně otevřeno", None, hned=True, kod="rucni")

    # Bez venkovní teploty se podle teploty nerozhoduje. Po restartu
    # čidlo chvíli nehlásí a dřív se místo něj použila vymyšlená
    # hodnota, na jejíž základ se zavíralo okno.
    if v.t_out is None:
        return beze_zmeny("venkovní teplotu neznám, čekám na čidlo",
                          p.otevreno)

    # Otevřené okno bez záznamu se přijme za vlastní. Stávalo se to,
    # když povel přišel na okno, které už otevřené bylo — paměť se
    # plnila jen při přechodu ze zavřeného. Diagnostika pak tvrdila, že
    # okno otevřel někdo jiný, přestože o řádek výš stál náš povel.
    if p.otevreno and p.ucinek_od_s <= 0:
        p.ucinek_od_s = v.cas_s
        p.ucinek_co2 = v.co2
        p.ucinek_t_in = t_in
        p.ucinek_pm = v.pm25

    # --- 3b. zabírá to vůbec? ----------------------------------------
    # Marně otevřené okno v zimě stojí teplo a nic za to nevrací.
    # Když se po nastavené době nezlepšilo ani CO2, ani teplota, zavře
    # se a chvíli se to nezkouší. Nouzové větrání a tvoje ruční žádost
    # tím neprochází, ty mají přednost.
    # Účinek se ověří, jakmile uplyne nejkratší doba držení polohy —
    # dřív to nemá smysl, protože zavřít stejně nejde. Dvě různé doby
    # na jednu věc jen pletly.
    # Posuzuje se poslední úsek, ne celé větrání od otevření. Dřív se
    # porovnávalo proti okamžiku otevření, takže větrání, které zabralo
    # na začátku a pak se zastavilo, prošlo navždycky.
    #
    # Zhoršení a zastavení nejsou totéž. Zastavení se pozná až na konci
    # úseku, protože pomalé větrání potřebuje čas. Zhoršení se pozná
    # kdykoli, protože čekat na konec úseku znamená nechat okno dál
    # tahat dovnitř, co nechceme.
    prvni = p.ucinek_kolikaty == 0
    # Další úsek je třetina doby držení, nejméně dvacet minut. Nikdy
    # ale není delší než ta doba sama: u krátkého držení by jinak
    # druhé posouzení přišlo později než to první a sledování účinku
    # by se krátkým nastavením paradoxně zpomalilo.
    dalsi_usek = min(max(n.min_drzeni_s / UCINEK_DILU,
                         UCINEK_NEJKRATSI_S), n.min_drzeni_s)
    ucinek_po = n.min_drzeni_s if prvni else dalsi_usek
    # Na poznatek, že se prach tahá zvenčí, tahle kontrola nesahá:
    # ten je měřený a má svůj vlastní výrok. Jinak mu „dávám tomu
    # ještě jeden úsek“ dalo přednost a okno zůstalo o úsek dýl
    # otevřené přesně proto, že tahalo prach dovnitř. Bere se trvalejší
    # z obou příznaků — ten druhý se spotřebuje v tom kole, kdy se
    # zavírá, takže z něj tady není co přečíst.
    tahne_zvenci = v.cas_s < p.pm_venku_horsi_do_s
    if (p.otevreno and n.min_drzeni_s > 0 and p.ucinek_od_s > 0
            and v.co2 <= n.co2_noc_krize and not tahne_zvenci
            and not v.vetrat and not v.vynuceno):
        uplynulo = v.cas_s - p.ucinek_od_s
        lepsi_co2 = v.co2 <= p.ucinek_co2 - UCINEK_CO2_PPM
        # Pokrok se měří k tomu, kam větrání doopravdy míří: chlazení
        # dojíždí na dolní hranu pásma, ohřev na horní — ne na cíl.
        # Dokud se počítala vzdálenost od cíle, vypadalo úspěšné
        # chlazení jako zhoršení přesně ve chvíli, kdy pokoj cíl přešel
        # a mířil na hranu pásma. Okno se pak zavřelo s hláškou
        # „zhoršuje se to", přestože se vychladilo o dva stupně.
        # Příznaky chlazení a ohřevu jsou tu ještě z minulého kola,
        # tedy z toho větrání, které zrovna běží — a právě o to jde.
        # Nárazový pulz se o teplotě neposuzuje. Běží právě proto, že
        # je venku daleko od cíle — teplota se tedy vzdalovat bude, to
        # je jeho cena, ne důkaz, že nefunguje. Platí se za ni tím, že
        # se zavře, jakmile důvod pomine, a hlídají ji pojistky.
        # Posuzuje se proto jen to, kvůli čemu je okno otevřené.
        #
        # Navíc: nárazové větrání obchází nejkratší dobu držení, takže
        # půjčovat si od ní měřítko na teplotu nedává smysl — v tom
        # režimu neplatí ani pro zavírání.
        narazovy_pulz = bool(p.narazove_pulz or v.narazove)
        kam = _hyst(v, n)[1]
        mira = (v.cil - kam if p.chladi
                else v.cil + kam if p.ohrivam else v.cil)
        blize = (not narazovy_pulz and abs(t_in - mira)
                 <= abs(p.ucinek_t_in - mira) - UCINEK_TEPLOTA)
        horsi_co2 = v.co2 >= p.ucinek_co2 + UCINEK_CO2_PPM
        dal = (not narazovy_pulz and abs(t_in - mira)
               >= abs(p.ucinek_t_in - mira) + UCINEK_TEPLOTA)
        # Větrá-li se kvůli prachu, posuzuje se i prach. Jinak prachové
        # větrání nemělo jak uspět: CO2 při něm nemusí klesat (nemusí
        # být vysoké) a teplota se při otevřeném okně vždycky vzdaluje,
        # takže už první úsek vyšel jako „zhoršuje se to“. Zavřelo se,
        # prach zůstal, za čtvrt hodiny se otevřelo znovu — a takhle
        # pořád, klidně stokrát za den.
        #
        # Příznak je tu ještě z minulého kola, tedy z toho větrání,
        # které zrovna běží — stejně jako u chlazení a ohřevu.
        prach = p.prach_se_resi and v.pm_platny
        lepsi_pm = prach and v.pm25 <= p.ucinek_pm - UCINEK_PM
        # Opačný směr se tu neposuzuje: rostoucí prach při otevřeném
        # okně znamená, že se tahá zvenčí, a to má svůj vlastní výrok
        # o pár řádků níž. Kdyby ho tahle kontrola předběhla, zavřelo
        # by se sice správně, ale pod hláškou „zhoršuje se to“, ze
        # které se nic nepozná.
        #
        # Prachové větrání se nezastaví na venkovní hodnotě, ale na
        # tom, kde přestane klesat: poslední mikrogramy se dobírají
        # tak pomalu, že se za ně nevyplatí držet okno. Dojetí má svůj
        # vlastní výrok. Za marné se označit nesmí a „zhoršuje se to“
        # se o něm říct nedá — prach zrovna spadl o pět mikrogramů,
        # jen už dál nejde. Dřív to obojí platilo a okno se otevíralo
        # pořád dokola: větrání kleslo s prachem na venkovní hodnotu,
        # zavřelo se jako marné, paměť marnosti smazal čistý vzduch
        # a za čtvrt hodiny se jelo znovu.
        # Rostoucí prach je něco jiného než dojetí a jmenuje se „tahá
        # se zvenčí" — proto se tu žádá, aby prach vůči začátku úseku
        # nestoupl.
        dojel_prach = (prach and not lepsi_pm and v.pm25 <= p.ucinek_pm
                       and v.co2 < prah_zavreni(v, n) and not v.vetrat)
        # Za zhoršení se bere jen stav, kdy se nezlepšilo vůbec nic.
        # V zimě teplota při větrání klesá vždycky, takže sama o sobě
        # zhoršení neznamená — jinak by se zavřelo i větrání, které
        # zrovna úspěšně snižuje CO2.
        pomohlo = lepsi_co2 or blize or lepsi_pm
        zhorseni = ((horsi_co2 or dal) and not pomohlo
                    and not dojel_prach)
        konec_useku = uplynulo >= ucinek_po

        def _mereni() -> str:
            """Co se za ten úsek stalo, i s tím, co se čekalo.

            Samotná dvojice čísel mate: „CO2 846 → 819" vypadá jako
            zlepšení, a hláška přitom zavírá. Chybí v ní měřítko —
            o kolik to mělo klesnout, aby se větrání vyplatilo.
            """
            co2_kus = f"CO2 {p.ucinek_co2:.0f} → {v.co2:.0f}"
            if v.co2 > p.ucinek_co2:
                co2_kus += " (stoupá)"
            elif not lepsi_co2:
                co2_kus += f" (čekal jsem aspoň o {UCINEK_CO2_PPM:.0f} míň)"
            t_kus = f"teplota {p.ucinek_t_in:.1f} → {t_in:.1f} °C"
            if dal:
                t_kus += " (od cíle dál)"
            kus = f"{co2_kus}, {t_kus}"
            if prach:
                kus += f", PM2.5 {p.ucinek_pm:.0f} → {v.pm25:.0f}"
            return kus

        if konec_useku and dojel_prach:
            venku = ("" if v.pm25_venku is None
                     else f" (venku {v.pm25_venku:.0f})")
            p.pulzy_za_sebou = 0        # povedlo se, couvání se ruší
            return zavri(f"prach už dál neklesá, PM2.5 {v.pm25:.0f}"
                         + venku, hned=narazove, kod="cisto")

        if zhorseni and uplynulo >= dalsi_usek:
            # Vzduch, který se pořád zlepšuje — jen pomaleji, než je
            # práh — dostane ještě jeden úsek, stejně jako větrání,
            # kterému se zatím nehýbe nic. Druhý a další úsek je
            # třetina doby držení, tedy u hodinové kolem dvaceti
            # minut, a to je na výměnu vzduchu krátká doba: zavřít
            # kvůli teplotě větrání, které svou práci dělá, jen pomalu,
            # znamená utnout ho v půlce. Když CO2 stoupá, čekat není
            # na co a zavírá se hned.
            if v.co2 < p.ucinek_co2 and p.ucinek_bez_zlepseni == 0:
                p.ucinek_bez_zlepseni = 1
                p.ucinek_od_s = v.cas_s
                p.ucinek_co2 = v.co2
                p.ucinek_t_in = t_in
                p.ucinek_pm = v.pm25
                p.ucinek_kolikaty += 1
                return beze_zmeny(
                    f"vzduch se lepší pomalu, dávám tomu ještě jeden "
                    f"úsek (CO2 {v.co2:.0f}, {t_in:.1f} °C)", True)
            # Zavírá se hned, jak se pozná, že to nestojí za to —
            # nejkratší doba držení polohy ale platí dál, ta je od
            # toho, aby okno nelítalo, a obcházet ji by znamenalo ji
            # zrušit. „Zhoršuje se to" byla lež vždycky, když CO2
            # klesalo, jen pomalu: zavíralo se kvůli teplu, které okno
            # tahalo dovnitř, a hláška mluvila o vzduchu.
            return _marny(f"nevyplácí se to: za {int(uplynulo / 60)} min "
                          + _mereni())

        if konec_useku and not pomohlo and not dojel_prach:
            # První úsek bez zlepšení ještě není důvod zavírat —
            # větrání se může rozjet pomalu. Zavírá se až po druhém
            # v řadě; zhoršení se řeší výš a hned.
            if p.ucinek_bez_zlepseni == 0:
                p.ucinek_bez_zlepseni = 1
                p.ucinek_od_s = v.cas_s
                p.ucinek_co2 = v.co2
                p.ucinek_t_in = t_in
                p.ucinek_pm = v.pm25
                p.ucinek_kolikaty += 1
                return beze_zmeny(
                    f"zatím se nic nehýbe, dávám tomu ještě jeden úsek "
                    f"(CO2 {v.co2:.0f}, {t_in:.1f} °C"
                    + (f", PM2.5 {v.pm25:.0f}" if prach else "") + ")",
                    True)
            return _marny(f"nehýbe se to: za {int(uplynulo / 60)} min "
                          + _mereni())

        if konec_useku:
            # úsek dopadl dobře, další se posuzuje od těchhle hodnot
            p.ucinek_bez_zlepseni = 0
            p.ucinek_od_s = v.cas_s
            p.ucinek_co2 = v.co2
            p.ucinek_t_in = t_in
            p.ucinek_pm = v.pm25
            p.ucinek_kolikaty += 1

    # --- 3c. absolutní pojistky --------------------------------------
    # Zavřou okno bez ohledu na to, proč je otevřené, a nic jiného
    # neotevřou. Obchází je jen ruční žádost o vyvětrání — v mrazu je
    # vymrzlý pokoj horší problém než dusno.
    if not v.vetrat and v.t_out is not None:
        # Pojistka platí jen proti vzduchu, který tlačí špatným směrem.
        # Zavřít okno, které zrovna chladí přehřátý pokoj, by bylo
        # proti smyslu.
        chladi_nas = v.t_out < t_in
        hreje_nas = v.t_out > t_max
        # Pojistka přebije i krizové CO2 — vymrzlý nebo rozpálený byt
        # je horší problém než dusno. Musí to ale přiznat: karta jinde
        # slibuje, že se při krizi otevře i ve spánku, a tady se to
        # nestane. Bez téhle věty nebylo z ničeho poznat, že slib
        # neplatí.
        krize = (" — i přes CO2 "
                 f"{v.co2:.0f} nad krizovým prahem "
                 f"{n.co2_noc_krize:.0f}") if v.co2 > n.co2_noc_krize else ""

        # Pulz, který pojistka utne dřív, než mu jediný úsek dopadl
        # dobře, byl k ničemu — a bere se tedy jako marný. Bez toho
        # pokoj přesně na mezi kmital donekonečna: otevřelo se kvůli
        # vzduchu, do dvou minut teplota klesla pod mez, zavřelo se,
        # pokoj se ohřál zpátky na mez a šlo to znovu. Kontrola účinku
        # se k tomu nedostala, protože na posouzení je takový pulz
        # příliš krátký.
        #
        # Rozhoduje počet dobře dopadlých úseků, ne délka toho
        # posledního: ten se na konci každého úseku počítá znovu od
        # nuly, takže podle délky by vypadalo jako marné i větrání,
        # které pojistka utne těsně po úspěšném úseku.
        nic_neukazal = p.ucinek_od_s > 0 and p.ucinek_kolikaty == 0
        # Ostré srovnání: na hranici se nic neděje, jinak by se při
        # rovnosti zavřelo a už nikdy neotevřelo.
        if t_in < n.mez_dolni and chladi_nas:
            if p.otevreno:
                duvod = (f"pojistka: kleslo na {t_in:.1f} °C "
                         f"(mez {n.mez_dolni:.1f})")
                if nic_neukazal:
                    return _marny(duvod + " — na to je tu moc chladno",
                                  kod="pojistka", konec="chlad")
                return zavri(duvod, hned=narazove, kod="pojistka")
            return beze_zmeny(
                f"pojistka: {t_in:.1f} °C pod mezí "
                f"{n.mez_dolni:.1f} °C" + krize, False)
        if t_max > n.mez_horni and hreje_nas:
            if p.otevreno:
                duvod = (f"pojistka: vyšplhalo na {t_max:.1f} °C "
                         f"(mez {n.mez_horni:.1f})")
                if nic_neukazal:
                    return _marny(duvod + " — na to je tu moc horko",
                                  kod="pojistka", konec="teplo")
                return zavri(duvod, hned=narazove, kod="pojistka")
            return beze_zmeny(
                f"pojistka: {t_max:.1f} °C nad mezí "
                f"{n.mez_horni:.1f} °C" + krize, False)

    # --- 4. vzduch --------------------------------------------------
    if p.pm_prumer is None:
        p.pm_prumer = v.pm25
    pm_skok = (v.pm_platny
               and v.pm25 > p.pm_prumer + n.pm_skok
               and v.pm25 > n.pm_skok_min)
    if v.pm_platny:
        p.pm_prumer += (v.pm25 - p.pm_prumer) * PM_VYHLAZENI

    if v.pm_platny:
        pm_spatne = ((v.pm25 > n.pm_prah
                      or v.pm10 > n.pm_prah * PM10_NASOBEK or pm_skok)
                     and not v.smog)
    else:
        pm_spatne = ((v.pm25 > n.pm_prah_bez_ventilatoru
                      or v.pm10 > n.pm_prah_bez_ventilatoru * PM10_NASOBEK)
                     and not v.smog)

    # Kam až se prach za tohohle otevření dostal. Vede se vždycky,
    # i s venkovním čidlem: otázka „klesá ještě?" je o téhle místnosti
    # a odpověď na ni nemá s venkovním čidlem co dělat. Půl mikrogramu
    # je šum, ne pokrok.
    if p.otevreno and v.pm_platny:
        if p.pm_nejlepsi is None or v.pm25 < p.pm_nejlepsi - PM_POKROK:
            p.pm_nejlepsi = v.pm25
            p.pm_nejlepsi_od_s = v.cas_s
    else:
        p.pm_nejlepsi = None
        p.pm_nejlepsi_od_s = 0.0

    # Prach smí držet okno otevřené jen dokud opravdu klesá. Dřív
    # stačilo, že je nad prahem: po vyvětrání CO2 zůstalo okno v mrazu
    # otevřené dál a čekalo, až prach spadne pod mez — jenže když se
    # tahá zvenčí nebo se zastavil na venkovní hodnotě, nespadne nikdy.
    # Prvních pár minut se nepočítá, než se vzduch v místnosti
    # promíchá; prach se v nich umí nejdřív zvednout.
    #
    # Zavřít kvůli tomu samo o sobě nejde — prach není důvod zavírat.
    # Jen přestane být důvodem zůstat otevřený, a okno se pak zavře
    # tehdy, když o ně nestojí ani nic jiného.
    # Ptát se má smysl jen tam, kde prach vůbec něco drží. V čistém
    # pokoji se nic nezlepšuje prostě proto, že není co — a brát to
    # jako „nejde to dolů" by zamklo prachové větrání i tam, kde by
    # jednou bylo potřeba.
    prach_klesa = True
    if (p.otevreno and v.pm_platny and p.pm_nejlepsi_od_s > 0
            and v.pm25 >= n.pm_prah_cisto):
        prach_klesa = v.cas_s - p.pm_nejlepsi_od_s < n.pm_uceni_s
        if not prach_klesa and not v.narazove:
            # Zapamatovat se to musí, jinak by okno kmitalo: zavře se,
            # prach je pořád nad prahem, a tím pádem si o otevření
            # hned řekne znovu. Při nárazovém větrání se to
            # nezapisuje — místnost tehdy vidí nejhorší prach z celého
            # bytu, ne svůj, a z cizího čísla se o svém okně nic
            # odvodit nedá.
            p.pm_venku_horsi_do_s = max(p.pm_venku_horsi_do_s,
                                        v.cas_s + n.pm_poznatek_s)
            p.pm_bez_pokroku = True

    # Venkovní prach rozhoduje, jestli má větrání vůbec smysl. Když je
    # venku horší, otevřením se to nezlepší — jen by se větralo dokola
    # a hodnota by rostla. Bez venkovního čidla se řídíme jen příznakem
    # smogu, tedy jako dřív.
    pm_venku_lepsi = True
    if v.pm25_venku is not None:
        # Začít se vyplatí, až když je venku čistěji o nastavený
        # odstup. Rozjeté větrání ale dojede, dokud je venku čistěji
        # vůbec. Dřív se odstup používal na obojí, takže se zavřelo
        # přesně tam, kde se přestalo vyplácet — prach o ten odstup
        # zase narostl a jelo se znovu. Okno kmitalo a nepřinášelo nic.
        # Rozjeté větrání dojede, dokud je venku čistěji vůbec — ale
        # opravdu čistěji: při rovnosti už nemá co přinést a bez
        # ostrého srovnání by běželo dál a jen tahalo teplo.
        def _lepsi(venku: float, uvnitr: float) -> bool:
            if p.prach_se_resi:
                return venku < uvnitr
            return venku <= uvnitr - n.pm_rozdil

        pm_venku_lepsi = _lepsi(v.pm25_venku, v.pm25)
        if v.pm10_venku is not None and v.pm10 > 0:
            pm_venku_lepsi = pm_venku_lepsi and _lepsi(v.pm10_venku,
                                                       v.pm10)
    else:
        # Bez venkovního čidla se to pozná z chování: když prach uvnitř
        # při otevřeném okně stoupá, tahá se dovnitř. Poznatek pár hodin
        # vydrží, ať se okno nezkouší otevřít každou minutu.
        if v.narazove:
            # Při nárazovém větrání vidí místnost nejhorší prach
            # z celého bytu, ne svůj vlastní. Z cizí hodnoty se o svém
            # okně nedá odvodit nic — stoupne-li prach vedle, vypadalo
            # by to, že si ho tahá dovnitř, a zavřela by na hodiny.
            pass
        elif p.otevreno and v.pm_platny:
            if p.pm_pri_otevreni is None:
                p.pm_pri_otevreni = v.pm25
                p.pm_otevreno_od_s = v.cas_s
            elif (p.pm_otevreno_od_s is not None
                    and v.cas_s - p.pm_otevreno_od_s >= n.pm_uceni_s
                    and v.pm25 > p.pm_pri_otevreni + n.pm_rozdil):
                p.pm_venku_horsi_do_s = v.cas_s + n.pm_poznatek_s
                # Ať je to v kartě poznat: zavírá se proto, že se prach
                # tahá zvenčí, ne proto, že je vyvětráno.
                p.pm_tahne_zvenci = True
        else:
            p.pm_pri_otevreni = None
            p.pm_otevreno_od_s = None
        pm_venku_lepsi = v.cas_s >= p.pm_venku_horsi_do_s

    # Poznatek platí i tam, kde je venkovní čidlo: „větráním to dolů
    # nejde" je zjištění o téhle místnosti, ne o porovnání čísel.
    if v.cas_s < p.pm_venku_horsi_do_s:
        pm_venku_lepsi = False
    if not pm_venku_lepsi or not prach_klesa:
        pm_spatne = False          # větráním se prach nespraví
    # Zapisuje se i v tom kole, kdy se teprve otevírá — okno je v té
    # chvíli ještě zavřené, a právě proto se příznak dřív nenastavil
    # nikdy: hned v dalším kole už prach na odstup nedosáhl.
    if pm_spatne:
        p.prach_se_resi = True
    elif not p.otevreno:
        p.prach_se_resi = False

    pm_cisto = (not pm_spatne
                and (not v.pm_platny
                     or not pm_venku_lepsi
                     or not prach_klesa
                     or (v.pm25 < n.pm_prah_cisto and v.pm10 < n.pm_prah_cisto * PM10_NASOBEK)))

    # Nárazové větrání se pozná z běžícího pulzu, ne jen z toho, jestli
    # je zrovna čím ho spustit. Příznak zvenčí platí, dokud je CO2 nad
    # prahem otevření, kdežto zavírá se až pod prahem zavření — v tu
    # chvíli je dávno pryč. Zavřít hned by se tedy nestihlo nikdy
    # a nárazové větrání nedělalo nic jiného než běžné.
    #
    # Práh, o kterém mluví otevírací hláška, je ten **překročený**, ne
    # ten, ke kterému se pak dojíždí. Rozdělané větrání pokračuje
    # k prahu zavření, takže po nastavení příznaku by hláška u čerstvě
    # otevřeného okna tvrdila „CO2 900 nad prahem 700", přestože se
    # otevřelo na osmistovce.
    # Rozdělané větrání je vlastnost **otevřeného** okna. Mazat ho při
    # zavíracím povelu nestačí: okno se zavře i jinak — rukou, dojetím
    # pulzu, nebo se jen paměť srovná se skutečností — a příznak pak
    # přežil. Z něj se počítal příští práh otevření, takže se pokoj
    # otevíral o celou hysterezi dřív a v hlášce stálo „CO2 799 nad
    # prahem 650", přestože se má otevírat až nad sedmi sty.
    if not p.otevreno:
        p.vetra_se = False
    prah_prekroceny = prah_otevreni(v, p, n)
    if v.co2 > n.co2_otevrit:
        p.vetra_se = True
    if v.co2 < prah_zavreni(v, n):
        p.vetra_se = False
    prah_startu = prah_otevreni(v, p, n)

    potreba = v.co2 > prah_startu or v.vetrat or pm_spatne
    cisto = v.co2 < prah_zavreni(v, n) and not v.vetrat and pm_cisto

    # --- 5. komfort a chlazení --------------------------------------
    noc = _je_noc(v.hodina, n, v.spanek)
    # Zapíná se s odstupem, aby se neotvíralo kvůli dvěma desetinám,
    # ale dojede se na cíl. Dřív se tou samou hranicí zapínalo
    # i vypínalo, takže se pokoj zastavil o odstup nad cílem.
    h_otevrit, h_zavrit = _hyst(v, n)
    prah_chlazeni = (v.cil - h_zavrit if (p.otevreno and p.chladi)
                     else v.cil + h_otevrit)
    # Ohřev větráním je zrcadlový obraz chlazení: venku je tepleji než
    # v pokoji a pokoj je pod cílem. Dojede se na cíl, stejně jako
    # u chlazení — proto taky vlastní příznak.
    prah_ohrevu = (v.cil + h_zavrit if (p.otevreno and p.ohrivam)
                   else v.cil - h_otevrit)
    # Venkovní vzduch musí být na správné straně cíle, ne jen lepší než
    # v pokoji. Teplejší vzduch než cíl pokoj na cíl nikdy neochladí,
    # jen ho zastaví o kus výš — a totéž zrcadlově u ohřevu.
    ohrev = ((t_in < prah_ohrevu or v.cizi_ohrev)
             # nikde v pokoji se nesmí přehřívat; dojezd k horní hraně
             # tím zůstává možný
             and t_max < v.cil + h_zavrit
             and v.t_out > v.cil + h_zavrit + n.rezerva_venku
             and not v.smog)
    # Soused bez okna si chladit sám nemůže, tak to udělá tahle
    # místnost za něj — pořád ale podle svých pojistek, aby se kvůli
    # cizímu horku nevymrazila.
    chlazeni = ((t_max > prah_chlazeni or v.cizi_chlazeni)
                and v.t_out < v.cil - h_zavrit - n.rezerva_venku
                and v.t_out > n.chlazeni_min_venku
                and not v.smog)

    # Důvod, kvůli kterému se marně větralo, může zmizet sám: teplota se
    # vrátí do pásma, vzduch se vyčistí i bez okna. Pak není co odkládat
    # — couvání je od toho, aby se nezkoušelo totéž, co minule
    # nepomohlo, ne aby mlčelo nad pokojem, který nic nechce. Dřív
    # zůstalo zapsané: karta slibovala pokus, ke kterému nedojde,
    # blokovalo to i novou potřebu a žebřík pauz zůstával nahoře.
    #
    # Ptá se to na ten konkrétní důvod, ne na to, jestli by se teď
    # otevřelo. Venkovní vzduch, který zrovna nestačí, je překážka
    # dočasná, ne zmizelý důvod — na jeho změnu se čeká dál. A pohoda
    # žádný důvod nemá, tam se nezapomíná vůbec: větrání „protože je
    # venku příjemně" nic nezlepšuje, kontrola účinku ho zavře jako
    # marné, a bez téhle výjimky by se okno pořád dokola otevíralo.
    #
    # Teplotu zpátky do pásma musí vrátit celá odchylka otevření, takže
    # o poskakování se stará tatáž hystereze jako jinde.
    # Zapomíná se, až když se stav vrátí **na cíl**, ne jen pod práh
    # otevření. Práh otevření je totiž tentýž, kterým se větrání
    # spouští: jedno je přesný opak druhého, takže čekání nemělo kdy
    # platit — pokoj o desetinu klesl, paměť se smazala, pokoj se
    # ohřál zpátky a otevřelo se znovu, přestože se venku nic
    # nezměnilo. Cíl je mezi tím: víc než schovat se pod práh, míň než
    # dojet až na hranu zavření.
    zmizel = (
        t_max <= v.cil if p.marne_proc == "chlazeni"
        else t_in >= v.cil if p.marne_proc == "ohrev"
        else cisto if p.marne_proc == "vzduch"
        else False)                   # pohoda nebo neznámo z dřívějška
    if (p.marne_od_s > 0 and not p.otevreno and zmizel
            and not potreba and not v.cizi_chlazeni and not v.cizi_ohrev):
        p.marne_od_s = 0.0
        p.marne_proc = ""
        p.marne_konec = ""
        p.pulzy_za_sebou = 0
        p.pauza_do_s = 0.0

    # Po marném pokusu se čeká na změnu venkovních podmínek, ne na
    # hodiny. Když se venku nic nezmění, nemá smysl zkoušet totéž —
    # nouzové CO2 a ruční žádost to obchází dál.
    # Nula u změny podmínek vypíná jen čekání na ně, ne celou bránu —
    # strop čekání platí dál. Dřív nula vypnula obojí a zbyla jen doba
    # držení polohy, takže se zkoušelo každých dvacet minut.
    if (p.marne_od_s > 0 and not p.otevreno
            and (n.zmena_podminek > 0 or n.nejdriv_znovu_s > 0)
            and v.co2 <= n.co2_noc_krize and not v.vetrat
            and not v.vynuceno):
        # Stačí jedno z dvojího: venku se posunula teplota správným
        # směrem, nebo uplynul čas. Čas je strop, ne další podmínka —
        # když se ochladí dřív, zkusí se dřív.
        # Pomůže jen posun tím směrem, který by větrání zachránil:
        # chlazení potřebuje chladnější vzduch, ohřev teplejší. Opačný
        # posun situaci nezlepší, jen ji otočí.
        drive = p.marne_t_out if p.marne_t_out is not None else v.t_out
        chladneji = v.t_out <= drive - n.zmena_podminek
        tepleji = v.t_out >= drive + n.zmena_podminek
        zmenilo_se = n.zmena_podminek > 0 and (
            chladneji if p.marne_proc == "chlazeni"
            else tepleji if p.marne_proc == "ohrev"
            else chladneji or tepleji)
        cas_vyprsel = v.cas_s - p.marne_od_s >= n.nejdriv_znovu_s
        if not zmenilo_se and not cas_vyprsel:
            # Platí na všechno, ne jen na teplotu. Dřív prošlo větrání
            # kvůli CO2 a za dvacet minut se zkusilo totéž, co minule
            # nezabralo. Krize a ruční žádost to obchází dál.
            zbyva = int((n.nejdriv_znovu_s
                         - (v.cas_s - p.marne_od_s)) / 60)
            cim = (f"na změnu venku o {n.zmena_podminek:.1f} °C, "
                   f"nejpozději {zbyva} min" if n.zmena_podminek > 0
                   else f"ještě {zbyva} min")
            # Je vidět, co se nepovedlo. Bez toho se z hlášky nepoznalo,
            # jestli se čeká kvůli teplotě, nebo kvůli vzduchu — a tím
            # ani to, čím čekání skončí.
            proc = {"chlazeni": " s chlazením", "ohrev": " s ohřevem",
                    "vzduch": " se vzduchem",
                    "pohoda": " s větráním pro pohodu"}.get(p.marne_proc, "")
            # Pulz, který utnula pojistka, o účinku nic neřekl —
            # nestihl to. Hlásit u něj „se vzduchem to nepomohlo" je
            # nepravda a čte se jako porucha čidla: zavíralo se kvůli
            # chladu a hláška mluví o vzduchu.
            if p.marne_konec == "chlad":
                co = "minule to utnula pojistka, bylo tu na to moc chladno"
            elif p.marne_konec == "teplo":
                co = "minule to utnula pojistka, bylo tu na to moc horko"
            else:
                co = f"minule to{proc} nepomohlo"
            return beze_zmeny(f"{co}, čekám {cim}", False)
        else:
            p.marne_od_s = 0.0        # zkusíme to znovu

    # Jak blízko cíli musí být venku, aby se dalo mluvit o příjemném
    # počasí. Dvě čísla říkají totéž z různých stran — práh nárazového
    # režimu („venku je tak jinak, že se větrá jen z důvodu") a šířka
    # pásma kolem cíle — a platí to přísnější z nich.
    mez_pohody = min(n.narazove_odstup, h_otevrit)

    brani = ""
    if v.smog:
        brani = "smog venku"
    elif dew > t_in - 2:
        brani = f"rosný bod {dew:.1f}"
    elif not chlazeni and (noc or _v_pasmu(v.hodina, n.noc_od, n.noc_do)):
        # Nočních hodin se to drží i tam, kde se klid neřeší. Že je
        # venku příjemně, není ve tři ráno důvod nechat okno otevřené —
        # tím se probudí dům, ne místnost. Chlazení je výjimka, kvůli
        # němu se v létě otevírá právě v noci.
        brani = "noční hodiny"
    elif p.ohrivam and t_max > v.cil + h_zavrit:
        # Teplejší vzduch zvenčí byl důvod, proč se otevíralo. Zavírá
        # se proto, že už je dost teplo, ne proto, že je venku tepleji.
        brani = "dost teplo, jsme na horní hraně pásma"
    elif (not ohrev and t_max > v.cil + h_otevrit
            and v.t_out >= v.cil - h_zavrit):
        # V pokoji je nad cílem, ale venkovní vzduch nedosáhne tam, kam
        # chlazení dojede. Otevřením se k cíli nepřiblížíme, jen se
        # zastavíme o kus výš. Cíl se v létě sám zvedá, takže se tím
        # chlazení v horku neblokuje.
        brani = (f"venku {v.t_out:.1f} °C, na chlazení k "
                 f"{v.cil - h_zavrit:.1f} °C nestačí")
    elif (not chlazeni and t_in < v.cil - h_otevrit
            and v.t_out <= v.cil + h_zavrit):
        # zrcadlově pro ohřev
        brani = (f"venku {v.t_out:.1f} °C, na ohřev k "
                 f"{v.cil + h_zavrit:.1f} °C nestačí")
    elif not chlazeni and not ohrev and v.t_out < t_in \
            and _pod_cilem(v, n, t_in):
        # když se zároveň někde přehřívá, chlazení má přednost
        brani = f"uvnitř {t_in:.1f} °C, pod cílem"
    elif not chlazeni and not ohrev and not n.pro_pohodu:
        # Otevírání bez důvodu se dá vypnout: pak se okno hýbe jen
        # kvůli CO2, prachu, chlazení nebo ohřevu.
        brani = "pro pohodu se neotvírá"
    elif (not chlazeni and not ohrev
            and v.t_out is not None
            and abs(v.t_out - v.cil) > mez_pohody):
        # „Venku je příjemně" musí znamenat, že venkovní teplota je
        # blízko cíle. Jinak by se pro pohodu otevřelo i při
        # devětadvaceti venku, jen proto, že pokoj je v pásmu.
        brani = (f"venku {v.t_out:.1f} °C, to je od cíle {v.cil:.1f} °C "
                 f"dál než {mez_pohody:.1f} — jen pro pohodu otevřeno "
                 f"nenechám")

    if not brani:
        if p.rezim != "komfort" or p.komfort_start is None:
            p.komfort_start = t_in
        p.rezim = "komfort"
        # Ohřev větráním se pojmenuje stejně jako chlazení, jinak se
        # z hlášky nepozná, že jde o cílené dohánění teploty.
        p.chladi = chlazeni
        p.ohrivam = ohrev and not chlazeni
        if chlazeni:
            # `kam` je o pár set řádků výš číslo; tady je to text do
            # hlášky, takže vlastní jméno.
            kam_text = f"{v.cil - h_zavrit:.1f}"
            popis_bezi = (f"chladím na {kam_text} °C (teď {t_in:.1f}, "
                          f"venku {v.t_out:.1f})")
            popis_nove = (f"otevírám kvůli teplu: {t_in:.1f} °C, "
                          f"venku {v.t_out:.1f} — chladím na {kam_text}")
        elif ohrev:
            kam_text = f"{v.cil + h_zavrit:.1f}"
            popis_bezi = (f"ohřívám na {kam_text} °C (teď {t_in:.1f}, "
                          f"venku {v.t_out:.1f})")
            popis_nove = (f"otevírám kvůli chladu: {t_in:.1f} °C, "
                          f"venku {v.t_out:.1f} — ohřívám na {kam_text}")
        else:
            # ať je poznat, že za tím nestojí prach, CO2 ani teplota
            popis_bezi = "nic nevadí, venku je příjemně"
            popis_nove = "nic nevadí, venku je příjemně — nechávám otevřeno"
        if p.otevreno:
            return beze_zmeny(popis_bezi, True)
        return otevri(popis_nove, None)

    # Venkovní vzduch přestal pomáhat: chladili jsme a venku se
    # oteplilo, nebo jsme ohřívali a venku se ochladilo. Držet okno
    # otevřené pak nemá smysl, jen se tahá dovnitř, co nechceme.
    # Zavírá se jen tehdy, když zároveň není co vyvětrat: jinak by
    # konec chlazení utnul větrání kvůli CO2, které pořád běží.
    if p.otevreno and p.chladi and not chlazeni and cisto:
        p.chladi = False
        # Úspěch a selhání nejsou totéž. Pokoj na cíli znamená, že
        # chlazení dojelo, kdežto „venku už nechladí" je důvod, proč
        # se v něm nedá pokračovat. Dřív se obojí hlásilo tím druhým,
        # a po povedeném vychlazení tak přišla stížnost, že to nejde
        # vyhřát.
        if t_max > v.cil:
            return zavri(f"venku {v.t_out:.1f} °C už nechladí",
                         hned=narazove, kod="teplota")
        return zavri(f"vychlazeno na {t_max:.1f} °C, cíl {v.cil:.1f} °C",
                     hned=narazove, kod="teplota")
    if p.otevreno and p.ohrivam and not ohrev and cisto:
        p.ohrivam = False
        if t_in < v.cil:
            return zavri(f"venku {v.t_out:.1f} °C už neohřívá",
                         hned=narazove, kod="teplota")
        return zavri(f"ohřáto na {t_in:.1f} °C, cíl {v.cil:.1f} °C",
                     hned=narazove, kod="teplota")

    p.chladi = chlazeni
    p.ohrivam = ohrev and not chlazeni

    if p.rezim == "komfort":
        p.rezim = "pulz"
        p.komfort_start = None
        # Zavírá se, až když je vzduch opravdu čistý, ne už pod prahem
        # otevření. Mezi prahem zavření a otevření se totiž pořád
        # větrá: okno otevřené pro pohodu, do kterého mezitím přišel
        # důvod kvůli CO2, se takhle zavíralo o sto ppm dřív, než
        # bylo vyvětráno — a při nárazovém větrání utnulo pulz, který
        # běžel za celý byt.
        if cisto:
            # Zavření kvůli teplotě se pozná podle kódu: koordinátor
            # na něj nasadí pauzu, aby se okno hned neotevřelo znovu.
            # Bez toho lítalo tam a sem i ve dne, protože malý pokoj
            # se vrátí na teplotu za dvacet minut.
            # Jen teplota v pokoji. Zavření kvůli venkovní teplotě
            # s rozkyvem uvnitř nemá co dělat a nasazovat na něj
            # smyčku znamenalo čekat na nesmyslné hodnoty.
            kvuli_teplote = ("uvnitř" in brani or "pod cílem" in brani
                             or "nestačí" in brani)
            # Bez „zavírám" na začátku: slovo přidává zpráva i karta,
            # takže se jinak píše dvakrát za sebou.
            return zavri(brani, hned=narazove,
                         kod="teplota" if kvuli_teplote else "")

    # --- 6. noc a spánek: rozhoduje CO2 ------------------------------
    # Teplotu v noci řeší noční pásmo výš a pojistky; tady už jde jen
    # o vzduch. Dřív tu byla vlastní noční mez, vlastní hystereze
    # a vlastní pojistka ve spánku — tři pojmy pro totéž, co dnes umí
    # pásmo s pojistkami.
    if noc:
        # Když za nás větrá soused, sami se otevřeme až při krizi.
        # Lepší pomalejší výměna přes dveře než průvan nad postelí.
        # Ve spánku to platí vždycky: rámus okna vzbudí spolehlivěji
        # než oxid uhličitý.
        prah = prah_otevreni(v, p, n)

        if p.otevreno:
            # Jedna hladina pro zavření, tatáž jako ve dne. Dřív se ve
            # spánku zavíralo na nočním prahu, takže se jedna hodnota
            # používala na otevírání i zavírání a nebylo poznat, co dělá.
            if (v.co2 < prah_zavreni(v, n) and not pm_spatne
                    and not v.vetrat and not v.vynuceno):
                return zavri(f"noc: vyvětráno, CO2 {v.co2:.0f}",
                             hned=narazove, kod="noc_hotovo")
            # Když okno drží něco jiného než vzduch, musí to být
            # v hlášce. Jinak u ní stojí nízké CO2 a vypadá to, že se
            # větrá kvůli němu — přestože by se při něm dávno zavřelo.
            drzi = _co_drzi(v, pm_spatne)
            if drzi:
                return beze_zmeny(
                    f"noc: větrá, drží to {drzi}, CO2 {v.co2:.0f}", True)
            return beze_zmeny(
                f"noc: větrá {t_in:.1f} °C, CO2 {v.co2:.0f}", True)

        if v.co2 > prah or pm_spatne or v.vetrat:
            # Nárazový režim platí v noci stejně jako ve dne: v mrazu
            # je každá minuta navíc drahá, ať je kolik chce hodin.
            # Bez tohohle příznaku se noční větrání zavíralo až po
            # nejkratší době držení, přestože bylo dávno vyvětráno —
            # a čtyřhodinový strop v tom držel okno otevřené dál.
            p.narazove_pulz = bool(v.narazove)
            # V noci se otevírá i kvůli prachu a kvůli ruční žádosti,
            # ne jen kvůli CO2. Dokud tu stálo pokaždé „CO2 572", dalo
            # se z hlášky vyčíst, že se otevřelo kvůli hodnotě, která
            # je hluboko pod nočním prahem — a nešlo poznat proč.
            spoust = _co_drzi(v, pm_spatne) if v.co2 <= prah else None
            duvod = (f"noc: otevírám — {spoust}, CO2 {v.co2:.0f}"
                     if spoust else f"noc: otevírám, CO2 {v.co2:.0f}")
            if p.narazove_pulz:
                duvod += ", nárazově — zavřu, jakmile důvod pomine"
            return otevri(duvod, 4 * 3600, kod="noc_otevri")
        return beze_zmeny(f"noc: klid, CO2 {v.co2:.0f}", False)

    # --- 7. spánek nebo vyvětráno ------------------------------------
    # Prach tažený zvenčí se zavírá hned a pod vlastním jménem. Dřív
    # se na to přišlo, okno se zavřelo, ale v kartě stálo „vyvětráno".
    # Prach tažený zvenčí zavírá jen tehdy, když okno nedrží nic
    # důležitějšího. Vydýchaný vzduch je přednější: zavřít uprostřed
    # větrání kvůli CO2 znamená nechat v pokoji dusno **i** ten prach,
    # který už stihl vletět dovnitř. Poznatek se i tak zapsal, takže
    # prach větrání ani o minutu neprodlouží a po dovětrání se zavře
    # normální cestou.
    drzi_neco_jineho = v.co2 >= prah_zavreni(v, n) or v.vetrat
    if p.otevreno and p.pm_tahne_zvenci and not drzi_neco_jineho:
        p.pm_tahne_zvenci = False
        p.narazove_pulz = False
        # Nejkratší doba držení polohy platí i tady — obcházet ji smí
        # jen ochrana pohonu, odchod z bytu a nárazový režim, který
        # zavírá hned ze své podstaty.
        return zavri(f"prach se tahá zvenčí: PM2.5 "
                     f"{(p.pm_pri_otevreni or 0):.0f} → {v.pm25:.0f}"
                     f", na jeho pokles se nečeká",
                     hned=narazove, kod="prach_zvenci")

    if cisto:
        if not p.otevreno:
            return beze_zmeny(f"čisto, CO2 {v.co2:.0f}", False)
        p.narazove_pulz = False
        p.pulzy_za_sebou = 0          # povedlo se, couvání se ruší
        # V nárazovém režimu se zavírá okamžitě, bez čekání na nejkratší
        # dobu držení. Bez toho by nárazové větrání nedělalo nic jiného
        # než běžné — a v mrazu je každá minuta navíc drahá.
        return zavri(f"vyvětráno, CO2 {v.co2:.0f}", hned=narazove,
                     kod="cisto")


    # --- 8. pulzní větrání -------------------------------------------
    if potreba:
        if p.otevreno:
            # Větrání kvůli vzduchu čeká na vyvětrání; o prochladnutí
            # se stará pojistka výš, ne hrana pásma. Dřív se zavíralo
            # na dolní hraně i s dusnem a hned se otevíralo znovu.
            drzi = _co_drzi(v, pm_spatne)
            # Že se při tom tahá dovnitř prach, musí být vidět —
            # jinak se z karty nedá poznat, proč prach během větrání
            # roste a integrace nic nedělá.
            prach_lez = (", prach se přitom tahá zvenčí, ale vzduch je "
                         "teď přednější" if p.pm_tahne_zvenci else "")
            if drzi:
                return beze_zmeny(
                    f"větrá se, drží to {drzi}, CO2 {v.co2:.0f}"
                    + prach_lez, True)
            return beze_zmeny(f"větrá se, CO2 {v.co2:.0f}" + prach_lez,
                              True)

        dt = max(t_in - v.t_out, 1.0)
        if v.t_out >= v.cil - 1:
            minuty = 90.0
        else:
            minuty = max(5.0, min(45.0, n.rozpocet_stupnominut / dt))
        if noc:
            minuty *= 1.5
        zkraceno = False
        # Nárazové větrání běží jako běžné, jen se zavře hned, jakmile
        # důvod pomine — v mrazu i v horku je každá minuta navíc drahá.
        zkraceno = bool(v.narazove)

        p.rezim = "pulz"
        # Zavírací hlášky vždycky říkaly sloveso a čísla, otevírací
        # byly holé nálepky — „CO2 900" neřekne, co se děje ani proč.
        # Proto i tady sloveso a práh, se kterým se to číslo poměřuje.
        duvod = (f"otevírám kvůli vzduchu: CO2 {v.co2:.0f} "
                 f"nad prahem {prah_prekroceny:.0f}")
        if pm_spatne:
            venku = ("" if v.pm25_venku is None
                     else f", venku {v.pm25_venku:.0f}")
            duvod = (f"otevírám kvůli prachu: PM2.5 {v.pm25:.0f} "
                     f"nad prahem {n.pm_prah:.0f}{venku}"
                     + ("" if v.pm_platny else " (bez ventilátoru)"))
        elif v.vetrat and v.co2 <= prah_startu:
            # Ruční žádost otevírá bez ohledu na CO2, takže samotné
            # číslo CO2 jako důvod mate: je pod prahem otevření.
            duvod = f"otevírám na ruční žádost, CO2 {v.co2:.0f}"
        nejmene_minut = 30
        p.narazove_pulz = zkraceno
        limit_s = min(max(minuty, nejmene_minut), 120) * 60
        if zkraceno:
            # Délku nárazového pulzu určuje nastavení okna, ne rozpočet
            # tepla: ten v mrazu, kdy nárazové větrání běží, vychází
            # vždycky na spodní hranici.
            limit_s = n.narazove_max_s
            # Nárazové větrání je na čas, ne na splnění podmínky:
            # dojede a zavře se, i když je vzduch pořád špatný.
            # Dokud tu stálo „zavřu, jakmile důvod pomine", byl to
            # slib, který se neplnil — a protože se zavření ohlásit
            # zapomnělo, přišlo po sobě několik otevření bez zavření.
            duvod += f", nárazově nejvýš na {int(limit_s / 60)} min"
        return otevri(duvod, limit_s, kod="pulz")

    # „Mrtvá zóna" byla hláška pro mě, ne pro člověka: z ní se nepozná,
    # co je mrtvé ani proč se nic neděje. Jsou to dva prahy a hodnota
    # mezi nimi, tak ať jsou vidět.
    dolni = prah_zavreni(v, n)
    if v.co2 < dolni and not pm_cisto:
        # Sem se dá dojít i s nízkým CO2: stačí, že prach je mezi
        # „čisto" a „špatně" — otevřít kvůli němu ještě není proč,
        # zavřeno za vyvětráno se to počítat nedá. Mluvit přitom
        # o prazích CO2 svádělo na špatnou stopu, drží to prach.
        return beze_zmeny(
            f"nic nechce: CO2 {v.co2:.0f} je v pořádku, ale prach "
            f"ještě není čistý (PM2.5 {v.pm25:.0f}, čisto pod "
            f"{n.pm_prah_cisto:.0f})")
    if v.co2 < dolni:
        # Pod dolním prahem není co řešit a tvrdit „je mezi prahy" by
        # byla nepravda: hodnota je pod oběma. Dolní práh zůstává
        # vidět, ať je poznat, odkud se to počítá.
        return beze_zmeny(
            f"nic nechce: vzduch je v pořádku, CO2 {v.co2:.0f} "
            f"pod prahem {dolni:.0f}")
    return beze_zmeny(
        f"nic nechce: CO2 {v.co2:.0f} je mezi prahy "
        f"(otevřít nad {prah_startu:.0f}, zavřeno pod {dolni:.0f})")


# ------------------------------------------------------- obrázek smyčky

def pevna_pravidla_bytu() -> list[str]:
    """Pravidla bez nastavení, která platí pro celý byt.

    Nenastavitelné chování se nesmí nikde neobjevit — jinak se zapomene,
    že vůbec existuje, a není pak poznat, proč se něco děje. Tahle část
    nezávisí na místnosti, takže patří do jedné karty, ne pod každou.
    """
    return [
        "Denní hysterezní pásmo obemyká cíl z obou stran: nad horní "
        "hranou se chladí, pod dolní ohřívá, a dojede se vždycky na "
        "protější hranu — ne na cíl, jinak se teplota hned vrací.",
        "Od jaké venkovní teploty se vůbec chladí a o kolik musí být "
        "vzduch za dojezdem pásma, se nastavuje u místnosti.",
        "Když venkovní vzduch přestane pomáhat — chladili jsme a venku "
        "se oteplilo, nebo naopak — okno se zavře.",
        "V noci se kvůli teplotě otevírá jen pro chlazení. Ohřev "
        "venkovním vzduchem čeká do rána — ticho je v noci cennější "
        "než pár stupňů.",
        f"Účinek větrání se posuzuje po úsecích: první trvá nejkratší "
        f"dobu držení polohy, další {1 / UCINEK_DILU:.0%} z ní, nejméně "
        f"{UCINEK_NEJKRATSI_S // 60:.0f} min — a nikdy ne víc než ta "
        f"doba sama. Zhoršení zavře okno hned, zastavení až na konci "
        f"úseku.",
        f"Otevřené okno ověřím: když se za nastavenou dobu CO2 "
        f"nesnížilo aspoň o {UCINEK_CO2_PPM:.0f} ppm ani teplota "
        f"nepřiblížila k cíli o {UCINEK_TEPLOTA:.1f} °C, zavřu — "
        f"nad krizovým prahem a při ruční žádosti ne.",
        f"Větrám-li kvůli prachu, posuzuju účinek na prachu: stačí "
        f"pokles o {UCINEK_PM:.0f} µg/m³ za úsek. Jakmile přestane "
        f"klesat, zavřu — ne jako marný pokus, ale jako hotovou věc, "
        f"takže se dá kdykoli pustit znovu.",
        f"Bez funkčního ventilátoru v čidle prachu se práh zvedá na "
        f"{Nastaveni.pm_prah_bez_ventilatoru:.0f} µg/m³, protože měření "
        f"bez nasávání podhodnocuje.",
        f"Náhlý skok prachu o {Nastaveni.pm_skok:.0f} µg/m³ nad běžnou "
        f"hodnotu se bere jako kouř nebo vaření a větrá se i pod běžným "
        f"prahem — ale jen když je prachu aspoň "
        f"{Nastaveni.pm_skok_min:.0f} µg/m³.",
        f"Prach drží okno otevřené jen dokud klesá: když se "
        f"{Nastaveni.pm_uceni_s / 60:.0f} min nezlepší aspoň "
        f"o {PM_POKROK:.1f} µg/m³, přestane být důvodem zůstat "
        f"otevřeno. Zavírat kvůli němu se nezačne — vydýchaný vzduch "
        f"je přednější — ale větrání už o minutu neprodlouží.",
        f"Prach z venku musí být aspoň o {Nastaveni.pm_rozdil:.0f} "
        f"µg/m³ lepší, aby mělo smysl kvůli němu otevřít. Bez "
        f"venkovního čidla se to učí z toho, jak prach reaguje na "
        f"otevřené okno: měří se {Nastaveni.pm_uceni_s / 60:.0f} min "
        f"a poznatek platí {Nastaveni.pm_poznatek_s / 3600:.0f} h.",
        "Teplotu při každém větrání drží dvě absolutní pojistky "
        "u místnosti; obchází je jen ruční žádost o vyvětrání. Přebijí "
        "i krizové CO2 — vymrzlý nebo rozpálený byt je horší problém "
        "než dusno — a v hlášce se to pozná.",
        f"Povel se po {Nastaveni.obnova_s / 60:.0f} min pošle znovu, "
        f"protože pohon ho občas ztratí. V noci a ve spánku ne.",
        f"Délka pulzu vychází z rozpočtu "
        f"{Nastaveni.rozpocet_stupnominut:.0f} stupňominut: čím větší "
        f"rozdíl teplot, tím kratší větrání, nejvýš 45 a nejméně 5 min.",
        f"Prach se vyhlazuje, aby jeden náraz nerozhodoval: každé měření "
        f"posune průměr o {PM_VYHLAZENI * 100:.0f} %.",
        f"Když větrání nezabírá na CO2, další pulz zkusím až za "
        f"{PAUZA_PO_PULZU_S // 60:.0f} min a pauza se s každým dalším "
        f"zdvojnásobí, nejvýš na hodinu. Po marném větrání kvůli teplotě "
        f"se místo toho čeká na změnu venkovních podmínek.",
        "Čekání i pauza skončí samy, jakmile zmizí důvod, kvůli kterému "
        "se větralo — teplota se vrátí do pásma, vzduch se vyčistí i bez "
        "okna. Větrání pro pohodu je výjimka, tam žádný důvod nebyl.",
    ]


def pevna_pravidla(spanek: bool, noc: bool, co2_noc: float,
                   co2_krize: float, co2_zavrit: float,
                   bez_okna_v_zone: bool = False) -> list[str]:
    """Pravidla bez nastavení, která závisí na stavu místnosti."""
    out = []
    if bez_okna_v_zone:
        # Tohle je přesně ten druh chování, na které se zapomene:
        # šoupátko „zavřít až za cílem" se téhle místnosti
        # negeneruje, protože by nic nedělalo — a bez téhle věty není
        # jak přijít na to proč.
        out.append(
            "Okno tady neovládám, o vyvětrání žádám sousedy v oblasti. "
            "Začne se při odchylce od cíle, kterou si nastavíš, ale "
            "**dojede se na cíl, ne za něj**: hlavice tady míří na cíl, "
            "takže přetah za něj by znamenal topit proti otevřenému "
            "oknu vedle. Proto tu „zavřít až za cílem“ není.")
    if spanek:
        return out + [
            f"Ve spánku rozhoduje jen CO2: otevře nad {co2_krize:.0f}, "
            f"zavře pod {co2_zavrit:.0f} ppm. Teplota okno neotvírá ani "
            f"nezavírá, drží ji jen pojistky.",
        ]
    if noc:
        return out + [f"V noci otevře CO2 nad {co2_noc:.0f} ppm a zavře "
                      f"vyvětrání pod {co2_zavrit:.0f} ppm; teplotu řeší "
                      f"noční pásmo a pojistky."]
    return out


def proc_neotevira(v: "Vstup", n: "Nastaveni", t_in: float,
                   t_max: float) -> str:
    """Proč se kvůli teplotě neotvírá, i když je pokoj mimo pásmo.

    Bez toho stupnice ukazuje teplotu nad horní hranou a zavřené okno
    a není poznat, co tomu brání — nejčastěji venkovní vzduch, který
    by nepomohl.
    """
    if v.t_out is None:
        return "venkovní teplotu neznám"

    nad_pasmem = t_max > v.cil + n.hyst_den_otevrit
    pod_pasmem = t_in < v.cil - n.hyst_den_otevrit
    chladit_lze = (v.t_out < v.cil - n.hyst_den_zavrit - n.rezerva_venku
                   and v.t_out > n.chlazeni_min_venku)
    ohrat_lze = v.t_out > v.cil + n.hyst_den_zavrit + n.rezerva_venku

    if nad_pasmem and chladit_lze:
        return ""           # chladit jde, nic nebrání
    if pod_pasmem and ohrat_lze:
        return ""           # ohřát jde
    if nad_pasmem:
        if v.t_out <= n.chlazeni_min_venku:
            return (f"venku {v.t_out:.1f} °C, pro chlazení chceme "
                    f"aspoň {n.chlazeni_min_venku:.1f} °C")
        return f"venku {v.t_out:.1f} °C, chladnější vzduch nemáme"
    if pod_pasmem:
        return f"venku {v.t_out:.1f} °C, teplejší vzduch na ohřev nemáme"
    # Nárazový režim teplotnímu větrání nebrání, zakazuje jen otevírání
    # pro pohodu — takže mezi překážky toho, co ta věta popisuje,
    # nepatří. Dřív tu stál a tvrdil, že chlazení ani ohřev nejdou.
    return ""
    return ""


def pasmo_predpoved(radky: list[str]) -> str:
    """Poslední řádek stupnice, tedy předpověď.

    Patří mimo blok s pevnou šířkou: ten nezalamuje a dlouhá věta se
    v kartě odřízne. Ve bloku zůstanou jen krátké řádky se stupnicí,
    kde na zarovnání záleží.
    """
    return radky[-1] if radky else ""


def pasmo_jen_stupnice(radky: list[str]) -> list[str]:
    """Stupnice bez poslední věty."""
    return radky[:-1] if radky else []


def pasmo_text(cil: float, t_in: float, otevrit: float, zavrit: float,
               mez_dolni: float, mez_horni: float, otevreno: bool,
               spanek: bool = False, noc: bool = False,
               t_max: float | None = None,
               chladi: bool = False, ohrivam: bool = False,
               duvod: str = "", brani_teplote: str = "",
               rucni_min: int | None = None,
               trend: int = 0, t_out: float | None = None) -> list[str]:
    """Stupnice: pojistky, pásmo a kde je teplota právě teď.

    U každé hrany je napsané, které nastavení ji určuje — bez toho se
    v číslech kolem cíle nikdo nevyzná.
    """
    t_max = t_max if t_max is not None else t_in
    horni = cil + otevrit
    dolni = cil - otevrit
    # U každé hrany je v závorce šoupátko, které ji určuje — bez toho
    # se v číslech kolem cíle nikdo nevyzná. Ukazuje se ale jen to, co
    # právě platí: dojezdy jen v odpovídajícím režimu a pojistky jen
    # tehdy, když jsou hned za teplotou. Jinak je v tom sedm čísel,
    # z nichž šest nic neznamená.
    znacka_t = t_max if (chladi or t_max > horni) else t_in
    # Chladit jde jen chladnějším vzduchem a ohřívat jen teplejším,
    # takže v zimě nemá smysl ukazovat hranu ohřevu a v létě hranu
    # chlazení — ten stav stejně nenastane.
    lze_chladit = t_out is None or t_out < cil or chladi
    lze_ohrat = t_out is None or t_out > cil or ohrivam
    body = [(cil, "cíl")]
    if lze_chladit:
        body.append((horni, "začnu chladit"))
    if lze_ohrat:
        body.append((dolni, "začnu ohřívat"))
    if chladi:
        body.append((cil - zavrit, "chlazení dojede"))
    if ohrivam:
        body.append((cil + zavrit, "ohřev dojede"))
    # pojistka patří do obrázku, až když je nejbližší hranou
    nad = [h for h, _ in body if h > znacka_t]
    pod = [h for h, _ in body if h < znacka_t]
    if not nad or mez_horni < min(nad):
        body.append((mez_horni, "pojistka: tady zavřu"))
    if not pod or mez_dolni > max(pod):
        body.append((mez_dolni, "pojistka: tady zavřu"))
    znacka = znacka_t
    cidlo = ("nejteplejší čidlo" if znacka == t_max and t_max != t_in
             else "nejchladnější čidlo")

    radky = []
    for hodnota, popis in sorted(set(body), key=lambda x: -x[0]):
        radky.append(f"{hodnota:5.1f} \u2524 {popis}")
    kde = sorted(set(body) | {(znacka, "")},
                 key=lambda x: -x[0]).index((znacka, ""))
    sipka = {1: " \u2191", -1: " \u2193"}.get(trend, "")
    radky.insert(kde, f"{znacka:5.1f} \u25cf{sipka} teď, {cidlo}, "
                      + ("otevřeno" if otevreno else "zavřeno"))

    if rucni_min:
        radky.append(f"Sáhl jsi na okno, automatika mlčí ještě "
                     f"{rucni_min} min. Teplota do toho teď nemluví.")
    elif otevreno and chladi:
        radky.append(f"Otevřeno: {duvod}. " if duvod else "Otevřeno. "
                     + f"Chladím, zavřu na {cil - zavrit:.1f} °C.")
    elif otevreno and ohrivam:
        radky.append((f"Otevřeno: {duvod}. " if duvod else "Otevřeno. ")
                     + f"Ohřívám, zavřu na {cil + zavrit:.1f} °C.")
    elif otevreno and (spanek or noc):
        radky.append(f"Ve spánku rozhoduje jen CO2; teplotu drží "
                     f"pojistky {mez_dolni:.1f} a {mez_horni:.1f} °C.")
    elif otevreno:
        radky.append(f"Větrá se kvůli vzduchu; teplotu drží pojistky "
                     f"{mez_dolni:.1f} a {mez_horni:.1f} °C.")
    else:
        veta = (f"Kvůli teplotě bych otevřel nad {horni:.1f} °C "
                f"(chlazení), nebo pod {dolni:.1f} °C (ohřev).")
        if brani_teplote:
            veta += f" Teď brání: {brani_teplote}."
        radky.append(veta)
    return radky

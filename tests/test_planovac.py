"""Testy zakládání událostí plánu z dashboardu."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from planovac import (DRUHY, budouci, nabidka, nazev, nejblizsi, obsahuje,
                      oprav_pravidlo, parita, patri, pravidlo, pri_zadani,
                      rozbal, rozbal_s_puvodem, stejne, z_nazvu, zkontroluj)

PRAHA = ZoneInfo("Europe/Prague")


def test_nabidka_ma_vsechny_varianty_kazde_mistnosti():
    """Zapisuje se do vlastního kalendáře, takže není kam se netrefit
    a nabídku nemá smysl zkracovat podle toho, co je kde přiřazené."""
    v = nabidka(["Ložnice"], ["1. patro"])
    assert [x.popis for x in v] == [
        "prázdno", "příchod",
        "Ložnice: je tu někdo", "Ložnice: nikdo tu nebude",
        "Ložnice: zavřená okna",
        "Ložnice: nikdo tu nebude, zavřená okna",
        "Ložnice: cílová teplota",
        "1. patro: je tu někdo", "1. patro: nikdo tu nebude",
        "1. patro: zavřená okna",
        "1. patro: nikdo tu nebude, zavřená okna",
        "1. patro: cílová teplota"]
    assert {x.druh for x in v} <= set(DRUHY)
    # skupina se pozná podle toho, že není místnost
    skupinove = [x for x in v if x.skupina]
    assert all(x.mistnost is None for x in skupinove)
    assert len(skupinove) == 5


def test_slozeny_povel_nese_oba():
    """„Odjíždíme na týden" je jedna věc a mazat se má jednou."""
    assert obsahuje("prazdno_zavreno", "prazdno")
    assert obsahuje("prazdno_zavreno", "zavreno")
    assert obsahuje("prazdno", "prazdno")
    # a samo o sobě prázdno okno nezavírá
    assert not obsahuje("prazdno", "zavreno")
    assert not obsahuje("zavreno", "prazdno")


def test_skupina_se_drzi_jmenem_a_opis_je_zaloha():
    z = {"skupina": "1. patro", "clenove": ["Ložnice", "Dětská"]}
    # přidaná místnost platí taky, protože skupina se drží jménem
    ted = {"1. patro": ["Ložnice", "Dětská", "Pracovna"]}
    assert patri(z, "Pracovna", ted)
    assert not patri(z, "Kuchyně", ted)
    # smazaná skupina plán nerozbije, jede podle opisu
    assert patri(z, "Dětská", {})
    assert not patri(z, "Pracovna", {})
    # bez skupiny se porovnává místnost
    assert patri({"mistnost": "Ložnice"}, "Ložnice", {})
    assert not patri({"mistnost": "Ložnice"}, "Kuchyně", {})


def test_prohozene_casy_se_nezalozi():
    """Kalendář by to přijal a vznikla by událost, která nikdy
    neplatí — a hledá se to špatně."""
    od = datetime(2026, 10, 15, 18, 0)
    assert zkontroluj(od, od + timedelta(hours=2)) is None
    assert zkontroluj(od, od) is not None
    assert zkontroluj(od, od - timedelta(hours=1)) is not None
    assert zkontroluj(None, od) is not None


def test_pravidlo_opakovani():
    """Akce calendar.create_event opakování neumí, entita kalendáře
    ano — a tohle je přesně to, co jí posílá webové rozhraní."""
    assert pravidlo("jednou", 8) is None
    assert pravidlo("tydne", 8) == "FREQ=WEEKLY;COUNT=8"
    assert pravidlo("vsedni_dny", 0) == "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"


def test_lichy_a_sudy_tyden_nejde_do_pravidla_jako_count():
    """COUNT by počítal i týdny, které se pak vyhodí."""
    assert pravidlo("lichy_tyden", 8) == "FREQ=WEEKLY"
    assert pravidlo("vikend_sudy", 8) == "FREQ=WEEKLY;BYDAY=SA,SU"
    assert parita("lichy_tyden") == 1
    assert parita("sudy_tyden") == 0 and parita("tydne") is None


def test_lichy_tyden_padne_jen_do_lichych_tydnu():
    """Ne `INTERVAL=2`: ten se v roce s 53 týdny převrátí."""
    from dateutil.rrule import rrulestr

    # 19. 10. 2026 je pondělí 43. týdne (lichý)
    z = {"od": datetime(2026, 10, 19, 8, 0),
         "do": datetime(2026, 10, 19, 15, 0),
         "rrule": pravidlo("lichy_tyden", 0), "parita": 1}
    v = rozbal(z, datetime(2026, 10, 1), datetime(2026, 12, 1), rrulestr)
    tydny = [a.isocalendar()[1] for a, _ in v]
    assert tydny == [43, 45, 47, 49]
    z["parita"] = 0
    v = rozbal(z, datetime(2026, 10, 1), datetime(2026, 12, 1), rrulestr)
    assert [a.isocalendar()[1] for a, _ in v] == [44, 46, 48]


def test_omezeni_poctu_plati_az_po_filtru():
    """Tři opakování v lichém týdnu jsou tři, ne půldruhého."""
    from dateutil.rrule import rrulestr

    z = {"od": datetime(2026, 10, 19, 8, 0),
         "do": datetime(2026, 10, 19, 15, 0),
         "rrule": pravidlo("lichy_tyden", 3), "parita": 1, "kolikrat": 3}
    v = rozbal(z, datetime(2026, 10, 1), datetime(2027, 3, 1), rrulestr)
    assert [a.isocalendar()[1] for a, _ in v] == [43, 45, 47]


def test_vikend_v_lichem_tydnu_se_nerozdeli():
    """Týden podle ISO začíná v pondělí, sobota a nedělě drží spolu."""
    from dateutil.rrule import rrulestr

    z = {"od": datetime(2026, 10, 24, 20, 0),      # sobota, 43. týden
         "do": datetime(2026, 10, 24, 23, 0),
         "rrule": pravidlo("vikend_lichy", 0), "parita": 1}
    v = rozbal(z, datetime(2026, 10, 20), datetime(2026, 11, 10), rrulestr)
    dny = [(a.day, a.isocalendar()[1]) for a, _ in v]
    assert dny == [(24, 43), (25, 43), (7, 45), (8, 45)]


def test_nazev_nese_i_cilovou_teplotu():
    assert nazev("nikdo") == "NaPohodu: prázdno"
    assert nazev("obsazeno", "Ložnice") == "Ložnice: je tu někdo"
    assert nazev("cil", "Ložnice", 22.5) == "Ložnice: cíl 22,5 °C"


def test_rozbaleni_opakovane_udalosti():
    """Kalendář musí vracet výskyty, ne jeden záznam s pravidlem."""
    from dateutil.rrule import rrulestr

    z = {"od": datetime(2026, 10, 20, 8, 0),
         "do": datetime(2026, 10, 20, 15, 0),
         "rrule": pravidlo("tydne", 4)}
    v = rozbal(z, datetime(2026, 10, 1), datetime(2026, 12, 1), rrulestr)
    assert len(v) == 4
    assert [a.day for a, _ in v] == [20, 27, 3, 10]


def test_bez_dateutilu_zbyde_aspon_prvni_vyskyt():
    """Bez knihovny se plán nerozpadne, jen přestane opakovat."""
    z = {"od": datetime(2026, 10, 20, 8, 0),
         "do": datetime(2026, 10, 20, 15, 0),
         "rrule": "FREQ=WEEKLY"}
    assert len(rozbal(z, datetime(2026, 10, 1),
                      datetime(2026, 12, 1), None)) == 1


def test_bezici_vyskyt_ma_prednost_pred_budoucim():
    v = [(datetime(2026, 10, 20, 8, 0), datetime(2026, 10, 20, 15, 0)),
         (datetime(2026, 10, 27, 8, 0), datetime(2026, 10, 27, 15, 0))]
    assert nejblizsi(v, datetime(2026, 10, 20, 9, 0))[0].day == 20
    assert nejblizsi(v, datetime(2026, 10, 21, 9, 0))[0].day == 27
    assert nejblizsi(v, datetime(2026, 11, 1)) is None


# ------------------------------------------------- čas na zdi a pásmo

def test_opakovani_drzi_hodinu_na_zdi_i_pres_zmenu_casu():
    """„Každý týden v osm" je v osm v prosinci i v dubnu — ale jen
    když začátek nese pásmo se jménem. S pevným posunem (tak se čas
    vrátí z disku) nebo v UTC (tak ho drží pole na dashboardu) se
    po změně času posune o hodinu. Proto se časy při zápisu i při
    načtení převádějí na místní pásmo."""
    from dateutil.rrule import rrulestr

    od = datetime(2026, 12, 14, 8, 0, tzinfo=PRAHA)
    okno = (datetime(2027, 4, 5, tzinfo=PRAHA),
            datetime(2027, 4, 6, tzinfo=PRAHA))

    def v_dubnu(zacatek):
        z = {"od": zacatek, "do": zacatek + timedelta(hours=9),
             "rrule": "FREQ=WEEKLY"}
        (a, _), = rozbal(z, *okno, rrulestr)
        return a.astimezone(PRAHA).hour

    assert v_dubnu(od) == 8
    assert v_dubnu(datetime.fromisoformat(od.isoformat())) == 9
    assert v_dubnu(od.astimezone(timezone.utc)) == 9


# ------------------------------------------------- výjimky z řady

def _rada():
    return {"od": datetime(2026, 10, 20, 8, 0),
            "do": datetime(2026, 10, 20, 15, 0), "rrule": "FREQ=WEEKLY"}


OKNO = (datetime(2026, 10, 1), datetime(2026, 11, 20))


def test_vyndany_vyskyt_v_rade_chybi_a_ostatni_zustanou():
    from dateutil.rrule import rrulestr

    z = {**_rada(), "vyjimky": ["2026-10-27T08:00:00"]}
    assert [a.day for a, _ in rozbal(z, *OKNO, rrulestr)] == [20, 3, 10, 17]


def test_rada_ukoncena_od_vyskytu_dal():
    from dateutil.rrule import rrulestr

    z = {**_rada(), "konec_rady": "2026-11-03T08:00:00"}
    assert [a.day for a, _ in rozbal(z, *OKNO, rrulestr)] == [20, 27]


def test_puvod_celodenni_sceny_je_pulnoc_ne_okno_dne():
    """Výskyt je okno 7–18, ale z řady se vyndává den — a ten začíná
    o půlnoci. Podle okna by se výjimka na nic nechytila."""
    from dateutil.rrule import rrulestr

    den = datetime(2026, 10, 20)
    z = {"od": den, "do": den + timedelta(days=1), "rrule": "FREQ=DAILY",
         "celodenni": True, "okno": ["07:00", "18:00"]}
    a, b, puvod = rozbal_s_puvodem(z, den, den + timedelta(days=1),
                                   rrulestr)[0]
    assert (a.hour, b.hour, puvod) == (7, 18, den)
    z["vyjimky"] = [puvod.isoformat()]
    assert rozbal(z, den, den + timedelta(days=1), rrulestr) == []


# ------------------------------------------------- pravidlo z panelu

def test_konec_rady_datem_se_prevede_misto_tiche_ztraty_opakovani():
    """Knihovna chce konec řady v UTC, když má začátek pásmo. Jinak
    pravidlo odmítne, rozbalení to spolkne a z opakované události
    je jednorázová."""
    from dateutil.rrule import rrulestr

    od = datetime(2026, 12, 14, 8, 0, tzinfo=PRAHA)
    opravene = oprav_pravidlo("FREQ=WEEKLY;UNTIL=20261228", od, rrulestr)
    assert opravene == "FREQ=WEEKLY;UNTIL=20261228T225959Z"
    z = {"od": od, "do": od + timedelta(hours=1), "rrule": opravene}
    vyskyty = rozbal(z, od, od + timedelta(days=60), rrulestr)
    # 28. je poslední den včetně
    assert [a.day for a, _ in vyskyty] == [14, 21, 28]
    # co už v UTC je, zůstane
    assert oprav_pravidlo("FREQ=DAILY;UNTIL=20261228T000000Z", od,
                          rrulestr) == "FREQ=DAILY;UNTIL=20261228T000000Z"


def test_necitelne_pravidlo_se_odmitne_pri_zadani():
    from dateutil.rrule import rrulestr

    with pytest.raises(ValueError, match="nerozumím"):
        oprav_pravidlo("FREQ=OBCAS", datetime(2026, 12, 14, 8, 0), rrulestr)
    assert oprav_pravidlo(None, datetime(2026, 12, 14), rrulestr) is None


# ------------------------------------------------- název z panelu

MISTNOSTI = ["Ložnice", "Obývák"]
SKUPINY = {"1. patro": ["Ložnice"]}


def test_jmeno_se_hleda_bez_ohledu_na_velikost_pismen():
    assert z_nazvu("obývák: zavřená okna", MISTNOSTI, SKUPINY) == (
        "zavreno", "Obývák", None, None)
    assert z_nazvu("1. PATRO: Cíl 21,5 °C", MISTNOSTI, SKUPINY) == (
        "cil", None, "1. patro", 21.5)
    assert z_nazvu("NaPohodu: prázdno", MISTNOSTI, SKUPINY) == (
        "nikdo", None, None, None)


@pytest.mark.parametrize("nazev_udalosti, cast_rady", [
    ("Dovolená", "Názvu nerozumím"),
    # bytový povel u místnosti by se založil a nikdy neplatil
    ("Ložnice: prázdno", "Ložnice: nikdo tu nebude"),
    ("Ložnice: příchod", "Ložnice: je tu někdo"),
    # a povel místnosti bez místnosti taky
    ("nikdo tu nebude", "chybí místnost"),
    ("zavřená okna", "chybí místnost"),
    ("Kumbál: zavřená okna", "neznám"),
    ("Ložnice: cíl", "Chybí teplota"),
    ("Ložnice: cíl 45", "mimo rozsah"),
])
def test_co_by_tise_nic_nedelalo_se_odmitne_s_radou(nazev_udalosti,
                                                    cast_rady):
    druh, mistnost, skupina, cil = z_nazvu(nazev_udalosti, MISTNOSTI,
                                           SKUPINY)
    potiz = pri_zadani({"druh": druh, "mistnost": mistnost,
                        "skupina": skupina, "cil": cil},
                       SKUPINY, MISTNOSTI)
    assert potiz and cast_rady in potiz


@pytest.mark.parametrize("nazev_udalosti", [
    "prázdno", "příchod", "Ložnice: nikdo tu nebude, zavřená okna",
    "1. patro: zavřená okna", "obývák: cíl 19"])
def test_spravne_napsane_projde(nazev_udalosti):
    druh, mistnost, skupina, cil = z_nazvu(nazev_udalosti, MISTNOSTI,
                                           SKUPINY)
    assert pri_zadani({"druh": druh, "mistnost": mistnost,
                       "skupina": skupina, "cil": cil},
                      SKUPINY, MISTNOSTI) is None


# ------------------------------------------------- co už nenastane

def test_budouci_pozna_udalost_ktera_uz_nenastane():
    from dateutil.rrule import rrulestr

    ted = datetime(2026, 12, 14, 12, 0)
    byla = {"od": ted - timedelta(days=2), "do": ted - timedelta(days=1),
            "rrule": None}
    bezi = {"od": ted - timedelta(hours=1), "do": ted + timedelta(hours=1),
            "rrule": None}
    dobehla = {**byla, "rrule": "FREQ=DAILY;COUNT=2"}
    pokracuje = {**byla, "rrule": "FREQ=DAILY;COUNT=5"}
    assert budouci(byla, ted, rrulestr) == []
    assert budouci(dobehla, ted, rrulestr) == []
    assert len(budouci(bezi, ted, rrulestr)) == 1
    assert len(budouci(pokracuje, ted, rrulestr)) == 3


def test_stejny_zaznam_se_pozna_i_s_jinym_uid():
    a = {"uid": "1", "druh": "zavreno", "mistnost": "Ložnice",
         "od": datetime(2026, 12, 14, 8), "do": datetime(2026, 12, 14, 9)}
    assert stejne(a, {**a, "uid": "2"})
    assert not stejne(a, {**a, "mistnost": "Obývák"})

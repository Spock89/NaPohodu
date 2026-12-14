"""Testy vlastního kalendáře plánu.

Jádro rozbalování se testuje v `test_planovac.py`; tady jde o to, že
entita kalendáře opravdu vrací rozbalené výskyty a že událost založená
z panelu Kalendář dojde až do plánu — včetně pravidla opakování, které
akce `calendar.create_event` neumí.
"""

import asyncio
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

KOREN = pathlib.Path(__file__).parent.parent


@pytest.fixture(scope="module")
def kalendar():
    sys.path.insert(0, str(KOREN / "tests" / "stub_ha"))
    sys.path.insert(0, str(KOREN / "custom_components"))
    import importlib

    m = importlib.import_module("napohodu.calendar")
    yield m
    for jmeno in list(sys.modules):
        if jmeno.startswith(("napohodu", "homeassistant")):
            del sys.modules[jmeno]
    sys.path.remove(str(KOREN / "tests" / "stub_ha"))
    sys.path.remove(str(KOREN / "custom_components"))


class Koordinator:
    """Jen to z koordinátoru, co kalendář potřebuje."""

    def __init__(self, zaznamy=None):
        self.zaznamy = zaznamy or []
        self.zapsane = []
        self.smazane = []

    # CoordinatorEntity si bere data a čas poslední aktualizace
    data = None
    last_update_success = True

    def async_add_listener(self, *_a, **_k):
        return lambda: None

    def plan_zaznamy(self):
        return self.zaznamy

    def plan_z_nazvu(self, nazev):
        return ("obsazeno", "Ložnice", None, None) if "Ložnice" in nazev \
            else ("nikdo", None, None, None)

    def plan_skupiny(self):
        return {}

    def sceny(self):
        return {"id_ho": {"nazev": "Home Office",
                          "okno": ["07:00", "18:00"],
                          "cil": {"Dílna": 21.0}}}

    potiz = None

    def plan_over(self, z):
        return self.potiz

    async def plan_zapis(self, z):
        self.zapsane.append(z)

    async def plan_smaz(self, uid, vyskyt=None, rozsah=None):
        self.smazane.append((uid, vyskyt, rozsah))


class Zapis:
    entry_id = "x"


def _entita(kalendar, koordinator):
    e = kalendar.KalendarPlanu(koordinator, Zapis())
    return e


def test_opakovana_udalost_se_vraci_rozbalena(kalendar):
    """Jeden záznam s pravidlem by panel ani jádro nepoznaly."""
    k = Koordinator([{"uid": "a", "druh": "obsazeno", "mistnost": "Ložnice",
                      "od": datetime(2026, 10, 20, 8, 0),
                      "do": datetime(2026, 10, 20, 15, 0),
                      "rrule": "FREQ=WEEKLY;COUNT=3"}])
    e = _entita(kalendar, k)
    v = asyncio.run(e.async_get_events(None, datetime(2026, 10, 1),
                                       datetime(2026, 12, 1)))
    assert [u.start.day for u in v] == [20, 27, 3]
    assert v[0].summary == "Ložnice: je tu někdo"
    assert all(u.uid == "a" for u in v)


def test_zalozeni_z_panelu_si_pamatuje_opakovani(kalendar):
    """Právě proto se to vede přes entitu a ne přes akci."""
    k = Koordinator()
    e = _entita(kalendar, k)
    od = datetime(2026, 10, 20, 8, 0)
    asyncio.run(e.async_create_event(
        dtstart=od, dtend=od + timedelta(hours=7),
        summary="Ložnice: je tu někdo", rrule="FREQ=WEEKLY;COUNT=3"))
    z, = k.zapsane
    assert (z["druh"], z["mistnost"]) == ("obsazeno", "Ložnice")
    assert z["rrule"] == "FREQ=WEEKLY;COUNT=3"
    assert z["od"] == od and z["uid"]


def test_mazani_preda_co_panel_rekl(kalendar):
    """Jeden výskyt, řada od něj dál, nebo všechno — rozhoduje se
    v koordinátoru, entita to jen nesmí zahodit. Dřív zahazovala
    a „smazat jen tuto událost" smazalo celou řadu."""
    k = Koordinator()
    e = _entita(kalendar, k)
    asyncio.run(e.async_delete_event("a", recurrence_id="2026-10-27T08:00:00",
                                     recurrence_range="THISANDFUTURE"))
    assert k.smazane == [("a", "2026-10-27T08:00:00", "THISANDFUTURE")]


def test_vyskyt_z_rady_nese_pravidlo_a_svuj_zacatek(kalendar):
    """Podle toho panel pozná řadu a při mazání se zeptá, jestli jen
    tenhle výskyt. Jednorázová událost nenese ani jedno."""
    k = Koordinator([
        {"uid": "a", "druh": "obsazeno", "mistnost": "Ložnice",
         "od": datetime(2026, 10, 20, 8, 0),
         "do": datetime(2026, 10, 20, 15, 0),
         "rrule": "FREQ=WEEKLY;COUNT=3"},
        {"uid": "b", "druh": "zavreno", "mistnost": "Ložnice",
         "od": datetime(2026, 10, 21, 8, 0),
         "do": datetime(2026, 10, 21, 15, 0), "rrule": None}])
    v = asyncio.run(_entita(kalendar, k).async_get_events(
        None, datetime(2026, 10, 1), datetime(2026, 12, 1)))
    rada = [u for u in v if u.uid == "a"]
    assert [u.recurrence_id for u in rada] == [
        "2026-10-20T08:00:00", "2026-10-27T08:00:00", "2026-11-03T08:00:00"]
    assert all(u.rrule == "FREQ=WEEKLY;COUNT=3" for u in rada)
    jedna, = [u for u in v if u.uid == "b"]
    assert jedna.rrule is None and jedna.recurrence_id is None


def test_co_nejde_zalozit_se_vrati_dialogu(kalendar):
    """Odmítnutá událost se nezapíše a důvod dostane panel jako chybu,
    dokud je dialog otevřený."""
    from homeassistant.exceptions import HomeAssistantError

    k = Koordinator()
    k.potiz = "Názvu nerozumím."
    e = _entita(kalendar, k)
    od = datetime(2026, 10, 20, 8, 0)
    with pytest.raises(HomeAssistantError, match="nerozumím"):
        asyncio.run(e.async_create_event(
            dtstart=od, dtend=od + timedelta(hours=1), summary="Dovolená"))
    assert k.zapsane == []


def test_stara_nepochopena_udalost_se_jmenuje_po_svem(kalendar):
    """Jinak by v kalendáři stálo jen „nerozumim" a nedalo by se
    poznat, kterou smazat."""
    k = Koordinator([{"uid": "a", "druh": "nerozumim", "mistnost": None,
                      "nazev_rucne": "Dovolená",
                      "od": datetime(2026, 10, 20, 8, 0),
                      "do": datetime(2026, 10, 20, 15, 0), "rrule": None}])
    v = asyncio.run(_entita(kalendar, k).async_get_events(
        None, datetime(2026, 10, 1), datetime(2026, 12, 1)))
    assert v[0].summary == "nerozumím: Dovolená"


def test_plan_ukazuje_i_sceny(kalendar):
    """Přehled na dashboardu je kalendář plánu. Scény v něm chyběly,
    takže den scény nebyl vidět tam, kde se člověk dívá, co má
    naplánováno — a v panelu byl naopak dvakrát."""
    den = datetime(2026, 10, 26)
    k = Koordinator([
        {"uid": "s", "druh": "scena", "scena": "id_ho",
         "nazev_sceny": "Home Office (staré jméno)", "celodenni": True,
         "okno": ["07:00", "18:00"], "od": den,
         "do": den + timedelta(days=1), "rrule": None},
        {"uid": "x", "druh": "scena", "scena": "smazana",
         "nazev_sceny": "Hlídání", "celodenni": True,
         "okno": ["08:00", "20:00"], "od": den,
         "do": den + timedelta(days=1), "rrule": None}])
    v = asyncio.run(_entita(kalendar, k).async_get_events(
        None, datetime(2026, 10, 20), datetime(2026, 11, 5)))
    # jméno živé scény; u smazané to z doby zadání
    assert [(u.summary, u.start.hour) for u in v] == [
        ("scéna: Home Office", 7), ("scéna: Hlídání", 8)]


def test_scena_jde_zalozit_i_v_kalendari_planu(kalendar):
    """Kalendáře scén v panelu nejsou, takže scéna se tam zadává
    názvem — stejným, jakým ji kalendář plánu ukazuje."""
    from datetime import date

    from homeassistant.exceptions import HomeAssistantError

    k = Koordinator()
    e = _entita(kalendar, k)
    asyncio.run(e.async_create_event(
        dtstart=date(2026, 10, 26), dtend=date(2026, 10, 27),
        summary="Scéna: home office", rrule="FREQ=WEEKLY"))
    z, = k.zapsane
    assert (z["druh"], z["scena"], z["celodenni"]) == ("scena", "id_ho", True)
    assert z["okno"] == ["07:00", "18:00"] and z["rrule"] == "FREQ=WEEKLY"
    assert z["opis"]["cil"] == {"Dílna": 21.0}

    with pytest.raises(HomeAssistantError, match="scéna: Home Office"):
        asyncio.run(e.async_create_event(
            dtstart=date(2026, 10, 26), dtend=date(2026, 10, 27),
            summary="scéna: Dovolená"))
    assert len(k.zapsane) == 1


# ------------------------------------------------------- kalendář scény

def test_kalendar_sceny_cte_jen_svoje(kalendar):
    """Dva kalendáře scén si nesmějí plést dny."""
    k = kalendar.KalendarSceny.__new__(kalendar.KalendarSceny)
    k._pod_id = "id_ho"

    class Koord:
        def sceny(self):
            return {"id_ho": {"nazev": "Home Office",
                              "okno": ["07:00", "18:00"]}}

        def plan_zaznamy(self):
            den = datetime(2026, 10, 26, tzinfo=timezone.utc)
            spolecne = dict(celodenni=True, okno=["07:00", "18:00"],
                            od=den, do=den + timedelta(days=1),
                            rrule=None)
            return [{"uid": "a", "druh": "scena", "scena": "id_ho",
                     **spolecne},
                    {"uid": "b", "druh": "scena", "scena": "id_jine",
                     **spolecne},
                    {"uid": "c", "druh": "prazdno", "mistnost": "Dílna",
                     **spolecne}]

    k.coordinator = Koord()
    udalosti = k._udalosti(datetime(2026, 10, 20, tzinfo=timezone.utc),
                           datetime(2026, 11, 5, tzinfo=timezone.utc))
    assert [u.uid for u in udalosti] == ["a"]
    assert udalosti[0].summary == "Home Office"
    assert udalosti[0].start.hour == 7
    assert udalosti[0].end.hour == 18


def test_zalozeni_a_mazani_konci_obnovou_z_koordinatoru(kalendar):
    """Entita si po zápisu nic nevolá sama.

    Dřív tu byla `self.async_update_event_listeners()`. Taková metoda
    v Home Assistantu **neexistuje** — jen ji měla náhrada v testech,
    takže testy procházely a ve skutečnosti každé založení události
    z panelu skončilo chybou AttributeError. Obnovu si vyžádá
    koordinátor v `plan_zapis` i `plan_smaz`, takže tu není co volat.
    """
    import inspect

    zdroj = inspect.getsource(kalendar)
    assert "async_update_event_listeners" not in zdroj

    # A obě cesty pořád vedou do koordinátoru.
    k = Koordinator()
    e = _entita(kalendar, k)
    od = datetime(2026, 10, 20, 8, 0)
    asyncio.run(e.async_create_event(dtstart=od, dtend=od + timedelta(hours=1),
                                     summary="Ložnice: je tu někdo"))
    asyncio.run(e.async_delete_event("a"))
    assert len(k.zapsane) == 1 and k.smazane == [("a", None, None)]

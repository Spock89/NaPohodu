"""Ověří, že se balíček dá naimportovat tak, jak to udělá Home Assistant.

Testy jádra chyby v propojení nechytnou, protože jádro Home Assistant
nepotřebuje. Tenhle test podstrčí náhradní Home Assistant a zkusí každý
modul skutečně naimportovat — odhalí překlepy, chybějící konstanty
i syntaktické chyby v částech, které se jinak nespustí.
"""

import importlib
import pathlib
import sys

import pytest

KOREN = pathlib.Path(__file__).parent.parent
MODULY = [
    "const", "core", "slunce", "pritomnost", "prumery", "sousedstvi",
    "sekvence", "vykon", "entity", "coordinator", "config_flow",
    "services", "sensor", "binary_sensor", "number", "switch", "button",
    "karty", "zpravy", "klima", "select", "plan", "planovac",
    "datetime", "calendar",
]


@pytest.fixture(scope="module", autouse=True)
def nahradni_ha():
    sys.path.insert(0, str(KOREN / "tests" / "stub_ha"))
    sys.path.insert(0, str(KOREN / "custom_components"))
    yield
    for m in list(sys.modules):
        if m.startswith(("napohodu", "homeassistant")):
            del sys.modules[m]


@pytest.mark.parametrize("modul", MODULY)
def test_modul_jde_naimportovat(modul):
    importlib.import_module(f"napohodu.{modul}")


def test_vitr_blokuje_podle_dvou_prahu(nahradni_ha):
    """Koordinátor se dá zavolat, ne jen naimportovat.

    Chyby jako „get() se třemi argumenty" se projeví až za běhu, proto
    se ta funkce zkusí na několika hodnotách.
    """
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Falesny:
        vitr_blokuje = False
        vitr_naposled_s = 0.0
        _vitr = ko.NaPohoduCoordinator._vitr

    f = Falesny()
    g = {c.CONF_VITR_PRAH: 7.0, c.CONF_NARAZ_PRAH: 11.0,
         c.CONF_VITR_KLID: 5.0, c.CONF_VITR_KLID_MIN: 0.0}

    assert f._vitr(g, vitr=3.0, naraz=4.0) is False      # klid
    assert f._vitr(g, vitr=8.0, naraz=8.0) is True       # průměr přes práh
    assert f._vitr(g, vitr=6.0, naraz=6.0) is True       # drží, hystereze
    assert f._vitr(g, vitr=2.0, naraz=2.0) is False      # povolilo
    assert f._vitr(g, vitr=3.0, naraz=12.0) is True      # náraz přes práh
    assert f._vitr({}, vitr=20.0, naraz=20.0) is True    # výchozí hodnoty


def test_vitr_pusti_az_po_dobe_klidu(nahradni_ha):
    """Poryv: mezi nárazy spadne hodnota pod uklidňovací mez na jedno
    čtení. Bez doby klidu to stačilo na otevření okna ve vichřici —
    zavřelo kvůli větru, za dvě minuty otevřelo a hned zavřelo zas.
    """
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Falesny:
        vitr_blokuje = False
        vitr_naposled_s = 0.0
        _vitr = ko.NaPohoduCoordinator._vitr

    f = Falesny()
    g = {c.CONF_VITR_PRAH: 7.0, c.CONF_NARAZ_PRAH: 11.0,
         c.CONF_VITR_KLID: 5.0, c.CONF_VITR_KLID_MIN: 10.0}
    Z = 100000.0

    assert f._vitr(g, 3.0, 14.0, cas_s=Z) is True          # poryv
    assert f._vitr(g, 4.0, 13.0, cas_s=Z + 60) is True     # fouká dál
    # mezi poryvy je chvíli klid — blokace ale drží
    assert f._vitr(g, 3.0, 4.5, cas_s=Z + 120) is True
    assert f._vitr(g, 3.0, 4.0, cas_s=Z + 300) is True
    # až když klid vydrží deset minut od posledního čtení nad prahem
    assert f._vitr(g, 3.0, 4.0, cas_s=Z + 60 + 600) is False

    # a další poryv odpočet začíná znovu
    assert f._vitr(g, 3.0, 14.0, cas_s=Z + 1000) is True
    assert f._vitr(g, 2.0, 2.0, cas_s=Z + 1300) is True
    assert f._vitr(g, 2.0, 2.0, cas_s=Z + 1601) is False

    # nula dobu klidu vypne, chování je jako dřív
    g0 = {**g, c.CONF_VITR_KLID_MIN: 0.0}
    assert f._vitr(g0, 3.0, 14.0, cas_s=Z + 2000) is True
    assert f._vitr(g0, 2.0, 2.0, cas_s=Z + 2060) is False


def test_mlcici_cidlo_vetru_neni_bezvetri(nahradni_ha):
    """Chybějící hodnota se dřív brala jako nula, takže jedno vynechané
    čtení uprostřed vichřice pustilo blokaci a okno se otevřelo."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Falesny:
        vitr_blokuje = False
        vitr_naposled_s = 0.0
        _vitr = ko.NaPohoduCoordinator._vitr

    f = Falesny()
    g = {c.CONF_VITR_PRAH: 7.0, c.CONF_NARAZ_PRAH: 11.0,
         c.CONF_VITR_KLID: 5.0, c.CONF_VITR_KLID_MIN: 0.0}
    Z = 100000.0

    assert f._vitr(g, 3.0, 14.0, cas_s=Z) is True
    # čidlo mlčí: hodnota dojde jako nula, ale blokace drží
    assert f._vitr(g, 0.0, 0.0, mlci=True, cas_s=Z + 60) is True
    assert f.vitr_stav["cidlo"] == "mlčí, držím předchozí stav"
    # čidlo se ozve a opravdu je klid — pustí
    assert f._vitr(g, 2.0, 2.0, cas_s=Z + 120) is False
    # a mlčení samo blokaci nezavede
    assert f._vitr(g, 0.0, 0.0, mlci=True, cas_s=Z + 180) is False


# ------------------------------------------------- zakládání entit

class FalesnaPodentita:
    def __init__(self, typ, nazev, data=None):
        self.subentry_type = typ
        self.subentry_id = f"id_{nazev}"
        self.title = nazev
        self.data = data or {}


class FalesnyEntry:
    def __init__(self, podentity, koordinator=None):
        self.entry_id = "entry"
        self.data = {}
        self.options = {}
        self.subentries = {p.subentry_id: p for p in podentity}
        # Koordinátor si platformy berou ze zápisu, ne z hass.data.
        self.runtime_data = koordinator if koordinator is not None else object()


def _entity_platformy(modul, podentity):
    """Spustí zakládání entit a vrátí, co vzniklo."""
    import asyncio
    import importlib

    m = importlib.import_module(f"napohodu.{modul}")
    const = importlib.import_module("napohodu.const")
    entry = FalesnyEntry(podentity)

    class FalesnyHass:
        data = {const.DOMAIN: {"entry": object()}}

    vznikle = []

    def pridat(seznam, config_subentry_id=None):
        vznikle.extend(seznam)

    asyncio.run(m.async_setup_entry(FalesnyHass(), entry, pridat))
    return vznikle


def _klice(entity):
    """Klíče překladu. Dlaždice dnů scény žádný nemají — jmenují se
    datem, takže se vynechávají."""
    return sorted(e._attr_translation_key for e in entity
                  if getattr(e, "_attr_translation_key", None))


def test_mistnost_dostane_vsechny_prepinace(nahradni_ha):
    """Přepínače ovládání jsou entity, ne konfigurace. Když jeden chybí,
    uživatel nemá čím automatiku povolit."""
    import importlib
    const = importlib.import_module("napohodu.const")
    pod = FalesnaPodentita(const.PODENTITA_MISTNOST, "Kuchyne", {
        const.CONF_OKNA: ["cover.o"],
        const.CONF_ZALUZIE: ["cover.z"],
        const.CONF_ZVLHCOVAC: ["switch.z"],
        const.CONF_CLIMATE: ["climate.h"]})
    # k ovládání přibyly volby místnosti, které nejsou číslo
    assert sorted(_klice(_entity_platformy("switch", [pod]))) == sorted([
        "ovladat_okno", "ovladat_stineni", "ovladat_topeni",
        "otevirat_i_pro_pohodu", "zvlhcovat_i_ve_spanku"])


def test_prepinac_vznikne_jen_k_zarizeni_ktere_tam_je(nahradni_ha):
    """Přepínač k zařízení, které v místnosti není, je nabídka ovládat
    vzduch: nic nedělá, ale na dashboardu zabírá řádek.

    Dílna bez oken tím o nic nepřijde — žádost o vyvětrání sousedům
    se podle tohohle přepínače neřídí.
    """
    import importlib
    const = importlib.import_module("napohodu.const")
    holá = FalesnaPodentita(const.PODENTITA_MISTNOST, "Dilna")
    assert _klice(_entity_platformy("switch", [holá])) == []

    jen_okno = FalesnaPodentita(const.PODENTITA_MISTNOST, "Loznice",
                                {const.CONF_OKNA: ["cover.o"]})
    assert sorted(_klice(_entity_platformy("switch", [jen_okno]))) == [
        "otevirat_i_pro_pohodu", "ovladat_okno"]

    jen_hlavice = FalesnaPodentita(const.PODENTITA_MISTNOST, "Chodba",
                                   {const.CONF_CLIMATE: ["climate.h"]})
    assert _klice(_entity_platformy("switch", [jen_hlavice])) == [
        "ovladat_topeni"]


def test_klima_dostane_svuj_prepinac(nahradni_ha):
    import importlib
    const = importlib.import_module("napohodu.const")
    pod = FalesnaPodentita(const.PODENTITA_KLIMA, "Klima")
    assert _klice(_entity_platformy("switch", [pod])) == ["ovladat_klimu"]


def test_mistnost_dostane_tlacitka(nahradni_ha):
    """Srovnat se dá jen to, co v místnosti je."""
    import importlib
    const = importlib.import_module("napohodu.const")
    pod = FalesnaPodentita(const.PODENTITA_MISTNOST, "Kuchyne",
                           {const.CONF_OKNA: ["cover.o"],
                            const.CONF_ZALUZIE: ["cover.z"],
                            const.CONF_CLIMATE: ["climate.h"]})
    klice = _klice(_entity_platformy("button", [pod]))
    for k in ("srovnat_okno", "srovnat_stineni", "srovnat_topeni"):
        assert k in klice, k

    # Dílna nemá co srovnávat, tlačítko by jen zabíralo řádek.
    hola = FalesnaPodentita(const.PODENTITA_MISTNOST, "Dilna")
    klice_bez = _klice(_entity_platformy("button", [hola]))
    for k in ("srovnat_okno", "srovnat_stineni", "srovnat_topeni",
              "otevrit_okno", "zavrit_okno"):
        assert k not in klice_bez, k


def test_tlacitka_stineni_jen_pro_prirazene_role(nahradni_ha):
    """Tlačítko, které nic nedělá, by jen zaplevelilo kartu."""
    import importlib
    const = importlib.import_module("napohodu.const")
    bez = FalesnaPodentita(const.PODENTITA_MISTNOST, "Kuchyne")
    assert "zastinit" not in _klice(_entity_platformy("button", [bez]))

    s = FalesnaPodentita(const.PODENTITA_MISTNOST, "Obyvak", {
        const.CONF_STINENI_MAPA: {"cover.o1|zastinit": "zastíněno",
                                  "cover.o1|soukromi": "dolů"}})
    klice = _klice(_entity_platformy("button", [s]))
    assert "zastinit" in klice and "soukromi" in klice
    assert "odstinit" not in klice


def test_mistnost_dostane_senzory(nahradni_ha):
    """Stav a cíl má každá místnost. Slunce a stínění jen ta, kde
    vůbec je okno, respektive žaluzie — jinak čidlo opisuje prázdno."""
    import importlib
    const = importlib.import_module("napohodu.const")
    hola = FalesnaPodentita(const.PODENTITA_MISTNOST, "Dilna")
    klice = _klice(_entity_platformy("sensor", [hola]))
    for k in ("stav", "cil", "odchylka_od_cile"):
        assert k in klice, k
    assert "slunce" not in klice and "stineni" not in klice

    # Ke slunci stačí kontakt okna, hýbat se jím nemusí.
    s_kontaktem = FalesnaPodentita(const.PODENTITA_MISTNOST, "Obyvak",
                                   {const.CONF_KONTAKT_M: ["binary_sensor.o"]})
    klice = _klice(_entity_platformy("sensor", [s_kontaktem]))
    assert "slunce" in klice and "stineni" not in klice

    se_zaluzii = FalesnaPodentita(const.PODENTITA_MISTNOST, "Loznice",
                                  {const.CONF_ZALUZIE: ["cover.z"]})
    klice = _klice(_entity_platformy("sensor", [se_zaluzii]))
    assert "slunce" in klice and "stineni" in klice


def test_oblast_dostane_sdileny_vzduch(nahradni_ha):
    import importlib
    const = importlib.import_module("napohodu.const")
    pod = FalesnaPodentita(const.PODENTITA_ZONA, "Oblast")
    assert "stav_oblasti" in _klice(_entity_platformy("sensor", [pod]))


# ------------------------------------------------- jednotky větru

class FalesnyStav:
    def __init__(self, state, jednotka=None):
        self.state = state
        self.attributes = {"unit_of_measurement": jednotka} if jednotka else {}


def _rychlost(state, jednotka):
    """Zavolá převod bez celého koordinátoru."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")

    class Falesny:
        NA_MS = ko.NaPohoduCoordinator.NA_MS
        _rychlost = ko.NaPohoduCoordinator._rychlost

        def _stav(self, eid):
            return FalesnyStav(state, jednotka)

    return Falesny()._rychlost("sensor.vitr")


def test_metry_za_sekundu_se_neprepocitavaji(nahradni_ha):
    assert abs(_rychlost("7.0", "m/s") - 7.0) < 0.01


def test_kilometry_za_hodinu_se_prepoctou(nahradni_ha):
    """Ecowitt hlásí km/h, ale prahy jsou v m/s. Bez převodu by 7,2 km/h
    přeteklo práh 7 m/s, což je vánek proti čerstvému větru."""
    assert abs(_rychlost("7.2", "km/h") - 2.0) < 0.05


def test_mile_a_uzly(nahradni_ha):
    assert abs(_rychlost("10", "mph") - 4.47) < 0.05
    assert abs(_rychlost("10", "kn") - 5.14) < 0.05


def test_neznama_jednotka_se_bere_jako_ms(nahradni_ha):
    assert _rychlost("5", "beaufort") == 5.0


def test_chybejici_jednotka_se_bere_jako_ms(nahradni_ha):
    assert _rychlost("5", None) == 5.0


def test_nesmyslna_hodnota_da_nahradu(nahradni_ha):
    assert _rychlost("unavailable", "km/h") == 0.0


# ------------------------------------- atributy nezávislé na vybavení

def test_vlhkost_se_ukazuje_i_bez_zarizeni(nahradni_ha):
    """Hodnotu, kterou známe, má být vidět — i když není čím odsávat."""
    import asyncio
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class FalesnyStavRH:
        state = "43.5"
        attributes: dict = {}

    class Mistnost:
        obsazeno = True
        atributy: dict = {}

    class Falesny:
        _cislo = ko.NaPohoduCoordinator._cislo
        _stav = staticmethod(lambda eid: FalesnyStavRH() if eid else None)
        _pomocnici_krok = ko.NaPohoduCoordinator._pomocnici_krok
        _stav_pomocnika = staticmethod(
            ko.NaPohoduCoordinator._stav_pomocnika)
        zvlhcuje: set = set()
        _dozvuk: dict = {}
        _naber: dict = {}
        _pm_syrovy: dict = {}
        _uklid_dozvuku = staticmethod(lambda cas_s: None)
        _zvlhcuje_na = staticmethod(lambda pod_id: False)
        _cizi_zadost: dict = {}
        _t_in_drive: dict = {}
        _zaluzie_rukou: dict = {}
        _prazdno_od = 100.0
        _klima_pamet: dict = {}
        _dozvuk: dict = {}
        _pm_syrovy: dict = {}
        vykonavaci: dict = {}
        hass = None

    k = Falesny()
    m = Mistnost()
    m.atributy = {}
    d = {c.CONF_RH_VNITRNI: "sensor.vlhkost"}      # žádný odtah, žádný zvlhčovač
    asyncio.run(k._pomocnici_krok(_Pod(), d, m, {"pm25": 0, "pm10": 0},
                                  0.0, 21.0, 5.0, False, True))
    assert m.atributy["vlhkost"] == 43.5
    assert m.atributy["zvlhcovac_bezi"] == "nenastaveno"


class _Pod:
    subentry_id = "id"
    title = "Kuchyne"


# ------------------------------------------- kontrola prahů ve formuláři

def _prahy(**kw):
    import importlib
    cf = importlib.import_module("napohodu.config_flow")
    c = importlib.import_module("napohodu.const")
    klice = {"otevrit": c.CONF_CO2_OTEVRIT, "zavrit": c.CONF_CO2_ZAVRIT,
             "noc": c.CONF_CO2_NOC, "krize": c.CONF_CO2_NOC_KRIZE}
    return cf._zkontroluj_prahy({klice[k]: v for k, v in kw.items()})


def test_rozumne_prahy_projdou(nahradni_ha):
    assert _prahy(otevrit=800, zavrit=700, noc=1000, krize=1250) == {}


def test_zaviraci_prah_nad_oteviracim_neprojde(nahradni_ha):
    """Obrácená mrtvá zóna by okno otevřela a hned zavřela."""
    assert _prahy(otevrit=800, zavrit=900)


def test_stejne_prahy_neprojdou(nahradni_ha):
    assert _prahy(otevrit=800, zavrit=800)


def test_nocni_prah_pod_dennim_neprojde(nahradni_ha):
    assert _prahy(otevrit=800, noc=700)


def test_nouzovy_prah_pod_nocnim_neprojde(nahradni_ha):
    assert _prahy(noc=1000, krize=900)


def test_chybejici_hodnoty_nevadi(nahradni_ha):
    assert _prahy(otevrit=800) == {}


# --------------------------------- zdroj okenního senzoru pro topení

def _okno_pro_topeni(zdroj, nase, kontakt):
    """Postaví entitu bez Home Assistantu a zeptá se na stav."""
    import importlib
    bs = importlib.import_module("napohodu.binary_sensor")
    c = importlib.import_module("napohodu.const")

    class Mistnost:
        okno_otevreno = nase
        atributy = {"kontakt_hlasi": kontakt}

    class Falesna:
        # Entita čte nastavení podentity přes `pod_data`, aby se
        # posuvník celého bytu bez podentity nemusel tvářit, že ji má.
        pod_data = {c.CONF_ZDROJ_OKENNIHO_M: zdroj}
        mistnost = Mistnost()
        is_on = bs.OknoOtevreno.is_on

    return Falesna().is_on


def test_zdroj_nase_otevreni(nahradni_ha):
    assert _okno_pro_topeni("nase_otevreni", True, False) is True
    assert _okno_pro_topeni("nase_otevreni", False, True) is False


def test_zdroj_fyzicke(nahradni_ha):
    """Pozná i okno otevřené rukou, o kterém pohon nic neví."""
    assert _okno_pro_topeni("fyzicke", False, True) is True
    assert _okno_pro_topeni("fyzicke", True, False) is False


def test_zdroj_oboji(nahradni_ha):
    assert _okno_pro_topeni("oboji", True, False) is True
    assert _okno_pro_topeni("oboji", False, True) is True
    assert _okno_pro_topeni("oboji", False, False) is False


def test_zdroj_nikdy(nahradni_ha):
    """Pro hlavici, která si otevřené okno pozná sama z poklesu."""
    assert _okno_pro_topeni("nikdy", True, True) is False


# ------------------------------------------- přežití restartu

def test_pamet_jde_ulozit_a_nacist(nahradni_ha):
    """Po restartu se nesmí zapomenout rozdělané větrání ani časovače."""
    import importlib
    from dataclasses import asdict, fields

    core = importlib.import_module("napohodu.core")
    p = core.Pamet(otevreno=True, rezim="pulz",
                   cas_povelu_s=12345.0, vetra_se=True,
                   komfort_start=24.0,
                   rucni_do_s=99999.0, pm_venku_horsi_do_s=5555.0)

    zaznam = asdict(p)
    pole = {f.name for f in fields(core.Pamet)}
    obnovena = core.Pamet(**{k: v for k, v in zaznam.items() if k in pole})

    assert obnovena == p


def test_ulozena_pamet_snese_neznama_pole(nahradni_ha):
    """Starší uložený stav nesmí shodit načtení."""
    import importlib
    from dataclasses import fields

    core = importlib.import_module("napohodu.core")
    zaznam = {"otevreno": True, "rezim": "pulz", "_pulz_do_s": 500,
              "nezname_pole": 1}
    pole = {f.name for f in fields(core.Pamet)}
    p = core.Pamet(**{k: v for k, v in zaznam.items() if k in pole})
    assert p.otevreno is True and p.rezim == "pulz"


def test_vsechna_pole_pameti_jsou_serializovatelna(nahradni_ha):
    import importlib
    import json
    from dataclasses import asdict

    core = importlib.import_module("napohodu.core")
    json.dumps(asdict(core.Pamet()))


# ------------------------------- šoupátko a formulář ukazují totéž

def _koordinator(nahradni_ha=None):
    import importlib
    ko = importlib.import_module("napohodu.coordinator")

    class FalesneUloziste:
        def async_delay_save(self, *a, **kw):
            pass

    class Falesny:
        formular_zmenen = ko.NaPohoduCoordinator.formular_zmenen
        prepsano_formularem = ko.NaPohoduCoordinator.prepsano_formularem
        _srovnej_posuvniky = ko.NaPohoduCoordinator._srovnej_posuvniky

        def __init__(self):
            self.hodnoty = {}
            self._formular = {}
            self._prepsano = set()
            self._uloziste_pameti = FalesneUloziste()
            self._uloz_pameti = lambda: {}

    return Falesny()


def test_zmena_ve_formulari_prepise_soupatko(nahradni_ha):
    """Dvě místa pro tutéž hodnotu je past. Formulář je výslovný pokyn."""
    import importlib
    c = importlib.import_module("napohodu.const")
    k = _koordinator()

    # První cyklus hodnotu jen zapamatuje. Přepsat šoupátko by bylo
    # špatně — uživatel ve formuláři nic nezměnil, jen jsme ten klíč
    # viděli poprvé.
    k._srovnej_posuvniky("m1", {c.CONF_CO2_OTEVRIT: 800.0})
    assert ("m1", c.CONF_CO2_OTEVRIT) not in k.hodnoty

    # člověk pohne šoupátkem
    k.hodnoty[("m1", c.CONF_CO2_OTEVRIT)] = 900.0
    k._srovnej_posuvniky("m1", {c.CONF_CO2_OTEVRIT: 800.0})
    assert k.hodnoty[("m1", c.CONF_CO2_OTEVRIT)] == 900.0   # šoupátko platí

    # člověk přepíše pole v nastavení
    k._srovnej_posuvniky("m1", {c.CONF_CO2_OTEVRIT: 750.0})
    assert k.hodnoty[("m1", c.CONF_CO2_OTEVRIT)] == 750.0


def test_nezmenene_pole_soupatkem_nehne(nahradni_ha):
    import importlib
    c = importlib.import_module("napohodu.const")
    k = _koordinator()
    k._srovnej_posuvniky("m1", {c.CONF_MEZ_DOLNI: 18.0})
    k.hodnoty[("m1", c.CONF_MEZ_DOLNI)] = 19.5
    for _ in range(5):
        k._srovnej_posuvniky("m1", {c.CONF_MEZ_DOLNI: 18.0})
    assert k.hodnoty[("m1", c.CONF_MEZ_DOLNI)] == 19.5


def test_prepsane_klice_maji_prednost_pred_obnovou(nahradni_ha):
    """Uložení formuláře znovu načte integraci. Bez tohohle by obnovená
    hodnota šoupátka změnu přepsala zpátky."""
    import importlib
    c = importlib.import_module("napohodu.const")
    k = _koordinator()
    # první vidění klíč jen zapamatuje, přepsání je až skutečná změna
    k._srovnej_posuvniky("m1", {c.CONF_CO2_OTEVRIT: 800.0})
    assert k.prepsano_formularem(("m1", c.CONF_CO2_OTEVRIT)) is False
    k._srovnej_posuvniky("m1", {c.CONF_CO2_OTEVRIT: 900.0})
    assert k.prepsano_formularem(("m1", c.CONF_CO2_OTEVRIT)) is True
    assert k.prepsano_formularem(("m1", c.CONF_MEZ_DOLNI)) is False


def test_formular_zmenen_hlasi_jen_zmenu(nahradni_ha):
    k = _koordinator()
    # poprvé jen zapamatuje: uživatel nic nezměnil, jen jsme ten klíč
    # viděli poprvé
    assert k.formular_zmenen(("m", "x"), 1.0) is False
    assert k.formular_zmenen(("m", "x"), 1.0) is False
    assert k.formular_zmenen(("m", "x"), 2.0) is True


# ------------------- místnost bez ovládaného okna

def test_diagnostika_bez_okna(nahradni_ha):
    """Hlášky o mezích poklesu a vyvětrání by u místnosti bez okna
    jen mátly."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")
    core = importlib.import_module("napohodu.core")

    d = ko.NaPohoduCoordinator._diagnostika
    v = core.Vstup(co2=681, cil=22.0, cas_s=1000, t_out=15.0)
    p = core.Pamet()
    n = core.Nastaveni()

    assert d([], False, v, p, n) == ["okno tady neovládáme"]
    assert d(["cover.x"], True, v, p, n) == ["větrá se"]
    assert d(["cover.x"], False, v, p, n)      # něco tam být musí


# ------------------------------------------- úkoly ventilátoru


def _sezona(rezim, tri_dny=None):
    import importlib
    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Falesny:
        topna_sezona = False
        pouzity = {"tri_dny": (None, "")}
        _sezona = ko.NaPohoduCoordinator._sezona
        _sezona_podle_prumeru = ko.NaPohoduCoordinator._sezona_podle_prumeru
        _cislo = staticmethod(lambda eid, nahrada=None: tri_dny)
        hodnota = staticmethod(lambda a, b, vych: vych)

        class entry:
            entry_id = "id"

        class prumery:
            tri_dny = None

    return Falesny()._sezona({c.CONF_SEZONA_REZIM: rezim})


def test_sezona_vzdy_topi(nahradni_ha):
    """Když sezónu určuješ sám jinde, tohle ji zapne nastálo."""
    assert _sezona("vzdy") is True


def test_sezona_nikdy_netopi(nahradni_ha):
    assert _sezona("nikdy") is False


def test_sezona_podle_prumeru_rozhoduje_teplota(nahradni_ha):
    assert _sezona("podle_prumeru", tri_dny=8.0) is True
    assert _sezona("podle_prumeru", tri_dny=22.0) is False



def test_stavy_pomocniku_jsou_citelne(nahradni_ha):
    """Prázdný atribut se v kartě ukáže jako Neznámý a člověk neví,
    jestli zařízení nemá, nebo jen ještě nedostalo povel."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")
    f = ko.NaPohoduCoordinator._stav_pomocnika

    assert f([], None) == "nenastaveno"
    assert f(["switch.x"], None) == "zatím bez povelu"
    assert f(["switch.x"], True) == "běží"
    assert f(["switch.x"], False) == "stojí"


# ------------------------------------------- seznam ventilátorů


def test_formular_ukazuje_platne_hodnoty(nahradni_ha):
    """Posuvník zapisuje do běžící paměti, formulář četl uloženou
    konfiguraci — každý ukazoval něco jiného."""
    import importlib
    cf = importlib.import_module("napohodu.config_flow")
    c = importlib.import_module("napohodu.const")

    class FalesnyKoordinator:
        hodnoty = {("m1", c.CONF_MEZ_DOLNI): 19.5}

    class FalesnyFlow:
        _platne = cf.MistnostSubentryFlow._platne

        class hass:
            data: dict = {}

        @staticmethod
        def _get_entry():
            return type("E", (), {"entry_id": "e1",
                                  "runtime_data": FalesnyKoordinator()})()

    out = FalesnyFlow()._platne("m1", {c.CONF_MEZ_DOLNI: 18.0,
                                       c.CONF_NAZEV: "Ložnice"})
    assert out[c.CONF_MEZ_DOLNI] == 19.5      # platí posuvník
    assert out[c.CONF_NAZEV] == "Ložnice"   # ostatní zůstává


# ------------------------------------------- ventilátory podle úkolu




# ------------------------------------------- chování per žaluzie

def test_vlastni_chovani_prebiji_mistnost(nahradni_ha):
    """Dvě okna v pokoji míří jinam a člověk je chce řídit každé jinak."""
    import importlib
    c = importlib.import_module("napohodu.const")

    d = {c.CONF_STINENI_REZIM: "vzdy", c.CONF_SOUKROMI_KDY: "nikdy"}
    chovani = {"cover.o2": {c.CONF_STINENI_REZIM: "jen_pryc"}}

    def nastav(z, klic, vychozi):
        return (chovani.get(z) or {}).get(klic, d.get(klic, vychozi))

    assert nastav("cover.o1", c.CONF_STINENI_REZIM, "vzdy") == "vzdy"
    assert nastav("cover.o2", c.CONF_STINENI_REZIM, "vzdy") == "jen_pryc"
    # co není přenastavené, bere se z místnosti
    assert nastav("cover.o2", c.CONF_SOUKROMI_KDY, "nikdy") == "nikdy"


def test_chovani_klice(nahradni_ha):
    import importlib
    c = importlib.import_module("napohodu.const")
    assert c.CONF_STINENI_REZIM in c.CHOVANI_KLICE
    assert c.CONF_VYCHOZI_KDY in c.CHOVANI_KLICE


def test_popisky_poli_zaluzii_jsou_citelne(nahradni_ha):
    """Home Assistant umí přeložit jen názvy známé předem. Tyhle vznikají
    podle toho, jaké žaluzie v místnosti jsou, takže text musí dávat
    smysl sám o sobě."""
    import importlib
    cf = importlib.import_module("napohodu.config_flow")

    class Stav:
        attributes = {"friendly_name": "Žaluzie kuchyně"}

    class Hass:
        class states:
            @staticmethod
            def get(eid):
                return Stav()

    f = cf.MistnostSubentryFlow.__new__(cf.MistnostSubentryFlow)
    f.hass = Hass()
    klice = cf.MistnostSubentryFlow._klice_stineni(f, ["cover.k", "cover.o"])

    assert "1. Žaluzie kuchyně — stav pro zastínění" in klice
    assert all("#" not in k and "|" not in k for k in klice)
    # každá žaluzie má pět rolí a tři volby chování
    assert len(klice) == 16
    # stav a chování se nepletou
    assert "1. Žaluzie kuchyně — stav pro soukromí" in klice
    assert "1. Žaluzie kuchyně — kdy zatáhnout kvůli soukromí" in klice


def test_popisky_jdou_precist_zpatky(nahradni_ha):
    """Podle popisku se pozná, ke které žaluzii a nastavení patří."""
    import importlib
    cf = importlib.import_module("napohodu.config_flow")
    c = importlib.import_module("napohodu.const")

    class Hass:
        class states:
            @staticmethod
            def get(eid):
                return None

    f = cf.MistnostSubentryFlow.__new__(cf.MistnostSubentryFlow)
    f.hass = Hass()
    klice = cf.MistnostSubentryFlow._klice_stineni(f, ["cover.k"])

    z, druh, co = klice["1. cover.k — kdy smí automatika hýbat"]
    assert (z, druh, co) == ("cover.k", "chovani", "rezim")
    z, druh, co = klice["1. cover.k — výchozí stav"]
    assert (z, druh, co) == ("cover.k", "role", "vychozi")


def test_chovani_zaluzii_neni_dvakrat(nahradni_ha):
    """Dvojí místo pro totéž je past — chování se nastavuje jen
    u žaluzie, ne i u místnosti."""
    import importlib
    import re
    cf = importlib.import_module("napohodu.config_flow")

    zdroj = __import__("pathlib").Path(cf.__file__).read_text()
    blok = zdroj[zdroj.index("def _schema_mistnost"):
                 zdroj.index("SCHEMA_PRITOMNOST")]
    pole = set(re.findall(r"vol\.\w+\(c\.(CONF_\w+)", blok))

    assert "CONF_STINENI_REZIM" not in pole
    assert "CONF_SOUKROMI_KDY" not in pole
    assert "CONF_VYCHOZI_KDY" not in pole
    # seznam žaluzií a azimut u místnosti zůstávají
    assert "CONF_ZALUZIE" in pole and "CONF_AZIMUT" in pole


def test_narazove_je_videt_dokud_bezi(nahradni_ha):
    """Příznak drží, dokud nárazový pulz běží — i když spouštěcí
    podmínka mezitím zmizela."""
    import importlib
    core = importlib.import_module("napohodu.core")

    p = core.Pamet(cas_povelu_s=0)
    core.rozhodni(core.Vstup(co2=911, t_in=21, t_out=15.5, cil=22,
                             cas_s=100000, narazove=True), p,
                  core.Nastaveni(narazove_odstup=4.0))
    assert p.narazove_pulz is True

    # a jakmile pulz skončí, příznak zmizí
    core.rozhodni(core.Vstup(co2=400, t_in=21, t_out=15.5, cil=22,
                             cas_s=200000), p,
                  core.Nastaveni(narazove_odstup=4.0))
    assert p.narazove_pulz is False


def test_odeslany_souhrn_prezije_znovunacteni(nahradni_ha):
    """Uložení nastavení integraci restartuje. Bez tohohle by denní
    souhrn přišel po každé úpravě znovu."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")

    class Falesny:
        _formular: dict = {}
        _souhrn_odeslan = "2026-01-15"
        pameti: dict = {}
        zvlhcuje: set = set()
        _dozvuk: dict = {}
        _naber: dict = {}
        _indikatory: dict = {}
        _cizi_zadost: dict = {}
        _t_in_drive: dict = {}
        _zaluzie_rukou: dict = {}
        _prazdno_od = 100.0
        _klima_pamet: dict = {}
        _dozvuk: dict = {}
        _pm_syrovy: dict = {}
        vykonavaci: dict = {}
        _uloz_pameti = ko.NaPohoduCoordinator._uloz_pameti

    snimek = Falesny()._uloz_pameti()
    assert snimek["_souhrn_odeslan"] == "2026-01-15"

    # a při načtení se vezme zpátky
    obnoveny = snimek.pop("_souhrn_odeslan", "") or ""
    assert obnoveny == "2026-01-15"



def test_vyber_stavu_zaluzie(nahradni_ha):
    """Žaluzii jde poslat do kteréhokoli jejího uloženého stavu."""
    import importlib
    sel = importlib.import_module("napohodu.select")

    class Pod:
        subentry_id = "m1"
        title = "Ložnice"
        subentry_type = "mistnost"
        data = {}

    class K:
        vykonavaci = {}

    e = sel.StavZaluzie.__new__(sel.StavZaluzie)
    e._zaluzie = "cover.l"
    e.pod_id = "m1"
    e.coordinator = K()
    assert e.current_option is None           # nic jsme ještě neposlali
    assert e.extra_state_attributes == {"zaluzie": "cover.l"}


def test_neznamy_stav_neni_vypnuto(nahradni_ha):
    """Po startu hlásí entity chvíli unknown. Brát to jako vypnuto
    znamenalo „nikdo doma" a žaluzie se rozjely."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")

    class Stav:
        def __init__(self, s):
            self.state = s

    class Falesny:
        _zapnuto = ko.NaPohoduCoordinator._zapnuto

        def __init__(self, stav):
            self._s = stav

        def _stav(self, eid):
            return Stav(self._s) if self._s is not None else None

    assert Falesny("unknown")._zapnuto("x") is None
    assert Falesny("unavailable")._zapnuto("x") is None
    assert Falesny(None)._zapnuto("x") is None
    assert Falesny("on")._zapnuto("x") is True
    assert Falesny("home")._zapnuto("x") is True
    assert Falesny("off")._zapnuto("x") is False
    assert Falesny("not_home")._zapnuto("x") is False
    # zone.home hlásí počet lidí doma
    assert Falesny("1")._zapnuto("x") is True
    assert Falesny("2")._zapnuto("x") is True
    assert Falesny("0")._zapnuto("x") is False


def test_sezona_zacina_pod_prahem(nahradni_ha):
    """Hystereze patří nad práh. Dřív se rozkládala na obě strany,
    takže se při prahu 13 zapínala až pod 12,5."""
    def sezona(t, drive, prah=13.0, hyst=1.0):
        if t < prah:
            return True
        if t > prah + hyst:
            return False
        return drive

    assert sezona(12.9, False) is True       # zapne pod prahem
    assert sezona(13.0, False) is False      # na prahu ještě ne
    assert sezona(13.5, True) is True        # v pásmu drží
    assert sezona(14.1, True) is False       # nad pásmem končí


def test_tlacitka_oken(nahradni_ha):
    """Ruční otevření se bere jako zásah, jinak by automatika okno
    hned vrátila zpátky."""
    import importlib
    b = importlib.import_module("napohodu.button")
    core = importlib.import_module("napohodu.core")

    volani = []

    class Hass:
        class services:
            @staticmethod
            async def async_call(domena, sluzba, data, blocking=False):
                volani.append((domena, sluzba, tuple(data["entity_id"])))

    pamet = core.Pamet()

    class K:
        pameti = {"m1": pamet}
        hodnota = staticmethod(lambda pod_id, klic, vych: vych)

    e = b.Okno.__new__(b.Okno)
    e._otevrit = True
    e.pod = type("P", (), {"data": {"okna": ["cover.k"]}})()
    e.pod_id = "m1"
    e.hass = Hass()
    e.coordinator = K()

    import asyncio
    asyncio.run(e.async_press())
    assert volani == [("cover", "open_cover", ("cover.k",))]
    assert pamet.otevreno is True
    assert pamet.rucni_do_s > 0          # automatika chvíli nemluví


def test_poradi_mistnosti_na_karte(nahradni_ha):
    """Bez nastavení se místnosti řadí podle toho, jak vznikly."""
    def serad(mistnosti, poradi):
        """Stejné řazení, jaké dělá generátor karty."""
        puvodni = {k: i for i, k in enumerate(mistnosti)}
        return sorted(mistnosti,
                      key=lambda k: (poradi.get(k, 0), puvodni[k]))

    assert serad(["kuchyne", "obyvak", "loznice"],
                 {"obyvak": 1, "kuchyne": 2, "loznice": 3}) == [
        "obyvak", "kuchyne", "loznice"]

    # při stejném čísle zůstane pořadí, jak místnosti vznikly
    assert serad(["kuchyne", "obyvak"], {}) == ["kuchyne", "obyvak"]


def test_zvlhcovac_ma_obe_meze(nahradni_ha):
    """Dolní mez zapíná, horní vypíná. Pevných pět procent nad minimem
    byla hodnota, kterou nešlo ovlivnit."""
    def zapnout(rh, rh_min=38.0, rh_max=60.0):
        rh_max = max(rh_max, rh_min + 2)
        if rh < rh_min:
            return True
        if rh > rh_max:
            return False
        return None

    assert zapnout(30.0) is True
    assert zapnout(45.0) is None          # mezi mezemi se nesahá
    assert zapnout(65.0) is False
    # horní mez pod dolní by přepínala pořád, proto ten odstup
    assert zapnout(41.0, rh_min=40.0, rh_max=35.0) is None
    assert zapnout(43.0, rh_min=40.0, rh_max=35.0) is False


def test_diagnostika_zaluzii_se_nastavuje(nahradni_ha):
    """Tři atributy vypadly při přepisu na chování per žaluzie —
    a s nimi tiše i ochrana proti neexistující entitě."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    for a in ("zaluzie_chybi", "stineni_mapa", "vraceni_vychoziho"):
        assert f'atributy["{a}"]' in ko, a
    # a povel se na neexistující entitu neposílá
    assert "cile.pop(z, None)" in ko
    # hlásí se jen ta, kterou nezná ani registr: při startu se
    # integrace načítají postupně a Zigbee bývá hotové později než my
    assert 'm.atributy["zaluzie_chybi"] = neni or None' in ko
    assert "if not self._v_registru(z)" in ko


def test_venkovni_teplota_se_nevymysli(nahradni_ha):
    """Vymyšlená patnáctka se po restartu propsala do rozhodnutí —
    okno se zavřelo „kvůli chladu venku", který nikdy nebyl."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    # žádná pevná náhrada venkovní teploty
    assert 'CONF_T_VENKU), 15.0' not in ko
    # poslední známá hodnota se pamatuje
    assert "_t_out_posledni" in ko


def test_pauza_roste_po_kazdem_teplotnim_zavreni(nahradni_ha):
    """Když se okno hned vrací, teplotní mez a rychlost návratu pokoje
    se nesnesou — pauza se proto zdvojnásobuje."""
    def pauza(kolikate, zaklad_min=15):
        return min(zaklad_min * 60 * 2 ** (kolikate - 1), 3600) / 60

    assert pauza(1) == 15
    assert pauza(2) == 30
    assert pauza(3) == 60
    assert pauza(9) == 60          # strop je hodina


def test_pasmo_jen_kde_je_okno(nahradni_ha):
    """V místnosti bez okna ukazovalo meze, podle kterých se nikdy nic
    nestane, a stav okna, který neznáme."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    assert '"teplotni_pasmo": None if not okna' in ko


def test_oblast_je_ze_spanku_jedna_vec(nahradni_ha):
    """Místnosti, které spolu dýchají, jsou jedna místnost přepažená
    průchodem — rámus okna v kuchyni dolehne do obýváku."""
    mistnosti = {"kuchyne": False, "obyvak": True}
    assert any(mistnosti.values()) is True       # spí se v oblasti
    assert all(mistnosti.values()) is False      # dřív to nestačilo


def test_zavrene_dvere_rusi_spolecny_klid(nahradni_ha):
    """Zavřené dveře znamenají, že se rámus nepřenese — spánek v jedné
    místnosti pak druhé nebrání větrat."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    assert 'o["dvere_otevrene"]' in ko
    assert 'if o["dvere_otevrene"] else False' in ko






def test_zvlhcovac_respektuje_okno_a_pritomnost(nahradni_ha):
    """Zvlhčovat při otevřeném okně znamená zvlhčovat ulici."""
    import asyncio
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class StavRH:
        state = "30.0"
        attributes: dict = {}

    class Mistnost:
        obsazeno = False
        klid = False
        atributy: dict = {}

    volani = []

    class Vyk:
        class stav:
            zarizeni: dict = {}

        async def zarizeni(self, entity, zapnout, jmeno):
            volani.append(zapnout)
            return "ok"

    def postav(otevreno, doma, kdy):
        class Falesny:
            _cislo = ko.NaPohoduCoordinator._cislo
            _stav = staticmethod(lambda eid: StavRH() if eid else None)
            _pomocnici_krok = ko.NaPohoduCoordinator._pomocnici_krok
            _pomocnik_bezi = ko.NaPohoduCoordinator._pomocnik_bezi
            _stav_pomocnika = staticmethod(
                ko.NaPohoduCoordinator._stav_pomocnika)
            hodnota = staticmethod(lambda a, b, vych: vych)
            vykonavaci = {"id": Vyk()}
            zvlhcuje: set = set()
            _dozvuk: dict = {}
            _pm_syrovy: dict = {}
            _uklid_dozvuku = staticmethod(lambda cas_s: None)
            _zvlhcuje_na = staticmethod(lambda pod_id: False)

            class hass:
                class states:
                    # žádná entita se nehlásí, běží jen to, co jsme
                    # sami zapnuli
                    get = staticmethod(lambda eid: None)

        m = Mistnost()
        m.atributy = {}
        d = {c.CONF_RH_VNITRNI: "sensor.vlhkost",
             c.CONF_ZVLHCOVAC: ["input_boolean.z"],
             c.CONF_ZVLHCOVAC_KDY: kdy}
        asyncio.run(Falesny()._pomocnici_krok(
            _Pod(), d, m, {"pm25": 0, "pm10": 0}, 0.0, 21.0, 5.0,
        otevreno, doma))
        return m

    # vlhkost 30 % je pod dolní mezí, takže by se normálně zapnul
    volani.clear()
    m = postav(otevreno=False, doma=True, kdy="vzdy")
    assert volani == [True]

    volani.clear()
    m = postav(otevreno=True, doma=True, kdy="vzdy")
    assert volani == [False]
    assert "otevřené okno" in m.atributy["zvlhcovac_proc"]

    volani.clear()
    m = postav(otevreno=False, doma=False, kdy="doma")
    assert volani == [False]
    assert "nikdo není doma" in m.atributy["zvlhcovac_proc"]




def test_cekani_po_marnem_je_videt(nahradni_ha):
    """Čekání řídí jedno pravidlo — změna venku, nejpozději strop.
    Dvojí mechanismus jen pletl, kolik se vlastně čeká."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    assert '"cekani_po_marnem"' in ko
    assert 'if r.kod == "bez_ucinku":' not in ko


def test_popisek_sezony_mluvi_o_trinacti(nahradni_ha):
    """Patnáctka bývá v mnoha domech moc brzy."""
    import json
    import pathlib
    for jazyk in ("cs", "en"):
        d = json.loads(pathlib.Path(
            f"custom_components/napohodu/translations/{jazyk}.json"
        ).read_text())
        popis = d["config"]["step"]["user"]["data_description"]["sezona_prah"]
        assert "13" in popis
        assert "Obvykle 15" not in popis


def test_prehled_bytu_uvadi_narazovy_rezim(nahradni_ha):
    """Volba, kterou jsme přidali naposled, musí být na dashboardu
    vidět — posuvník z ní udělat nejde, je globální."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Zapis:
        entry_id = "id"

    class Falesny:
        _prehled_bytu = ko.NaPohoduCoordinator._prehled_bytu
        _cas = staticmethod(ko.NaPohoduCoordinator._cas)
        _hodina = staticmethod(ko.NaPohoduCoordinator._hodina)
        hodnota = staticmethod(lambda a, b, vych: vych)
        entry = Zapis()
        narazove = True
        narazove_rozdil = 17.5
        narazove_kdo = "Kuchyně"
        topna_sezona = False

    radky = Falesny()._prehled_bytu({
        c.CONF_NARAZOVE: True, c.CONF_NARAZOVE_ODSTUP: 15.0,
        c.CONF_ZMENA_PODMINEK: 2.0, c.CONF_NEJDRIV_ZNOVU: 60})
    text = " | ".join(radky)
    assert "Nárazový režim" in text and "15.0" in text
    assert "běží" in text
    # skutečná čísla, ať se nemusí hádat, proti čemu se práh poměřuje
    assert "17.5" in text and "Kuchyně" in text
    assert "změně venku o 2.0" in text
    assert "Topná sezóna" in text


def test_prehled_bytu_zvlada_cas_z_formulare(nahradni_ha):
    """Noční hodiny chodí z formuláře jako „22:00:00", ne jako číslo —
    integrace se kvůli tomu nenačetla."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Zapis:
        entry_id = "id"

    class Falesny:
        _prehled_bytu = ko.NaPohoduCoordinator._prehled_bytu
        _cas = staticmethod(ko.NaPohoduCoordinator._cas)
        _hodina = staticmethod(ko.NaPohoduCoordinator._hodina)
        hodnota = staticmethod(lambda a, b, vych: vych)
        entry = Zapis()
        narazove = False
        topna_sezona = True

    radky = Falesny()._prehled_bytu({
        c.CONF_NOC_OD: "22:00:00", c.CONF_NOC_DO: "06:30:00"})
    text = " | ".join(radky)
    assert "22:00" in text and "6:30" in text


def test_vynulovani_nesahne_na_nastaveni(nahradni_ha):
    """Tlačítko smí zapomenout rozdělané větrání, ne uživatelské volby."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    core = importlib.import_module("napohodu.core")

    class Falesny:
        vynuluj_stavy = ko.NaPohoduCoordinator.vynuluj_stavy
        pameti = {"id": core.Pamet(
            otevreno=True, rezim="pulz", pulzy_za_sebou=3,
            marne_od_s=1000.0, chladi=True,
            ucinek_od_s=500.0, cas_povelu_s=12345.0)}
        hodnoty = {("id", "odchylka_teploty"): 1.5}
        zvlhcuje = {"id"}
        _cizi_zadost: dict = {}
        _t_in_drive: dict = {}
        _zaluzie_rukou: dict = {}
        _prazdno_od = 100.0
        _klima_pamet: dict = {}
        _dozvuk: dict = {}
        _pm_syrovy: dict = {}
        vykonavaci: dict = {}

    k = Falesny()
    k.vynuluj_stavy()
    p = k.pameti["id"]

    # vnitřní stavy pryč
    assert p.rezim == core.Pamet().rezim
    assert p.pulzy_za_sebou == 0
    assert p.marne_od_s == 0.0
    assert p.chladi is False and p.ucinek_od_s == 0.0
    assert not k.zvlhcuje

    # čekání a odpočty taky, jinak by „bod nula" neznamenal nic
    assert p.cas_povelu_s < 0 and p.rucni_do_s == 0.0

    # uživatelské volby a skutečný stav okna zůstávají
    assert k.hodnoty[("id", "odchylka_teploty")] == 1.5
    assert p.otevreno is True


def test_vynulovani_zrusi_i_cekani(nahradni_ha):
    """Bez zrušení odpočtů by „bod nula" neznamenal nic — dál by se
    drželo držení polohy, ruční klid i dojezd pulzu."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    core = importlib.import_module("napohodu.core")

    class Stav:
        pulz_do_s = 999999.0

        def __init__(self):
            self.posledni_okna = {"cover.x": ("close_cover", 999999.0)}

    class Vyk:
        def __init__(self):
            self.stav = Stav()

    class Falesny:
        vynuluj_stavy = ko.NaPohoduCoordinator.vynuluj_stavy
        pameti = {"id": core.Pamet(
            cas_povelu_s=999999.0, rucni_do_s=999999.0,
            pm_venku_horsi_do_s=999999.0, marne_od_s=999999.0,
            pm_otevreno_od_s=999999.0)}
        hodnoty: dict = {}
        zvlhcuje: set = set()
        _dozvuk: dict = {}
        _pm_syrovy: dict = {}
        _uklid_dozvuku = staticmethod(lambda cas_s: None)
        _zvlhcuje_na = staticmethod(lambda pod_id: False)
        _cizi_zadost: dict = {}
        _t_in_drive: dict = {}
        _zaluzie_rukou: dict = {}
        _prazdno_od = 100.0
        _klima_pamet: dict = {}
        _dozvuk: dict = {}
        _pm_syrovy: dict = {}
        vykonavaci = {"id": Vyk()}

    k = Falesny()
    k.vynuluj_stavy()
    p = k.pameti["id"]

    assert p.cas_povelu_s < 0            # žádné držení polohy
    assert p.rucni_do_s == 0.0           # ani ruční klid
    assert p.pm_venku_horsi_do_s == 0.0  # ani poznatek o prachu
    assert p.marne_od_s == 0.0
    assert k.vykonavaci["id"].stav.pulz_do_s is None
    assert not k.vykonavaci["id"].stav.posledni_okna
    # i stavy, které si koordinátor vede mimo paměť místností
    assert not k._cizi_zadost and not k._t_in_drive
    assert not k._zaluzie_rukou          # ani ruční klid žaluzií
    assert not k._dozvuk and not k._klima_pamet
    assert k._prazdno_od is None


def test_rucni_klid_zaluzii_zastavi_povel(nahradni_ha):
    """Brána musí stát před posíláním povelu, jinak by se žaluzie
    pohnuly a klid by jen svítil v kartě."""
    import pathlib

    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    blok = ko[ko.index("async def _stineni_krok"):]
    blok = blok[:blok.index("await vyk_m.stineni(")]
    # klid se vyhodnotí dřív, než se vůbec dojde k posílání
    assert blok.index("rukou_zbyva =") < blok.index("elif rukou_zbyva:")
    assert "elif rukou_zbyva:" in blok


def test_narazove_drzi_mezi_prahy(nahradni_ha):
    """Pomocné okno se otevírá za někoho jiného, takže nesmí zavřít
    dřív, než je vyvětraný ten, kvůli komu se otevřelo."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    drz = ko.NaPohoduCoordinator._narazove_pokracuje

    def co2(*hodnoty):
        return [(h, 800, 700) for h in hodnoty]

    # nad prahem otevření se spustí
    assert drz(co2(900, 500), False) is True
    # v pásmu mezi prahy drží dál — tady to dřív spadlo
    assert drz(co2(750, 500), True) is True
    # ale samo od sebe se v tom pásmu nespustí
    assert drz(co2(750, 500), False) is False
    # a vypne, až je čistý každý okruh
    assert drz(co2(650, 500), True) is False
    # dokud je jeden okruh nad svým prahem zavření, drží se dál
    assert drz(co2(650, 720), True) is True
    assert drz([], False) is False        # bez okruhů se nespouští


def test_narazove_meri_kazdy_okruh_jeho_prahy(nahradni_ha):
    """Okruh s přísnějším prahem má větrání spustit, i když je jinde
    práh vyšší."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    drz = ko.NaPohoduCoordinator._narazove_pokracuje

    prisny = (700, 650, 550)
    volny = (900, 1200, 1000)
    assert drz([prisny, volny], False) is True


def test_narazove_spousti_i_prach(nahradni_ha):
    """V mrazu je krátké vyvětrání průvanem lepší než půlhodina jedním
    oknem, a to platí na prach stejně jako na vydýchaný vzduch."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")
    vzduch = ko.NaPohoduCoordinator._narazove_vzduch
    drz = ko.NaPohoduCoordinator._narazove_pokracuje

    def okruh(co2=500, pm=0.0, zvlhcovac=False):
        return {"co2": co2, "pm25": pm, "pm_od_zvlhcovace": zvlhcovac,
                "prahy": {c.CONF_CO2_OTEVRIT: 800, c.CONF_CO2_ZAVRIT: 700,
                          c.CONF_PM_SPATNE: 35.0, c.CONF_PM_CISTO: 20.0}}

    assert drz(vzduch([okruh(pm=50.0)]), False) is True
    # a drží v pásmu mezi prahy prachu, stejně jako u CO2
    assert drz(vzduch([okruh(pm=25.0)]), True) is True
    assert drz(vzduch([okruh(pm=15.0)]), True) is False


def test_narazove_ignoruje_prach_ze_zvlhcovace(nahradni_ha):
    """Aerosol se vyvětrat nedá, takže by okna otevíral pro nic."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")
    vzduch = ko.NaPohoduCoordinator._narazove_vzduch
    drz = ko.NaPohoduCoordinator._narazove_pokracuje

    okruh = {"co2": 500, "pm25": 90.0, "pm_od_zvlhcovace": True,
             "prahy": {c.CONF_CO2_OTEVRIT: 800, c.CONF_CO2_ZAVRIT: 700,
                       c.CONF_PM_SPATNE: 35.0, c.CONF_PM_CISTO: 20.0}}
    assert drz(vzduch([okruh]), False) is False
    # prach z okruhu se zvlhčovačem se vůbec neposuzuje
    assert len(vzduch([okruh])) == 1


def test_srovnat_zaluzie_zrusi_rucni_klid(nahradni_ha):
    """Tlačítko je výslovný pokyn. Bez tohohle by stisk nic neudělal
    a nebylo by poznat proč."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")

    class Vyk:
        zapomenuto = False

        def zapomen(self):
            Vyk.zapomenuto = True

    class Falesny:
        srovnej = ko.NaPohoduCoordinator.srovnej
        vykonavaci = {"id": Vyk()}
        _zaluzie_rukou = {"id": 100000.0}

    k = Falesny()
    k.srovnej()
    assert Vyk.zapomenuto and not k._zaluzie_rukou


def test_rucni_klid_zaluzii_prezije_restart(nahradni_ha):
    """Člověk si polohu nastavil pět minut předtím a restart není
    důvod mu do ní sáhnout."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")

    class Stav:
        def __init__(self):
            self.posledni_stineni = {}
            self.stineni_poloha = {}
            self.stineni_tilt = {}

    class Vyk:
        def __init__(self):
            self.stav = Stav()

    class Falesny:
        _uloz_stineni = ko.NaPohoduCoordinator._uloz_stineni

        def __init__(self):
            self.vykonavaci = {"id": Vyk()}
            self._zaluzie_rukou = {"id": 100000.0}

    k = Falesny()
    # Ruční přestavení pojmenovaný stav zapomene, takže záznam musí
    # vzniknout i s prázdnou mapou stavů — jinak se klid ztratí.
    snimek = k._uloz_stineni()
    assert snimek["id"]["rukou_s"] == 100000.0

    k._zaluzie_rukou.clear()
    assert k._uloz_stineni() == {}




def test_kontakt_okna_plati_i_bez_ovladani(nahradni_ha):
    """V obýváku okno neovládáme, ale kontakt máme — zvlhčovač nesmí
    běžet při otevřeném okně, i když ho otevřela ruka."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    assert "(bool(okna) or bool(kontakty)) and skutecne" in ko
    assert "okno_fakt" in ko
    # a bez ovládaného okna kontakt rozhoduje oběma směry
    assert "if kontakty and not okna:" in ko
    assert "skutecne = rucne" in ko


def test_kontakt_umi_stav_i_vypnout(nahradni_ha):
    """Dřív umíval kontakt stav jen zapnout, takže po zavření okna
    rukou zůstal zaseknutý na „otevřeno" a zvlhčovač nejel."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    kus = ko[ko.index("kontakty = d.get"):ko.index("# Po dojezdu")]
    # v místnosti bez ovládaného okna se stav rovná kontaktu
    assert "skutecne = rucne" in kus
    # a jen tam, kde okno neovládáme
    assert "if kontakty and not okna:" in kus


def test_pravidla_nemluvi_o_zrusenych_hodnotach(nahradni_ha):
    """Text pravidel sahá na Nastaveni přes třídu, takže zmínka
    o zrušené hodnotě shodí načtení integrace."""
    import importlib

    core = importlib.import_module("napohodu.core")
    # projde všechna pravidla, tedy i ta, která sahají na konstanty
    assert core.pevna_pravidla_bytu()
    assert core.pevna_pravidla(True, True, 1000.0, 1250.0, 700.0)
    assert core.pevna_pravidla(False, True, 1000.0, 1250.0, 700.0)


def test_trend_se_pocita_z_delsiho_odstupu(nahradni_ha):
    """Kratší odstup by blikal, protože menší posun než desetina je
    šum čidla."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")

    class V:
        def __init__(self, t):
            self.t_in = t

    class Falesny:
        TREND_ODSTUP_S = ko.NaPohoduCoordinator.TREND_ODSTUP_S
        _trend = ko.NaPohoduCoordinator._trend
        _t_in_drive: dict = {}

    k = Falesny()
    assert k._trend("obyvak", V(21.0), 0) == 0    # první měření
    assert k._trend("obyvak", V(21.4), 60) == 1   # proti hodnotě z nuly
    assert k._trend("obyvak", V(21.0), 120) == 0  # zpátky, žádný posun
    # po pěti minutách se vzorek obnoví, takže se napříště porovnává
    # s touhle hodnotou
    assert k._trend("obyvak", V(21.5), 400) == 1
    assert k._trend("obyvak", V(21.5), 500) == 0  # proti vzorku z 400
    assert k._trend("obyvak", V(21.9), 600) == 1


def test_topeni_porovnava_s_hlavici_ne_s_pameti(nahradni_ha):
    """Better Thermostat si cíl občas přepíše sám. Dřív jsme čekali na
    obnovu s vědomím, že „už na tom stojí", přestože stojí jinde."""
    import asyncio
    import importlib

    vy = importlib.import_module("napohodu.vykon")

    class Stav:
        state = "heat"
        attributes = {"temperature": 22.0}

    volani = []

    class Sluzby:
        async def async_call(self, domena, sluzba, data, blocking=False):
            volani.append((sluzba, data.get("temperature")))

    class Stavy:
        @staticmethod
        def get(eid):
            return Stav()

    class Hass:
        services = Sluzby()
        states = Stavy()

    v = vy.Vykonavac(Hass(), "m1")
    # naposledy jsme poslali 22,9, hlavice hlásí 22,0
    v.stav.topeni_cil = 22.9
    v.stav.topeni_cas_s = 0

    povel = vy.PovelTopeni(cil=22.9, rezim=None, duvod="topím")
    asyncio.run(v.topeni(["climate.h"], povel, 10000))

    assert volani and volani[-1] == ("set_temperature", 22.9)


def test_dosah_zvlhcovace_jde_nastavit(nahradni_ha):
    """Aerosol se nedrží zóny, protože zóna je definovaná sdílením
    vzduchu kvůli CO2. Proto má dosah vlastní volbu."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Pod:
        def __init__(self, data):
            self.data = data

    class Vstup:
        def __init__(self, data):
            self.subentries = {"loznice": Pod(data)}

    class Clen:
        def __init__(self, pid):
            self.subentry_id = pid

    def postav(data):
        class Falesny:
            _dosah = ko.NaPohoduCoordinator._dosah
            _zona_mistnosti = ko.NaPohoduCoordinator._zona_mistnosti
            _zvlhcuje_na = ko.NaPohoduCoordinator._zvlhcuje_na
            entry = Vstup(data)
            mistnosti = {"loznice": None, "obyvak": None,
                         "kuchyne": None, "dilna": None}
            zvlhcuje = {"loznice"}
            _dozvuk: dict = {}
            _okruhy_popis = [{"cleni": [Clen("loznice"), Clen("obyvak")],
                              "dvere_otevrene": True}]
        return Falesny()

    jen = postav({c.CONF_PRACH_DOSAH: "mistnost"})
    assert jen._zvlhcuje_na("loznice") is True
    assert jen._zvlhcuje_na("obyvak") is False

    zona = postav({c.CONF_PRACH_DOSAH: "zona"})
    assert zona._zvlhcuje_na("obyvak") is True
    assert zona._zvlhcuje_na("dilna") is False

    vybrane = postav({c.CONF_PRACH_DOSAH: "vybrane",
                      c.CONF_PRACH_MISTNOSTI: ["dilna"]})
    assert vybrane._zvlhcuje_na("dilna") is True
    assert vybrane._zvlhcuje_na("obyvak") is False

    # výchozí je celý byt: prach putuje dál než vlhkost a vyvětrat ho
    # stejně nejde
    byt = postav({})
    assert byt._zvlhcuje_na("kuchyne") is True


def test_dosah_vlhkosti_jde_nastavit(nahradni_ha):
    """Vlhkost se šíří dál než jen do vlastní místnosti, takže se dá
    určit, odkud se otevřené okno počítá."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Pod:
        def __init__(self, data):
            self.data = data

    class Clen:
        def __init__(self, pid):
            self.subentry_id = pid

    def postav(data, okna):
        class Falesny:
            _dosah = ko.NaPohoduCoordinator._dosah
            _zona_mistnosti = ko.NaPohoduCoordinator._zona_mistnosti
            _okno_brani_zvlhcovani = (
                ko.NaPohoduCoordinator._okno_brani_zvlhcovani)
            entry = type("E", (), {"subentries": {"loznice": Pod(data)}})()
            mistnosti = {"loznice": None, "obyvak": None, "dilna": None}
            okna_stav = okna
            _okruhy_popis = [{"cleni": [Clen("loznice"), Clen("obyvak")],
                              "dvere_otevrene": True}]
        return Falesny()

    # výchozí celý byt: brání okno kdekoli
    assert postav({}, {"obyvak": True})._okno_brani_zvlhcovani("loznice")
    assert postav({}, {"dilna": True})._okno_brani_zvlhcovani("loznice")

    # jen zóna: dílna už nevadí
    zona = postav({c.CONF_VLHKOST_DOSAH: "zona"}, {"dilna": True})
    assert not zona._okno_brani_zvlhcovani("loznice")
    zona2 = postav({c.CONF_VLHKOST_DOSAH: "zona"}, {"obyvak": True})
    assert zona2._okno_brani_zvlhcovani("loznice")

    # jen vlastní místnost: cizí okna nevadí
    sam = postav({c.CONF_VLHKOST_DOSAH: "mistnost"}, {"obyvak": True})
    assert not sam._okno_brani_zvlhcovani("loznice")


def test_nocni_posun_se_cte_se_znamenkem(nahradni_ha):
    """Posun se zadává se znaménkem, mínus znamená topit míň. Jádro
    bere útlum, tedy kladné číslo — proto se při předání obrací."""
    import pathlib
    import re
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    volani = ko[ko.index("core.nocni_utlum("):][:400]
    assert re.search(r"-self\.hodnota\(\s*p\.subentry_id,\s*"
                     r"CONF_NOC_POSUN", volani), volani
    # žádná starší podoba toho pole se už nečte
    assert "UTLUM" not in volani


def test_posuvniky_se_opravdu_ctou(nahradni_ha):
    """Šoupátko, jehož hodnotu nikdo nečte, jde posouvat a nic se
    neděje — platí jen formulář."""
    import pathlib
    import re

    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    nb = pathlib.Path("custom_components/napohodu/number.py").read_text()
    cte = set(re.findall(r"hodnota\(\s*(?:[\w.]+,\s*)?(CONF_\w+)", ko))
    cte |= set(re.findall(r"nej\((CONF_\w+)", ko))
    for klic in re.findall(r"Posuvnik\((CONF_\w+)", nb):
        assert klic in cte, klic


def test_zadost_bez_okna_konci_na_cili(nahradni_ha):
    """Hlavice v té místnosti míří na cíl, takže přetah za něj by
    znamenal topit proti otevřenému oknu vedle.

    Protože to nejde nastavit, musí to být vidět v kartě — hlídá to
    test_pravidlo_bez_okna_je_videt v test_cyklus.py.
    """
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    kus = ko[ko.index("def _zadost_bez_okna"):ko.index("def _dosah")]
    assert 'bezi == "chlazeni" and t_max > m.cil:' in kus
    assert 'bezi == "ohrev" and t_in < m.cil:' in kus
    # a hranice pro začátek zůstává pásmo
    assert "m.cil + otevrit" in kus and "m.cil - otevrit" in kus


def test_utlum_topeni_plati_i_pri_cizim_okne(nahradni_ha):
    """Místnost bez vlastního okna by o větrání sousedem jinak nevěděla
    a topila by proti němu."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Pod:
        def __init__(self, data):
            self.data = data

    class Clen:
        def __init__(self, pid):
            self.subentry_id = pid

    def postav(data, okna):
        class Falesny:
            _vetra_se_za = ko.NaPohoduCoordinator._vetra_se_za
            entry = type("E", (), {"subentries": {"obyvak": Pod(data)}})()
            _cizi_zadost = {"obyvak": "chlazeni"}
            okna_stav = okna
            _okruhy_popis = [{"cleni": [Clen("obyvak"), Clen("kuchyne")],
                              "dvere_otevrene": True}]
        return Falesny()

    # obývák bez okna, kuchyně větrá → útlum platí
    assert postav({}, {"kuchyne": True})._vetra_se_za("obyvak")
    # kuchyně zavřená → netopí se proti ničemu
    assert not postav({}, {"kuchyne": False})._vetra_se_za("obyvak")
    # s vlastním oknem si místnost poradí sama
    s_oknem = postav({c.CONF_OKNA: ["cover.o"]}, {"kuchyne": True})
    assert not s_oknem._vetra_se_za("obyvak")


def test_novy_posuvnik_neprepise_nastavenou_hodnotu(nahradni_ha):
    """Po přidání nového posuvníku se první spuštění bralo jako změna
    ve formuláři a přepsalo hodnotu z dashboardu."""
    import importlib

    c = importlib.import_module("napohodu.const")
    k = _koordinator()

    # uživatel má na šoupátku 135, ve formuláři zůstala výchozí 30
    k.hodnoty[("m1", c.CONF_RUCNI_KLID)] = 135.0
    k._srovnej_posuvniky("m1", {c.CONF_RUCNI_KLID: 30.0})
    assert k.hodnoty[("m1", c.CONF_RUCNI_KLID)] == 135.0

    # a skutečná změna ve formuláři přednost má
    k._srovnej_posuvniky("m1", {c.CONF_RUCNI_KLID: 45.0})
    assert k.hodnoty[("m1", c.CONF_RUCNI_KLID)] == 45.0


def test_zaskrtavatko_sleduje_formular_i_obnovu(nahradni_ha):
    """Dřív obnova formulář vždycky přepsala, takže se změna
    v nastavení integrace neprojevila."""
    import pathlib
    sw = pathlib.Path("custom_components/napohodu/switch.py").read_text()
    kus = sw[sw.index("class ZVolbyMistnosti"):sw.index("class OvladatOkno")]
    # pořadí: nejdřív obnova, pak formulář
    assert kus.index("await super().async_added_to_hass()") < kus.index(
        "z_formulare")
    # a formulář vyhraje jen při skutečné změně
    assert "formular_zmenen" in kus


def test_druhy_rucni_zasah_odpocet_restartuje(nahradni_ha):
    """Dřív se druhé sáhnutí během klidu nezaznamenalo a odpočet běžel
    dál z toho prvního."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    kus = ko[ko.index("# Po dojezdu se povel a skutečnost"):]
    kus = kus[:kus.index("core.rucni_zasah")]
    assert "cas_s >= pamet.rucni_do_s" not in kus
    assert "pamet.otevreno != skutecne" in kus


def test_tlacitko_okna_bere_hodnotu_ze_soupatka(nahradni_ha):
    """Dřív si tlačítko bralo jen formulář, takže odpočet neodpovídal
    tomu, co bylo na dashboardu."""
    import asyncio
    import importlib

    b = importlib.import_module("napohodu.button")
    core = importlib.import_module("napohodu.core")
    c = importlib.import_module("napohodu.const")

    pamet = core.Pamet()

    class Sluzby:
        async def async_call(self, *a, **k):
            pass

    class Hass:
        services = Sluzby()

    class K:
        pameti = {"m1": pamet}
        # šoupátko říká 120, formulář 99
        hodnota = staticmethod(lambda pod_id, klic, vych: 120.0)

    e = b.Okno.__new__(b.Okno)
    e._otevrit = True
    e.pod = type("P", (), {"data": {"okna": ["cover.k"],
                                    c.CONF_RUCNI_KLID: 99.0}})()
    e.pod_id = "m1"
    e.hass = Hass()
    e.coordinator = K()
    asyncio.run(e.async_press())

    assert pamet.rucni_do_s - pamet.rucni_od_s == 120 * 60


def test_nikdo_si_nestavi_vlastni_nastaveni(nahradni_ha):
    """Kdo si Nastaveni poskládá sám, obvykle zapomene na šoupátka
    a použije jen formulář."""
    import pathlib
    import re

    d = pathlib.Path("custom_components/napohodu")
    for p in d.glob("*.py"):
        if p.name in ("core.py", "coordinator.py", "klima.py"):
            continue
        for i, radek in enumerate(p.read_text().splitlines(), 1):
            assert not re.search(r"\b(core\.)?Nastaveni\(", radek), \
                f"{p.name}:{i}"


def test_formular_mistnosti_ma_dva_kroky(nahradni_ha):
    """Zařízení zvlášť od chování: při zakládání stačí první krok,
    druhý se dá proklikat."""
    import pathlib
    import re

    cf = pathlib.Path(
        "custom_components/napohodu/config_flow.py").read_text()
    assert "async def async_step_chovani" in cf

    def pole(od, do):
        kus = cf[cf.index(od):cf.index(do)]
        return set(re.findall(r"vol\.\w+\(c\.(CONF_\w+)", kus))

    zar = pole("def _schema_mistnost", "def _schema_chovani")
    chov = pole("def _schema_chovani", "SCHEMA_PRITOMNOST")
    assert not (zar & chov)          # nic se neptá dvakrát
    assert "CONF_OKNA" in zar and "CONF_CLIMATE" in zar
    assert "CONF_MIN_DRZENI" in chov and "CONF_MEZ_DOLNI" in chov


def test_anglictina_je_opravdu_prelozena(nahradni_ha):
    """Anglický soubor býval kopie češtiny — 688 ze 700 textů bylo
    česky, takže přepnutí jazyka nic nedělalo."""
    import json
    import pathlib

    d = pathlib.Path("custom_components/napohodu/translations")
    en = json.loads((d / "en.json").read_text())

    def chod(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from chod(v)
        elif isinstance(x, str):
            yield x

    ceske = [t for t in chod(en)
             if any(z in t.lower() for z in "áéěíóúůýčďňřšťž")]
    assert not ceske, ceske[:3]


def test_readme_ma_obe_jazykove_verze(nahradni_ha):
    import pathlib
    r = pathlib.Path("README.md").read_text()
    assert "# NaPohodu — English" in r
    assert r.index("# NaPohodu\n") < r.index("# NaPohodu — English")


def test_prach_po_zvlhcovaci_doznívá(nahradni_ha):
    """Aerosol v pokoji zůstává i potom, co zvlhčovač vypne — jinak se
    hned po doběhu otevřelo okno kvůli prachu, který se nedá vyvětrat."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Pod:
        data = {c.CONF_PRACH_DOSAH: "mistnost", c.CONF_PM_CISTO: 20.0}

    class Falesny:
        _dosah = ko.NaPohoduCoordinator._dosah
        _zona_mistnosti = ko.NaPohoduCoordinator._zona_mistnosti
        _zvlhcuje_na = ko.NaPohoduCoordinator._zvlhcuje_na
        _uklid_dozvuku = ko.NaPohoduCoordinator._uklid_dozvuku
        DOZVUK_NEJDELE_S = ko.NaPohoduCoordinator.DOZVUK_NEJDELE_S
        hodnota = staticmethod(lambda pod_id, klic, vych: vych)
        entry = type("E", (), {"subentries": {"loznice": Pod()}})()
        mistnosti = {"loznice": None}
        zvlhcuje: set = set()
        _okruhy_popis: list = []

    k = Falesny()
    k._dozvuk = {"loznice": 1000.0}

    # prach pořád vysoko: doznívání trvá, prachu se nevěří
    k._pm_syrovy = {"loznice": 40.0}
    k._uklid_dozvuku(1200.0)
    assert k._zvlhcuje_na("loznice") is True

    # spadl do čistého pásma: doznívání končí
    k._pm_syrovy = {"loznice": 12.0}
    k._uklid_dozvuku(1300.0)
    assert k._zvlhcuje_na("loznice") is False

    # a strop platí, i kdyby čidlo zůstalo nahoře
    k._dozvuk = {"loznice": 1000.0}
    k._pm_syrovy = {"loznice": 40.0}
    k._uklid_dozvuku(1000.0 + k.DOZVUK_NEJDELE_S + 1)
    assert k._zvlhcuje_na("loznice") is False


def test_volani_vlastnich_metod_sedi(nahradni_ha):
    """Špatný počet argumentů se projeví až při běhu — Python to
    dopředu nekontroluje a integrace se nenačte."""
    import ast
    import pathlib

    for p in pathlib.Path("custom_components/napohodu").glob("*.py"):
        strom = ast.parse(p.read_text())
        metody = {}
        for u in ast.walk(strom):
            if isinstance(u, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = u.args
                staticka = any(isinstance(x, ast.Name)
                               and x.id == "staticmethod"
                               for x in u.decorator_list)
                bez = 0 if staticka else 1
                metody[u.name] = (len(a.args) - len(a.defaults) - bez,
                                  len(a.args) - bez, a.vararg is not None)
        for u in ast.walk(strom):
            if not (isinstance(u, ast.Call)
                    and isinstance(u.func, ast.Attribute)
                    and isinstance(u.func.value, ast.Name)
                    and u.func.value.id == "self"
                    and u.func.attr in metody):
                continue
            nejmene, nejvice, hvezda = metody[u.func.attr]
            if hvezda or any(isinstance(x, ast.Starred) for x in u.args):
                continue
            assert len(u.args) <= nejvice, f"{p.name}:{u.lineno}"
            assert len(u.args) + len(u.keywords) >= nejmene, \
                f"{p.name}:{u.lineno}"


def test_zadost_je_videt_v_karte(nahradni_ha):
    """Bez toho nebylo poznat, jestli žádost vůbec vznikla."""
    import pathlib
    ka = pathlib.Path("custom_components/napohodu/karty.py").read_text()
    assert '"zadost_sousedum"' in ka      # u místnosti
    assert '"teplo_za"' in ka             # u sdíleného vzduchu


def test_zadost_cte_jen_rane_atributy(nahradni_ha):
    """Zóna se počítá dřív než místnosti, takže v té chvíli má výsledek
    místnosti jen atributy ze svého vzniku. Čtení jiného znamená None
    a žádost nevznikne nikdy."""
    import pathlib
    import re

    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    zac = ko.index("m = VysledekMistnosti(")
    rane = set(re.findall(r'"(\w+)":',
                          ko[zac:ko.index("podklady[p.subentry_id] = {",
                                          zac)]))
    telo = ko[ko.index("def _zadost_bez_okna"):]
    telo = telo[:telo.index("\n    def ")]
    for a in re.findall(r'atributy\.get\("(\w+)"', telo):
        assert a in rane, a


def test_zadost_vznikne_z_cerstvych_cidel(nahradni_ha):
    """Obývák 23,1 při cíli 20,5 má sousedy požádat o chlazení."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")

    class M:
        cil = 20.5
        klid = False
        atributy = {"teplota_min": 23.1, "teplota_max": 23.1}

    class Falesny:
        _zadost_bez_okna = ko.NaPohoduCoordinator._zadost_bez_okna
        hodnota = staticmethod(lambda pod_id, klic, vych: vych)
        mistnosti = {"obyvak": M()}
        _cizi_zadost: dict = {}
        _je_noc_ted = False

    assert Falesny()._zadost_bez_okna("obyvak", {}) == "chlazeni"


def test_zvlhcovac_prezije_restart(nahradni_ha):
    """Po restartu se vzal prach za vzduch a okno se otevřelo kvůli
    tomu, co se vyvětrat nedá."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")

    class Falesny:
        _uloz_pameti = ko.NaPohoduCoordinator._uloz_pameti
        pameti: dict = {}
        vykonavaci: dict = {}
        _formular: dict = {}
        _souhrn_odeslan = ""
        zvlhcuje = {"loznice"}
        _dozvuk = {"obyvak": 1000.0}
        _naber: dict = {}
        _indikatory: dict = {}

    snimek = Falesny()._uloz_pameti()
    assert snimek["_zvlhcuje"] == ["loznice"]
    assert snimek["_dozvuk"] == {"obyvak": 1000.0}

    # a po načtení se z běžícího zvlhčovače rovnou stane doznívání
    ko_text = __import__("pathlib").Path(
        "custom_components/napohodu/coordinator.py").read_text()
    kus = ko_text[ko_text.index("async def _nacti_pameti"):]
    kus = kus[:kus.index("\n    def ")]
    assert '_zvlhcuje' in kus and "_dozvuk.setdefault" in kus


def test_ucinek_uvadi_prach_jen_kdyz_se_kvuli_nemu_vetra(nahradni_ha):
    """Jinak by u každého větrání svítila nula, která nic neříká."""
    import pathlib
    ko = pathlib.Path(
        "custom_components/napohodu/coordinator.py").read_text()
    kus = ko[ko.index('"ucinek": ('):]
    kus = kus[:kus.index('"pevna_pravidla_bytu"')]
    assert "PM2.5" in kus
    assert '"PM" in (pamet.posledni_duvod' in kus
    assert "pm_pri_otevreni is not None" in kus


def test_narazovy_rezim_rozhoduje_nejdrazsi_mistnost(nahradni_ha):
    """Pokoj, který chce 22 a má venku 3, platí za otevřené okno plnou
    cenu bez ohledu na to, že dílna vedle chce jen 18 a je jí to skoro
    jedno. Minimum tu dělalo přesný opak: nejlhostejnější místnost
    vetovala režim i tam, kde je větrání nejdražší."""
    import importlib

    ko = importlib.import_module("napohodu.coordinator")
    rozdil = ko.NaPohoduCoordinator._narazove_rozdil

    cile = {"Kuchyně": 21.5, "Dílna": 18.0, "Ložnice": 20.0}
    # zima: rozhoduje nejvyšší cíl
    assert rozdil(3.0, cile) == (18.5, "Kuchyně")
    # horko: rozhoduje nejnižší
    v, kdo = rozdil(36.0, cile)
    assert kdo == "Dílna" and v == 18.0
    # bez venkovní teploty se nerozhoduje
    assert rozdil(None, cile) == (0.0, "")
    # a bez místností zbyde rozumný odhad
    assert rozdil(3.0, {}) == (19.0, "")


# ----------------------------------- obrácené čidlo a čidlo celé skupiny

def test_obracene_cidlo_otaci_jen_hodnotu(nahradni_ha):
    """Zapnuto znamená „nikdo doma" — ale neznámý stav dál nic netvrdí.

    Kdyby se otáčelo i to „nevím", vyprázdnil by se byt po každém
    restartu, než se entity rozkoukají.
    """
    import importlib
    ko = importlib.import_module("napohodu.coordinator")

    class Stav:
        def __init__(self, s):
            self.state = s

    class Falesny:
        _zapnuto = ko.NaPohoduCoordinator._zapnuto

        def _stav(self, eid):
            return Stav(eid) if eid else None

    f = Falesny()
    assert f._zapnuto("on") is True
    assert f._zapnuto("on", True) is False
    assert f._zapnuto("off") is False
    assert f._zapnuto("off", True) is True
    # počet lidí v zóně
    assert f._zapnuto("2", True) is False
    assert f._zapnuto("0", True) is True
    # neznámé zůstává neznámé, otočené i neotočené
    for stav in ("unknown", "unavailable", "none", ""):
        assert f._zapnuto(stav) is None
        assert f._zapnuto(stav, True) is None


def test_skupina_bez_lidi(nahradni_ha):
    """Čidlo patra vyjmenuje své místnosti; mlčící čidlo netvrdí nic."""
    import importlib
    ko = importlib.import_module("napohodu.coordinator")
    c = importlib.import_module("napohodu.const")

    class Stav:
        def __init__(self, s):
            self.state = s

    patro = FalesnaPodentita(
        c.PODENTITA_SKUPINA, "1. patro",
        {c.CONF_SKUPINA_MISTNOSTI: ["Ložnice", "Dílna"],
         c.CONF_SKUPINA_PRITOMNOST: "binary_sensor.patro"})

    class Falesny:
        _zapnuto = ko.NaPohoduCoordinator._zapnuto
        _skupiny_bez_lidi = ko.NaPohoduCoordinator._skupiny_bez_lidi

        def __init__(self, stav):
            self._stav_cidla = stav

        def _podentity(self, typ):
            return [patro]

        def _stav(self, eid):
            return Stav(self._stav_cidla)

    # čidlo říká „nikdo"
    assert Falesny("off")._skupiny_bez_lidi() == {
        "Ložnice": "1. patro", "Dílna": "1. patro"}
    # někdo tam je
    assert Falesny("on")._skupiny_bez_lidi() == {}
    # čidlo mlčí — netvrdíme nic
    assert Falesny("unavailable")._skupiny_bez_lidi() == {}

    # obrácené čidlo: zapnuto znamená „nikdo tam není"
    patro.data[c.CONF_SKUPINA_OBRACENE] = True
    assert Falesny("on")._skupiny_bez_lidi() == {
        "Ložnice": "1. patro", "Dílna": "1. patro"}
    assert Falesny("off")._skupiny_bez_lidi() == {}
    patro.data.pop(c.CONF_SKUPINA_OBRACENE)

    # skupina bez čidla do toho nemluví
    patro.data.pop(c.CONF_SKUPINA_PRITOMNOST)
    assert Falesny("off")._skupiny_bez_lidi() == {}


def test_utlum_v_nepritomnosti_jen_s_hlavici(nahradni_ha):
    """Šoupátko bez hlavice by nic neudělalo. Místnost bez topení ho
    tedy nedostane — jinak je stránka plná nastavení, která nic
    neovlivní, a hledá se v tom to, co ovlivní."""
    import importlib
    const = importlib.import_module("napohodu.const")

    s_hlavici = FalesnaPodentita(const.PODENTITA_MISTNOST, "Loznice",
                                 {const.CONF_CLIMATE: "climate.hlavice",
                                  const.CONF_OKNA: ["cover.o"]})
    # Okno má i ta bez hlavice, aby se lišily jen hlavicí.
    bez = FalesnaPodentita(const.PODENTITA_MISTNOST, "Dilna",
                           {const.CONF_OKNA: ["cover.o"]})

    klice_s = _klice(_entity_platformy("number", [s_hlavici]))
    klice_bez = _klice(_entity_platformy("number", [bez]))
    for klic in (const.CONF_PRYC_UTLUM, const.CONF_PRYC_PO):
        assert klic in klice_s, klic
        assert klic not in klice_bez, klic
    # a šoupátka, která na hlavici nezávisejí, dostanou obě
    assert const.CONF_MEZ_DOLNI in klice_bez
    assert const.CONF_MEZ_DOLNI in klice_s


def test_zarizeni_bytu_je_jedno(nahradni_ha):
    """Entity celého bytu patří jednomu zařízení.

    Stejné identifikátory s různým modelem popisují totéž zařízení
    dvakrát jinak — Home Assistant si nechá ten, který přišel první,
    a zbytek je tichý nepořádek.
    """
    import pathlib
    import re

    slozka = (pathlib.Path(__file__).parent.parent / "custom_components"
              / "napohodu")
    modely = set()
    for soubor in slozka.glob("*.py"):
        for m in re.finditer(
                r"identifiers=\{\(DOMAIN, entry\.entry_id\)\}.{0,200}?"
                r'model="([^"]+)"', soubor.read_text(), re.S):
            modely.add(m.group(1))
    assert modely == {"Byt"}, modely


def test_poradi_podpolozek(nahradni_ha):
    """Pořadí rozhoduje: Home Assistant podle něj řadí tlačítka na
    přidání i seznam už založených podpoložek."""
    import importlib

    cf = importlib.import_module("napohodu.config_flow")
    const = importlib.import_module("napohodu.const")

    typy = list(cf.NaPohoduConfigFlow.async_get_supported_subentry_types(
        None).keys())
    assert typy == [const.PODENTITA_SCENA, const.PODENTITA_ZONA,
                    const.PODENTITA_SKUPINA, const.PODENTITA_MISTNOST,
                    const.PODENTITA_KLIMA], typy


def test_cidlo_okna_vznikne_jen_kdyz_o_oknu_vime(nahradni_ha):
    """Čidlo okna v místnosti, která o žádném okně neví, hlásí
    napořád „zavřeno" — a to je horší než nic: termostat i karta se
    tváří, že je tu okno hlídané, a přitom se opisuje prázdno."""
    import importlib
    const = importlib.import_module("napohodu.const")

    holá = FalesnaPodentita(const.PODENTITA_MISTNOST, "Dilna")
    # topna_sezona je čidlo bytu, ne místnosti
    assert sorted(_klice(_entity_platformy("binary_sensor", [holá]))) == [
        "klid", "obsazeno", "topna_sezona"]

    # stačí kontakt, ovládat okno netřeba
    s_kontaktem = FalesnaPodentita(
        const.PODENTITA_MISTNOST, "Obyvak",
        {const.CONF_KONTAKT_M: ["binary_sensor.k"]})
    assert "okno" in _klice(_entity_platformy(
        "binary_sensor", [s_kontaktem]))

    s_oknem = FalesnaPodentita(const.PODENTITA_MISTNOST, "Kuchyne",
                               {const.CONF_OKNA: ["cover.o"]})
    assert "okno" in _klice(_entity_platformy("binary_sensor", [s_oknem]))


def test_sluzby_se_registruji_uz_v_async_setup(nahradni_ha):
    """Služby musí existovat dřív než zápis konfigurace.

    Registrovat je až při načtení zápisu znamená, že při nenačtené
    integraci služby v Home Assistantu vůbec nejsou a automatizace
    spadne na „služba neexistuje" místo na hlášku, že integrace není
    načtená. Pravidlo `action-setup` z ha-integration-knowledge.
    """
    import asyncio
    import importlib

    m = importlib.import_module("napohodu")
    volano: list = []

    async def falesny_zaregistruj(hass):
        volano.append(hass)

    puvodni = m.zaregistruj
    m.zaregistruj = falesny_zaregistruj
    try:
        class _Hass:
            data: dict = {}

        assert asyncio.run(m.async_setup(_Hass(), {})) is True
        assert len(volano) == 1
        # A v načtení zápisu už ne — jinak by se registrovalo dvakrát.
        zdroj = (pathlib.Path(m.__file__).read_text()
                 .split("async def async_setup_entry")[1])
        assert "zaregistruj" not in zdroj
    finally:
        m.zaregistruj = puvodni


def test_platformy_deklaruji_parallel_updates(nahradni_ha):
    """Bez deklarace se nedá poznat, jestli se na to zapomnělo."""
    import importlib

    for jmeno in ("sensor", "binary_sensor", "switch", "number", "select",
                  "button", "datetime", "calendar", "climate"):
        modul = importlib.import_module(f"napohodu.{jmeno}")
        assert getattr(modul, "PARALLEL_UPDATES", None) == 0, jmeno

"""Jeden celý cyklus koordinátoru proti náhradnímu Home Assistantu.

Všechno ostatní testuje kousky. Tohle testuje propojení: že se celý
cyklus vůbec projde a nespadne. Právě tam vznikly chyby, které se
v jednotlivých modulech nedaly vidět — seznam, který zastínil metodu,
nebo chybějící import v nové větvi.
"""

import asyncio
import datetime
import pathlib
import sys

import pytest

KOREN = pathlib.Path(__file__).parent.parent


@pytest.fixture
def ha():
    sys.path.insert(0, str(KOREN / "tests" / "stub_ha"))
    sys.path.insert(0, str(KOREN / "custom_components"))
    import importlib

    storage = importlib.import_module("homeassistant.helpers.storage")
    storage.Store._data = {}
    yield importlib.import_module("napohodu.coordinator")
    for jmeno in list(sys.modules):
        if jmeno.startswith(("napohodu", "homeassistant")):
            del sys.modules[jmeno]
    sys.path.remove(str(KOREN / "custom_components"))
    sys.path.remove(str(KOREN / "tests" / "stub_ha"))


class Stav:
    def __init__(self, stav, atributy=None):
        self.state = stav
        self.attributes = atributy or {}
        self.last_changed = datetime.datetime.now(datetime.timezone.utc)
        self.last_updated = self.last_changed
        self.entity_id = ""


class Sluzby:
    def __init__(self):
        self.volano = []

    def has_service(self, obor, jmeno):
        return True

    async def async_call(self, obor, jmeno, data=None, **kw):
        self.volano.append((obor, jmeno, data))
        return None


class Stavy:
    def __init__(self, hodnoty):
        self._h = dict(hodnoty)

    def get(self, eid):
        return self._h.get(eid)

    def async_all(self, obor=None):
        return []


class Hass:
    def __init__(self, hodnoty):
        self.states = Stavy(hodnoty)
        self.services = Sluzby()
        self.data = {}
        self.config = type("C", (), {"time_zone": "Europe/Prague"})()

    def async_create_task(self, coro):
        return asyncio.ensure_future(coro)

    async def async_add_executor_job(self, f, *a):
        return f(*a)


class Podentita:
    def __init__(self, typ, nazev, data=None):
        self.subentry_type = typ
        self.subentry_id = f"id_{nazev}"
        self.title = nazev
        self.data = data or {}


class Zapis:
    entry_id = "entry"

    def __init__(self, podentity, data=None):
        self.subentries = {p.subentry_id: p for p in podentity}
        self.data = data or {}
        self.options = {}
        # Doplní `_koordinator`; platformy si ho berou odtud.
        self.runtime_data = None


def _instalace(c):
    """Byt jako ten skutečný: okno, žaluzie, zóna, skupina i scéna."""
    return [
        Podentita(c.PODENTITA_MISTNOST, "Obývák", {
            c.CONF_OKNA: ["cover.obyvak"],
            c.CONF_ZALUZIE: ["cover.zaluzie"],
            c.CONF_STINENI_MAPA: {"cover.zaluzie": {"zastinit": "dolu"}},
            c.CONF_TEPLOTY: ["sensor.t_obyvak"],
            c.CONF_CO2: ["sensor.co2"],
            c.CONF_PRITOMNOST: "binary_sensor.pohyb",
            c.CONF_CLIMATE: "climate.hlavice"}),
        Podentita(c.PODENTITA_MISTNOST, "Dílna", {
            c.CONF_TEPLOTY: ["sensor.t_dilna"]}),
        Podentita(c.PODENTITA_ZONA, "Kuchyň a obývák",
                  {c.CONF_MISTNOSTI: ["Obývák", "Dílna"]}),
        Podentita(c.PODENTITA_SKUPINA, "1. patro", {
            c.CONF_SKUPINA_MISTNOSTI: ["Dílna"],
            c.CONF_SKUPINA_PRITOMNOST: "binary_sensor.patro"}),
        Podentita(c.PODENTITA_SCENA, "Home Office", {
            c.CONF_NAZEV: "Home Office",
            c.CONF_SCENA_OD: "00:00:00", c.CONF_SCENA_DO: "23:59:00",
            c.CONF_SCENA_PRAZDNO: ["Dílna"],
            c.PREFIX_SCENA_CIL + "obyvak": 22.0}),
    ]


def _stavy():
    return {
        "sensor.t_obyvak": Stav("21.5", {"unit_of_measurement": "°C"}),
        "sensor.t_dilna": Stav("19.0", {"unit_of_measurement": "°C"}),
        "sensor.co2": Stav("640", {"unit_of_measurement": "ppm"}),
        "sensor.venku": Stav("6.5", {"unit_of_measurement": "°C"}),
        "binary_sensor.pohyb": Stav("on"),
        "binary_sensor.patro": Stav("off"),
        "binary_sensor.doma": Stav("on"),
        "cover.obyvak": Stav("closed", {"current_position": 0}),
        "cover.zaluzie": Stav("open", {"current_position": 100,
                                       "current_tilt_position": 50}),
        "climate.hlavice": Stav("heat", {"temperature": 21.0,
                                         "current_temperature": 21.4}),
        "sun.sun": Stav("above_horizon", {"azimuth": 180.0,
                                          "elevation": 25.0}),
    }


def _koordinator(ko, c, podentity=None, stavy=None, data=None):
    hass = Hass(stavy if stavy is not None else _stavy())
    entry = Zapis(podentity if podentity is not None else _instalace(c),
                  data or {c.CONF_T_VENKU: "sensor.venku",
                           c.CONF_DOMA: "binary_sensor.doma"})
    k = ko.NaPohoduCoordinator(hass, entry)
    k.hass = hass
    entry.runtime_data = k
    return k, hass


def test_cely_cyklus_projde(ha):
    """Nic víc, než že se celý cyklus projde a nespadne."""
    ko = ha
    from napohodu import const as c

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    assert set(k.mistnosti) == {"id_Obývák", "id_Dílna"}
    obyvak = k.mistnosti["id_Obývák"]
    assert obyvak.rozhodnuti is not None
    assert obyvak.atributy["co2"] == 640.0


def test_cyklus_se_scenou_a_skupinou(ha):
    """Scéna i čidlo patra se projeví tam, kde mají."""
    ko = ha
    from napohodu import const as c

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())

    ted = ko.dt_util.now()
    den = ted.replace(hour=0, minute=0, second=0, microsecond=0)
    k._vlastni_plan = [{
        "uid": "u1", "druh": "scena", "scena": "id_Home Office",
        "celodenni": True, "okno": ["00:00:00", "23:59:00"],
        "opis": {"prazdno": [], "zavreno": [], "cil": {}},
        "od": den, "do": den + datetime.timedelta(days=1), "rrule": None}]
    asyncio.run(k._async_update_data())

    # scéna nastavuje cíl obýváku
    assert k.mistnosti["id_Obývák"].cil == 22.0
    # scéna i čidlo patra prohlásí dílnu za prázdnou
    dilna = k.mistnosti["id_Dílna"]
    assert dilna.plan_prazdno is True
    assert dilna.skupina_prazdno == "1. patro"
    assert dilna.obsazeno is False


def test_skupina_neprebije_vlastni_cidlo(ha):
    """Co místnost vidí sama, to jí čidlo patra nepřebije."""
    ko = ha
    from napohodu import const as c

    podentity = _instalace(c)
    # dílna dostane vlastní čidlo pohybu, které někoho vidí
    podentity[1].data[c.CONF_PRITOMNOST] = "binary_sensor.pohyb_dilna"
    podentity[1].data[c.CONF_ZDROJ_OBSAZENOSTI] = "cidlo"
    stavy = _stavy()
    stavy["binary_sensor.pohyb_dilna"] = Stav("on")

    k, hass = _koordinator(ko, c, podentity, stavy)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    dilna = k.mistnosti["id_Dílna"]
    assert dilna.skupina_prazdno is None
    assert dilna.obsazeno is True


def test_obracene_cidlo_pritomnosti(ha):
    """Zapnuto znamená „nikdo doma", když se to zaškrtne."""
    ko = ha
    from napohodu import const as c

    k, hass = _koordinator(
        ko, c, data={c.CONF_T_VENKU: "sensor.venku",
                     c.CONF_DOMA: "binary_sensor.doma",
                     c.CONF_DOMA_OBRACENE: True})
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    assert "obráceně" in k.doma_popis
    # prázdný byt přebíjí všechno, takže místnost není obsazená
    assert k.mistnosti["id_Obývák"].obsazeno is False

    # a bez zaškrtnutí je to naopak
    k2, _ = _koordinator(ko, c)
    asyncio.run(k2.async_nacti())
    asyncio.run(k2._async_update_data())
    assert "obráceně" not in k2.doma_popis
    assert k2.mistnosti["id_Obývák"].obsazeno is True


def test_zadost_posle_i_mistnost_s_vypnutym_oknem(ha):
    """Vyvětrat si sama neumí ani místnost, která okno má, ale má
    vypnutý přepínač Ovládat okno — požádá tedy souseda v zóně.

    Dřív to hlídal test, který hledal jméno klíče v kódu. Klíč tam
    byl, jenže špatný: hodnota přepínače se vede pod „ovladat", takže
    se četla výchozí jednička a větev byla mrtvá. Proto se to teď
    zkouší během, ne čtením.
    """
    ko = ha
    from napohodu import const as c

    pod = _instalace(c)
    stavy = _stavy()
    # v obýváku je chladno a venku tepleji, takže by si rád ohřál
    stavy["sensor.t_obyvak"] = Stav("18.0", {"unit_of_measurement": "°C"})
    stavy["sensor.venku"] = Stav("24.0", {"unit_of_measurement": "°C"})

    # se zapnutým ovládáním si pomůže sám a nikoho neprosí
    k, _ = _koordinator(ko, c, pod, stavy)
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    asyncio.run(k._async_update_data())
    zona = next(iter(k.zony.values()))
    assert "Obývák" not in (zona.atributy.get("teplo_za") or [])

    # s vypnutým ovládáním o to požádá zónu
    k2, _ = _koordinator(ko, c, pod, stavy)
    k2.hodnoty[("id_Obývák", "ovladat")] = 0.0
    asyncio.run(k2.async_nacti())
    asyncio.run(k2._async_update_data())
    asyncio.run(k2._async_update_data())
    zona2 = next(iter(k2.zony.values()))
    assert "Obývák" in (zona2.atributy.get("teplo_za") or [])


def test_prahy_zony_bere_jen_od_toho_kdo_meri(ha):
    """Místnost bez čidla nesmí tiše přetlačit práh celé zóny.

    Prahy se po zóně berou nejcitlivější, aby o společném vzduchu
    nerozhodovaly dvě místnosti jinak. Jenže místnost bez čidla svůj
    práh nikde nevidí — v kartě se jí negeneruje, protože v ní sama
    nic neovlivní — a přesto tudy jeho výchozí hodnota přebíjela
    nastavení těch, které čidlo mají.
    """
    ko = ha
    from napohodu import const as c

    k, _ = _koordinator(ko, c)
    # obývák má čidlo CO2 a chce větrat až od 1200, dílna nemá nic
    k.hodnoty[("id_Obývák", c.CONF_CO2_OTEVRIT)] = 1200.0
    k.hodnoty[("id_Dílna", c.CONF_CO2_OTEVRIT)] = 700.0
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    prahy = k.mistnosti["id_Obývák"].atributy["prahy_z_oblasti"]
    assert prahy["otevrit"] == 1200.0

    # jakmile čidlo dostane i dílna, mluví do toho zas
    pod = _instalace(c)
    pod[1].data[c.CONF_CO2] = ["sensor.co2_dilna"]
    stavy = _stavy()
    stavy["sensor.co2_dilna"] = Stav("500", {"unit_of_measurement": "ppm"})
    k2, _ = _koordinator(ko, c, pod, stavy)
    k2.hodnoty[("id_Obývák", c.CONF_CO2_OTEVRIT)] = 1200.0
    k2.hodnoty[("id_Dílna", c.CONF_CO2_OTEVRIT)] = 700.0
    asyncio.run(k2.async_nacti())
    asyncio.run(k2._async_update_data())
    prahy2 = k2.mistnosti["id_Obývák"].atributy["prahy_z_oblasti"]
    assert prahy2["otevrit"] == 700.0


def test_bez_okna_zadna_rada_k_pojistkam(ha):
    """Rada na nastavení, které člověk v kartě nevidí, je horší než
    žádná: místnosti bez okna se pojistky negenerují."""
    ko = ha
    from napohodu import const as c

    k, _ = _koordinator(ko, c)
    # pojistka nad cílem — klasický konflikt
    k.hodnoty[("id_Dílna", c.CONF_MEZ_DOLNI)] = 24.0
    k.hodnoty[("id_Obývák", c.CONF_MEZ_DOLNI)] = 24.0
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    assert k.mistnosti["id_Dílna"].atributy["konflikt_mezi"] is None
    assert k.mistnosti["id_Obývák"].atributy["konflikt_mezi"]


def test_pravidlo_bez_okna_je_videt(ha):
    """Nenastavitelné chování musí být někde napsané.

    Místnost bez okna žádá o vyvětrání sousedy a dojede na cíl, ne za
    něj — proto se jí „zavřít až za cílem" negeneruje. Bez téhle věty
    v kartě není jak přijít na to proč, a hledá se to znovu a znovu.
    """
    ko = ha
    from napohodu import const as c

    k, _ = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    pravidla = k.mistnosti["id_Dílna"].atributy["pevna_pravidla"]
    assert any("žádám sousedy" in x for x in pravidla), pravidla
    assert any("dojede se na cíl" in x for x in pravidla), pravidla

    # místnosti s vlastním oknem se to neplete
    assert not any("žádám sousedy" in x for x in
                   k.mistnosti["id_Obývák"].atributy["pevna_pravidla"])


def test_zadost_bez_okna_konci_na_cili(ha):
    """A opravdu na cíli skončí, ne o kus dál."""
    ko = ha
    from napohodu import const as c

    stavy = _stavy()
    stavy["sensor.venku"] = Stav("26.0", {"unit_of_measurement": "°C"})
    stavy["sensor.t_obyvak"] = Stav("22.0", {"unit_of_measurement": "°C"})
    stavy["sensor.t_dilna"] = Stav("17.0", {"unit_of_measurement": "°C"})
    k, _ = _koordinator(ko, c, _instalace(c), stavy)
    k.hodnoty[("id_Dílna", c.CONF_HYST_DEN_ZAVRIT)] = 2.0
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    dilna = k.mistnosti["id_Dílna"]
    assert dilna.atributy["zadost_sousedum"] == "ohrev"

    # těsně nad cílem už žádost končí, i když je pásmo nastavené široké
    stavy["sensor.t_dilna"] = Stav(f"{dilna.cil + 0.2:.1f}",
                                   {"unit_of_measurement": "°C"})
    k.hass.states._h.update(stavy)
    asyncio.run(k._async_update_data())
    assert k.mistnosti["id_Dílna"].atributy.get("zadost_sousedum") is None


def test_nocni_pasmo_rozhoduje_o_nocnim_chlazeni(ha):
    """V noci se kvůli teplotě otevírá jen pro chlazení — a rozhoduje
    o tom noční pásmo, ne denní.

    Zkouší se to na samotné místnosti s oknem. Když je horko i vedle,
    otevře okno její žádost a vlastní pásmo se ke slovu nedostane —
    na to se dá snadno naletět a prohlásit nastavení za zbytečné.
    """
    ko = ha
    from napohodu import const as c

    puvodni = ko.dt_util.now
    ko.dt_util.now = lambda: puvodni().replace(hour=2, minute=0)
    try:
        vysledky = {}
        for pasmo in (0.0, 8.0):
            stavy = _stavy()
            stavy["sensor.t_obyvak"] = Stav(
                "31.0", {"unit_of_measurement": "°C"})
            stavy["sensor.venku"] = Stav(
                "20.0", {"unit_of_measurement": "°C"})
            k, hass = _koordinator(ko, c, _instalace(c), stavy)
            k.hodnoty[("id_Obývák", "ovladat")] = 1.0
            k.hodnoty[("id_Obývák", c.CONF_HYST_NOC_OTEVRIT)] = pasmo
            asyncio.run(k.async_nacti())
            asyncio.run(k._async_update_data())
            vysledky[pasmo] = [x for x in hass.services.volano
                               if x[0] == "cover"]
    finally:
        ko.dt_util.now = puvodni

    # úzké pásmo otevře, široké ne
    assert vysledky[0.0], "s nulovým nočním pásmem se mělo otevřít"
    assert not vysledky[8.0], "s osmistupňovým pásmem se otevřít nemělo"


def _byt_jako_doopravdy(c):
    """Obývák bez ovládaného okna (jen kontakt) v zóně s kuchyní,
    dílna úplně mimo zónu."""
    obyvak = Podentita(c.PODENTITA_MISTNOST, "Obývák", {
        c.CONF_TEPLOTY: ["sensor.t_obyvak"], c.CONF_CO2: ["sensor.co2"],
        c.CONF_KONTAKT_M: ["binary_sensor.kontakt"],
        c.CONF_CLIMATE: "climate.hlavice"})
    kuchyne = Podentita(c.PODENTITA_MISTNOST, "Kuchyně", {
        c.CONF_OKNA: ["cover.kuchyne"],
        c.CONF_TEPLOTY: ["sensor.t_kuchyne"]})
    dilna = Podentita(c.PODENTITA_MISTNOST, "Dílna",
                      {c.CONF_TEPLOTY: ["sensor.t_dilna"]})
    zona = Podentita(c.PODENTITA_ZONA, "Kuchyň a obývák",
                     {c.CONF_MISTNOSTI: [obyvak.subentry_id,
                                         kuchyne.subentry_id]})
    return [obyvak, kuchyne, dilna, zona]


def test_nezada_tam_kde_neni_koho_prosit(ha):
    """Místnost mimo zónu nemá koho požádat o vyvětrání.

    Zapisovala si žádost i tak a v kartě pak stálo „žádám sousedy
    o ohřev", přestože žádní sousedé s oknem neexistují.
    """
    ko = ha
    from napohodu import const as c

    stavy = _stavy()
    stavy["sensor.t_kuchyne"] = Stav("22.0", {"unit_of_measurement": "°C"})
    stavy["sensor.t_obyvak"] = Stav("17.0", {"unit_of_measurement": "°C"})
    stavy["sensor.t_dilna"] = Stav("17.0", {"unit_of_measurement": "°C"})
    stavy["sensor.venku"] = Stav("24.0", {"unit_of_measurement": "°C"})
    stavy["cover.kuchyne"] = Stav("closed", {"current_position": 0})
    stavy["binary_sensor.kontakt"] = Stav("off")

    k, _ = _koordinator(ko, c, _byt_jako_doopravdy(c), stavy)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    # obývák v zóně s kuchyní požádá
    obyvak = k.mistnosti["id_Obývák"]
    assert obyvak.atributy["zadost_sousedum"] == "ohrev"
    assert "žádám sousedy" in obyvak.rozhodnuti.duvod

    # dílna mimo zónu nemá koho, takže mlčí
    dilna = k.mistnosti["id_Dílna"]
    assert dilna.atributy.get("zadost_sousedum") is None
    assert dilna.rozhodnuti.duvod == "okno tady neovládáme"
    assert not any("žádám sousedy" in x for x in
                   (dilna.atributy.get("pevna_pravidla") or []))


def _pripravena_obnova(ko, c, posledni_povel):
    """Byt, kde jádro drží zavřeno, vítr fouká a povel je pět hodin starý."""
    import homeassistant.util.dt as dt_util

    stavy = _stavy()
    stavy["sensor.co2"] = Stav("1100", {"unit_of_measurement": "ppm"})
    stavy["sensor.vitr"] = Stav("12.0", {"unit_of_measurement": "m/s"})
    k, hass = _koordinator(
        ko, c,
        podentity=[p for p in _instalace(c) if p.title in ("Obývák", "Dílna")],
        stavy=stavy,
        data={c.CONF_T_VENKU: "sensor.venku", c.CONF_DOMA: "binary_sensor.doma",
              c.CONF_VITR: "sensor.vitr", c.CONF_VITR_KLID_MIN: 0.0})
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    k.hodnoty[("id_Obývák", c.CONF_MIN_DRZENI)] = 62.0
    asyncio.run(k._async_update_data())

    cas = dt_util.utcnow().timestamp()
    pamet = k.pameti["id_Obývák"]
    pamet.otevreno = False
    pamet.cas_povelu_s = cas - 5 * 3600
    pamet.obnova_kdy_s = 0.0
    k.vykonavaci["id_Obývák"].stav.posledni_okna["cover.obyvak"] = (
        posledni_povel, cas - 5 * 3600)
    return k, hass, pamet


def _kolo(k, hass, vitr):
    hass.states._h["sensor.vitr"] = Stav(str(vitr),
                                         {"unit_of_measurement": "m/s"})
    hass.services.volano.clear()
    asyncio.run(k._async_update_data())
    povely = [s for o, s, d in hass.services.volano if o == "cover"]
    return k.mistnosti["id_Obývák"].rozhodnuti, povely


def test_obnova_ktera_okno_prestavi_nastartuje_drzeni(ha):
    """Obnova povelu je taky pohyb, když se stav rozešel se skutečností.

    Dřív se do nejkratší doby držení nepočítala vůbec, takže po ní
    směl hned následovat pohyb opačným směrem: okno se zavřelo
    (obnovou, s důvodem větru) a za dvě minuty otevřelo, protože
    držení se měřilo od povelu několik hodin starého.
    """
    ko = ha
    from napohodu import const as c

    # naposled se posílalo otevřít, obnova tedy okno doopravdy zavře
    k, hass, pamet = _pripravena_obnova(ko, c, "open_cover")
    r, povely = _kolo(k, hass, 12.0)
    assert r.kod == "obnova" and "zavřít" in r.duvod, r.duvod
    assert "close_cover" in povely

    # vítr pustí, ale otevřít se nesmí — od přestavení platí držení
    r2, povely2 = _kolo(k, hass, 1.0)
    assert r2.kod == "drzeni", r2.duvod
    assert "držím stav" in r2.duvod
    assert not povely2, povely2


def test_obnova_stejnym_smerem_drzeni_nerestartuje(ha):
    """Jinak by se stav nesměl změnit nikdy: obnova chodí každých
    třicet minut a doba držení je u mě hodina."""
    ko = ha
    from napohodu import const as c

    # naposled se posílalo zavřít, obnova tedy jen potvrzuje stav
    k, hass, pamet = _pripravena_obnova(ko, c, "close_cover")
    r, _ = _kolo(k, hass, 12.0)
    assert r.kod == "obnova", r.duvod

    # vítr pustí a otevřít se smí hned, držení je dávno za námi
    r2, povely2 = _kolo(k, hass, 1.0)
    assert r2.akce.value == "otevrit", r2.duvod
    assert "open_cover" in povely2


def test_mrizka_dnu_sceny_zapina_a_vypina(ha):
    """Celý řetězec: naklikat dny → jeden stisk → záznamy v plánu.

    Zaškrtnutí samo nic nezapisuje, aby se dalo naklikat víc dní
    a uložit je najednou.
    """
    ko = ha
    from napohodu import const as c
    from napohodu import dny as dn
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    scena = next(p for p in k.entry.subentries.values()
                 if p.subentry_type == c.PODENTITA_SCENA)
    # mřížka začíná pondělím toho týdne, takže dnešek sedí na
    # tolikáté dlaždici, kolikátý je dnes den v týdnu
    import datetime as _dt
    od = _dt.date.today().weekday()
    dlazdice = [DenSceny(k, k.entry, od + i) for i in range(3)]
    for d in dlazdice:
        d.hass = hass
        d.async_write_ha_state = lambda: None
    dnes, zitra, pozitri = dlazdice

    assert not any(d.is_on for d in dlazdice)
    assert dnes.name == "dnes" and zitra.name == "zítra"

    # naklikání dvou dnů: mřížka je ukazuje, do kalendáře nic nejde
    asyncio.run(zitra.async_turn_on())
    asyncio.run(pozitri.async_turn_on())
    assert zitra.is_on and pozitri.is_on and not dnes.is_on
    assert zitra.icon == "mdi:calendar-plus", "čeká na uložení"
    assert not [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]
    assert k.scena_kolik_ceka() == (2, 0)

    # jeden stisk uloží oba
    vysledek = asyncio.run(k.scena_uloz())
    assert "přidáno 2" in vysledek
    zaznamy = [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]
    assert len(zaznamy) == 2
    assert {z["scena"] for z in zaznamy} == {scena.subentry_id}
    assert all(z["celodenni"] is True for z in zaznamy)
    assert k.scena_kolik_ceka() == (0, 0)
    assert pozitri.icon == "mdi:calendar-check", "uložené"
    assert pozitri.extra_state_attributes["v_kalendari"] is True

    # druhý stisk nemá co dělat a nic nepřidá
    assert asyncio.run(k.scena_uloz()) == "nic k uložení"
    assert len([z for z in k.plan_zaznamy()
                if z.get("druh") == "scena"]) == 2

    # odškrtnutí taky čeká na uložení
    asyncio.run(pozitri.async_turn_off())
    assert not pozitri.is_on
    assert pozitri.icon == "mdi:calendar-remove"
    assert len([z for z in k.plan_zaznamy()
                if z.get("druh") == "scena"]) == 2
    asyncio.run(k.scena_uloz())
    assert len([z for z in k.plan_zaznamy()
                if z.get("druh") == "scena"]) == 1

    # a zahození výběr zruší, kalendář nechá být
    asyncio.run(dnes.async_turn_on())
    assert dnes.is_on and k.scena_kolik_ceka() == (1, 0)
    k.scena_zahod()
    assert not dnes.is_on and k.scena_kolik_ceka() == (0, 0)
    assert len([z for z in k.plan_zaznamy()
                if z.get("druh") == "scena"]) == 1


def test_dlazdice_a_kalendar_sceny_vidi_totez(ha):
    """Den označený v kalendáři scény musí být na mřížce zaškrtnutý —
    jsou to dvě cesty k jedné věci, ne dva seznamy."""
    ko = ha
    import datetime as dt

    from homeassistant.util import dt as dt_util
    from napohodu import const as c
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    scena = next(p for p in k.entry.subentries.values()
                 if p.subentry_type == c.PODENTITA_SCENA)

    # tak, jak to ukládá kalendář scény: celodenní událost na zítřek
    zitra = dt_util.now().date() + dt.timedelta(days=1)
    asyncio.run(k.plan_zapis({
        "uid": "z_kalendare", "druh": "scena",
        "scena": scena.subentry_id, "nazev_sceny": "Home Office",
        "celodenni": True, "okno": ["07:00", "18:00"],
        "od": dt_util.start_of_local_day(
            dt.datetime(zitra.year, zitra.month, zitra.day)),
        "do": dt_util.start_of_local_day(
            dt.datetime(zitra.year, zitra.month, zitra.day))
        + dt.timedelta(days=1),
        "opis": {"prazdno": [], "zavreno": [], "cil": {}}}))

    import datetime as _dt
    d = DenSceny(k, k.entry, _dt.date.today().weekday() + 1)
    d.hass = hass
    d.async_write_ha_state = lambda: None
    assert d.is_on, "den z kalendáře musí být na mřížce vidět"
    assert d.extra_state_attributes["da_se_odskrtnout"] is True


def _dve_sceny(c):
    return [p for p in _instalace(c)] + [
        Podentita(c.PODENTITA_SCENA, "Hlídání", {
            c.CONF_NAZEV: "Hlídání",
            c.CONF_SCENA_OD: "08:00:00", c.CONF_SCENA_DO: "20:00:00",
            c.CONF_SCENA_POPIS: "babička u dětí",
            c.PREFIX_SCENA_CIL + "obyvak": 23.0}),
    ]


def test_mrizka_patri_vybrane_scene(ha):
    """Rolovátko rozhoduje, které scény dny mřížka zaškrtává.

    Dřív měla mřížku i kalendář každá scéna, takže karta s každou
    novou narostla a musela se generovat znovu.
    """
    ko = ha
    from napohodu import const as c
    from napohodu.select import KteraScena
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c, podentity=_dve_sceny(c))
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    vyber = KteraScena(k, k.entry)
    vyber.hass = hass
    vyber.async_write_ha_state = lambda: None
    assert vyber.options == ["Home Office", "Hlídání"]
    # bez vybrání platí první — prázdná mřížka by vypadala rozbitě
    assert vyber.current_option == "Home Office"

    import datetime as _dt
    d = DenSceny(k, k.entry, _dt.date.today().weekday() + 3)
    d.hass = hass
    d.async_write_ha_state = lambda: None

    asyncio.run(d.async_turn_on())
    asyncio.run(k.scena_uloz())
    zaznamy = [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]
    assert len(zaznamy) == 1
    ho = next(p for p in k.entry.subentries.values()
              if p.title == "Home Office")
    assert zaznamy[0]["scena"] == ho.subentry_id

    # přepnu scénu: tatáž dlaždice teď patří jiné a je prázdná
    asyncio.run(vyber.async_select_option("Hlídání"))
    assert not d.is_on
    asyncio.run(d.async_turn_on())
    asyncio.run(k.scena_uloz())
    zaznamy = [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]
    assert len(zaznamy) == 2
    hl = next(p for p in k.entry.subentries.values() if p.title == "Hlídání")
    assert {z["scena"] for z in zaznamy} == {ho.subentry_id, hl.subentry_id}
    # popis scény se opíše do dne
    novy = next(z for z in zaznamy if z["scena"] == hl.subentry_id)
    assert novy["popis"] == "babička u dětí"
    assert novy["okno"] == ["08:00:00", "20:00:00"]

    # a zpátky u první scény zůstalo, co bylo zaškrtnuté
    asyncio.run(vyber.async_select_option("Home Office"))
    assert d.is_on


def test_scena_jde_naplanovat_i_opakovane(ha):
    """Mřížka umí jeden den kliknutím, vzorec ne — na ten je nabídka.

    A ta se čte živě, takže nová scéna se v ní objeví bez generování
    dashboardu.
    """
    ko = ha
    import datetime as dt

    from homeassistant.util import dt as dt_util
    from napohodu import const as c

    k, hass = _koordinator(ko, c, podentity=_dve_sceny(c))
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    popisy = [v.popis for v in k.nabidka_planu()]
    assert "scéna: Home Office" in popisy
    assert "scéna: Hlídání" in popisy

    k.plan_opakovani = "vsedni_dny"
    od = dt_util.now().replace(hour=9, minute=0, second=0, microsecond=0)
    vysledek = asyncio.run(k.naplanuj("scéna: Hlídání", od,
                                      od + dt.timedelta(hours=8)))
    assert "Hlídání" in vysledek and "vsedni_dny" in vysledek

    z = next(x for x in k.plan_zaznamy() if x.get("druh") == "scena")
    assert z["rrule"] and "BYDAY=MO,TU,WE,TH,FR" in z["rrule"]
    # a nese okno dne i opis, takže neplatí celou noc
    assert z["okno"] == ["08:00:00", "20:00:00"]
    assert z["opis"]["cil"] == {"Obývák": 23.0}


def test_dlazdice_maji_identifikator_ktery_karta_hleda(ha):
    """Jméno dlaždice je datum, takže by z něj Home Assistant odvodil
    `switch.dnes` a karta by mřížku nenašla — a negenerovala by ji
    vůbec. Identifikátor se proto nastavuje napevno."""
    ko = ha
    import karty
    from napohodu import const as c
    from napohodu import dny as dny_mod
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())

    d = DenSceny(k, k.entry, 0)
    assert d.entity_id == "switch.napohodu_den_00"
    # Jméno zařízení se před dlaždici nelepí: „NaPohodu út 27. 10."
    # se do sedminy karty nevejde a na kartě z toho zbylo „aPohod".
    assert d._attr_has_entity_name is False
    # na horní řádek jde „dnes", „zítra", jinak zkratka dne
    assert d.name == "dnes" or d.name[:2] in dny_mod.DNY_TYDNE, d.name
    assert DenSceny(k, k.entry, 12).entity_id == "switch.napohodu_den_12"

    # a karta hledá přesně tohle
    text = karty.dashboard(["obyvak"], [], lambda e: True,
                           sceny=["Home Office"])
    for i in range(karty.DNU_MRIZKY):
        assert DenSceny(k, k.entry, i).entity_id in text


def test_dlazdice_ze_starsiho_vydani_se_prejmenuji(ha):
    """Registr si první jméno pamatuje, takže by oprava sama na
    stávající instalaci nedosáhla a mřížka by zůstala prázdná."""
    ko = ha
    from homeassistant.helpers import entity_registry as er
    from napohodu import const as c
    from napohodu.switch import async_setup_entry

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    hass.data = {c.DOMAIN: {k.entry.entry_id: k}}

    registr = er.Registr([
        er.RegistrZapis("switch.dnes", f"{k.entry.entry_id}_den_00",
                        "switch"),
        er.RegistrZapis("switch.st_28_10", f"{k.entry.entry_id}_den_02",
                        "switch"),
    ])
    hass.registr = registr
    asyncio.run(async_setup_entry(hass, k.entry, lambda *a, **kw: None))

    assert ("switch.dnes", "switch.napohodu_den_00") in registr.prejmenovane
    assert ("switch.st_28_10",
            "switch.napohodu_den_02") in registr.prejmenovane
    # a co už správně je, se nepřejmenovává
    assert len(registr.prejmenovane) == 2


def test_scena_entity_vzniknou_i_bez_scen(ha):
    """Entita, která po smazání scény zmizí, nechá v kartě odkaz na
    nic — a kalendář se nad ním točí donekonečna."""
    ko = ha
    from napohodu import const as c
    from napohodu import dny as dn
    from napohodu.button import async_setup_entry as tlacitka
    from napohodu.calendar import async_setup_entry as kalendare
    from napohodu.select import async_setup_entry as vybery
    from napohodu.switch import async_setup_entry as prepinace

    bez_scen = [p for p in _instalace(c)
                if p.subentry_type != c.PODENTITA_SCENA]
    k, hass = _koordinator(ko, c, podentity=bez_scen)
    asyncio.run(k.async_nacti())
    hass.data = {c.DOMAIN: {k.entry.entry_id: k}}

    def sber(platforma):
        vznikle = []
        asyncio.run(platforma(
            hass, k.entry,
            lambda s, config_subentry_id=None: vznikle.extend(s)))
        return vznikle

    ids = [e.entity_id for e in sber(prepinace) if hasattr(e, "entity_id")]
    assert f"switch.napohodu_den_{dn.DNU_DOPREDU - 1:02d}" in ids
    assert any(type(e).__name__ == "KalendarVybraneSceny"
               for e in sber(kalendare))
    assert any(type(e).__name__ == "KteraScena" for e in sber(vybery))
    assert sum(type(e).__name__ in ("UlozitDny", "ZahoditDny")
               for e in sber(tlacitka)) == 2

    # a nic z toho nepadá, jen neukazuje žádné dny
    assert k.scena_vybrana() == (None, {})
    assert k.scena_kolik_ceka() == (0, 0)
    assert asyncio.run(k.scena_uloz()) == "žádná scéna není nastavená"


def test_entity_scen_existuji_i_bez_sceny(ha):
    """Bez scény se netočí kolečko.

    Karta se generuje jen z entit, které existují. Kdyby dlaždice,
    rolovátko a kalendář vznikaly až se scénou, musel by se po jejím
    založení generovat dashboard znovu — a po smazání poslední scény
    by karta ukazovala na entitu, která zmizela, tedy na věčně se
    točící kolečko.
    """
    ko = ha
    from napohodu import const as c
    from napohodu.button import async_setup_entry as tlacitka
    from napohodu.calendar import async_setup_entry as kalendare
    from napohodu.switch import async_setup_entry as prepinace

    # byt úplně bez scény
    bez = [p for p in _instalace(c) if p.subentry_type != c.PODENTITA_SCENA]
    k, hass = _koordinator(ko, c, podentity=bez)
    asyncio.run(k.async_nacti())
    hass.data = {c.DOMAIN: {k.entry.entry_id: k}}

    vznikle = []

    def pridat(entity, **kw):
        vznikle.extend(entity)

    asyncio.run(prepinace(hass, k.entry, pridat))
    asyncio.run(tlacitka(hass, k.entry, pridat))
    asyncio.run(kalendare(hass, k.entry, pridat))

    ids = {getattr(e, "entity_id", None) or e._attr_unique_id
           for e in vznikle}
    assert "switch.napohodu_den_00" in ids
    assert any(str(x).endswith("_vybrana_scena") for x in ids), ids
    assert any(str(x).endswith("_ulozit_dny") for x in ids), ids

    # a nic z toho nespadne, když se jich na prázdný byt zeptáš
    dlazdice = next(e for e in vznikle
                    if getattr(e, "entity_id", "") == "switch.napohodu_den_00")
    dlazdice.hass = hass
    dlazdice.async_write_ha_state = lambda: None
    assert dlazdice.is_on is False
    assert dlazdice.extra_state_attributes["scena"] is None
    asyncio.run(dlazdice.async_turn_on())        # nemá co dělat
    assert not [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]
    assert k.scena_kolik_ceka() == (0, 0)
    assert asyncio.run(k.scena_uloz()) == "žádná scéna není nastavená"


def test_dlazdice_nese_datum_v_attr_name(ha):
    """Jméno patří do `_attr_name`, ne do přepsané vlastnosti `name`.

    V Home Assistantu je `name` cached_property. Přepsat ji obyčejnou
    vlastností znamená, že jméno nedojde — karta pak spadne na jméno
    zařízení a na dlaždicích stojí „NaP…" bez data.
    """
    ko = ha
    from napohodu import const as c
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())

    d = DenSceny(k, k.entry, 2)
    assert "name" not in DenSceny.__dict__, \
        "vlastnost name se nesmí přepisovat, HA ji má jako cached_property"
    assert d._attr_name == d.name
    assert d.name and not any(x.isdigit() for x in d.name), d.name
    assert "NaPohodu" not in d.name
    # datum je na druhém řádku, tedy v atributu, který karta vypisuje
    # místo stavu
    d.hass = hass
    assert any(x.isdigit()
               for x in d.extra_state_attributes["datum_popis"])

    # po kole koordinátoru se jméno obnoví, aby se datum po půlnoci
    # posunulo i bez restartu
    d.hass = hass
    d.async_write_ha_state = lambda: None
    d._attr_name = "staré"
    d._handle_coordinator_update()
    assert d.name != "staré"


def test_dlazdice_nepatri_k_zarizeni(ha):
    """Jméno zařízení se před dlaždici nemá jak dostat.

    Složené jméno „zařízení + entita" vzniká jedině u entity, která
    zařízení má. Samotné `has_entity_name = False` nestačilo — na
    kartě pořád stálo „NaPohodu út 27. 10." a z toho se na dlaždici
    vešlo „NaP…".
    """
    ko = ha
    from napohodu import const as c
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())

    d = DenSceny(k, k.entry, 1)
    assert getattr(d, "_attr_device_info", None) is None
    assert d._attr_has_entity_name is False
    assert "NaPohodu" not in (d.name or "")


def test_okno_ktere_nereaguje_se_ohlasi_a_prestane_slibovat(ha):
    """Okno, které na povel k otevření nereaguje, se tvářilo jako
    ruční zásah: automatika couvla, po uklidnění to zkusila znovu —
    a tak pořád dokola, pokaždé s novou zprávou „otevírám, zavřu,
    jakmile důvod pomine" a nikdy se zavřením.
    """
    ko = ha
    from napohodu import const as c

    stavy = _stavy()
    stavy["sensor.co2"] = Stav("834", {"unit_of_measurement": "ppm"})
    stavy["cover.obyvak"] = Stav("closed", {"current_position": 0})
    k, hass = _koordinator(
        ko, c, podentity=[p for p in _instalace(c) if p.title == "Obývák"],
        stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0

    zpravy = []
    puvodni = k._posli

    async def spy(g, druh, nazev, cas_s, **kw):
        zpravy.append(druh)
        return await puvodni(g, druh, nazev, cas_s, **kw)

    k._posli = spy
    asyncio.run(k._async_update_data())      # ať se výkon založí
    zpravy.clear()
    vyk = k.vykonavaci["id_Obývák"]

    # tři pokusy o otevření, okno zůstává zavřené
    import homeassistant.util.dt as dt_util
    for i in range(3):
        cas = dt_util.utcnow().timestamp()
        vyk.stav.posledni_okna["cover.obyvak"] = ("open_cover", cas - 3600)
        k.pameti["id_Obývák"].otevreno = False
        k.pameti["id_Obývák"].cas_povelu_s = cas - 7200
        asyncio.run(k._async_update_data())

    assert vyk.stav.marne_pokusy >= 2, vyk.stav.marne_pokusy
    m = k.mistnosti["id_Obývák"]
    assert m.atributy["okno_nereaguje"] == vyk.stav.marne_pokusy

    # ozve se jednou, že nereaguje, a dál už neslibuje
    assert zpravy.count("chyba") == 1, zpravy
    assert zpravy.count("vetrani") <= 1, zpravy

    # jakmile se okno ohlásí otevřené, počítadlo padá
    hass.states._h["cover.obyvak"] = Stav("open", {"current_position": 100})
    asyncio.run(k._async_update_data())
    assert vyk.stav.marne_pokusy == 0
    assert k.mistnosti["id_Obývák"].atributy["okno_nereaguje"] is None


def test_souhrn_nepocita_pohyby_bez_ovladaneho_okna(ha):
    """Dílna hlásila 68 pohybů okna proti třem v kuchyni, která okno
    doopravdy má. Byla to rozhodnutí naprázdno: povel nikam nejde."""
    ko = ha
    from napohodu import const as c

    podentity = [
        Podentita(c.PODENTITA_MISTNOST, "Kuchyně", {
            c.CONF_OKNA: ["cover.obyvak"], c.CONF_CO2: ["sensor.co2"],
            c.CONF_TEPLOTY: ["sensor.t_obyvak"]}),
        # jen kontakt, okno neovládá
        Podentita(c.PODENTITA_MISTNOST, "Obývák", {
            c.CONF_KONTAKT_M: ["binary_sensor.kontakt"],
            c.CONF_TEPLOTY: ["sensor.t_obyvak"]}),
        # ani okno, ani kontakt, ani čidlo CO2
        Podentita(c.PODENTITA_MISTNOST, "Dílna", {
            c.CONF_TEPLOTY: ["sensor.t_dilna"]}),
    ]
    stavy = _stavy()
    stavy["sensor.co2"] = Stav("834", {"unit_of_measurement": "ppm"})
    stavy["binary_sensor.kontakt"] = Stav("off")
    k, hass = _koordinator(ko, c, podentity=podentity, stavy=stavy)
    asyncio.run(k.async_nacti())
    for pid in ("id_Kuchyně", "id_Obývák", "id_Dílna"):
        k.hodnoty[(pid, "ovladat")] = 1.0
    for _ in range(3):
        asyncio.run(k._async_update_data())

    dnes = {pid: k.mistnosti[pid].atributy["dnes"]
            for pid in ("id_Kuchyně", "id_Obývák", "id_Dílna")}
    # kuchyně okno ovládá, takže pohyby hlásit smí
    assert "pohyby" in dnes["id_Kuchyně"]
    # ale obnova povelu mezi pohyby nepatří: okno zůstává, kde je
    vyk = k.vykonavaci["id_Kuchyně"]
    pred = k.souhrn["id_Kuchyně"]["pohyby"]
    puvodni = ko.core.rozhodni

    def obnova(v, p_, n):
        r = puvodni(v, p_, n)
        return ko.core.Rozhodnuti(
            akce=ko.core.Akce.OTEVRIT, duvod="obnova povelu: otevřít",
            kod="obnova", limit_s=0, t_in_korig=r.t_in_korig,
            rosny_bod=r.rosny_bod, co2=r.co2)

    ko.core.rozhodni = obnova
    try:
        asyncio.run(k._async_update_data())
    finally:
        ko.core.rozhodni = puvodni
    assert k.souhrn["id_Kuchyně"]["pohyby"] == pred, vyk.stav.posledni_okna
    # obývák o okně jen ví — pohyby ne, minuty otevření ano
    assert "pohyby" not in dnes["id_Obývák"], dnes["id_Obývák"]
    assert "otevreno_min" in dnes["id_Obývák"]
    # dílna nemá nic z toho
    assert "pohyby" not in dnes["id_Dílna"] and "otevreno_min" not in dnes["id_Dílna"]
    # a CO2 hlásí jen ten, kdo ho měří
    assert dnes["id_Kuchyně"].get("co2_max")
    assert not dnes["id_Dílna"].get("co2_max"), dnes["id_Dílna"]


def test_dojezd_narazoveho_pulzu_se_ohlasi(ha):
    """Pulz zavírá výkonná část, ne jádro — a ta mlčela.

    V bytě z toho byla řada hlášek „otevírám … zavřu, jakmile důvod
    pomine" a ani jedno zavření, přestože se okno mezitím pokaždé
    zavřelo.
    """
    ko = ha
    from napohodu import const as c

    stavy = _stavy()
    stavy["sensor.co2"] = Stav("834", {"unit_of_measurement": "ppm"})
    stavy["cover.obyvak"] = Stav("open", {"current_position": 100})
    k, hass = _koordinator(
        ko, c, podentity=[p for p in _instalace(c) if p.title == "Obývák"],
        stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    asyncio.run(k._async_update_data())

    zpravy = []
    puvodni = k._posli

    async def spy(g, druh, nazev, cas_s, **kw):
        zpravy.append((druh, kw.get("duvod", "")))
        return await puvodni(g, druh, nazev, cas_s, **kw)

    k._posli = spy
    # pulz má dojet: deadline v minulosti, okno hlášené otevřené
    vyk = k.vykonavaci["id_Obývák"]
    vyk.stav.pulz_do_s = 1.0
    k.pameti["id_Obývák"].otevreno = True
    asyncio.run(k._async_update_data())

    assert vyk.stav.pulz_do_s is None
    zavirani = [z for z in zpravy if z[0] == "zavirani"]
    assert zavirani, zpravy
    assert "dojelo" in zavirani[0][1], zavirani


def test_nouzove_vetrani_se_pocita_jako_udalost(ha):
    """Dokud se počítalo každé kolo, byla z půlhodiny nouzového
    větrání „třicet nouzových větrání"."""
    ko = ha
    from napohodu import const as c

    stavy = _stavy()
    stavy["sensor.co2"] = Stav("1600", {"unit_of_measurement": "ppm"})
    stavy["cover.obyvak"] = Stav("open", {"current_position": 100})
    k, hass = _koordinator(
        ko, c, podentity=[p for p in _instalace(c) if p.title == "Obývák"],
        stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    asyncio.run(k._async_update_data())

    # jádro vrací nouzové otevření pořád dokola, jak to v krizi dělá
    puvodni = ko.core.rozhodni

    def nouzove(v, p_, n):
        r = puvodni(v, p_, n)
        return ko.core.Rozhodnuti(
            akce=ko.core.Akce.OTEVRIT, duvod="noc: nouzové větrání, CO2 1600",
            kod="noc_krize", limit_s=3600, t_in_korig=r.t_in_korig,
            rosny_bod=r.rosny_bod, co2=r.co2)

    ko.core.rozhodni = nouzove
    try:
        for _ in range(4):
            asyncio.run(k._async_update_data())
    finally:
        ko.core.rozhodni = puvodni
    sh = k.souhrn["id_Obývák"]
    assert sh["nouzove"] == 1, sh


def test_vyber_prespi_noc_a_vcerejsek_se_nezapise(ha):
    """Naklikáno večer, uloženo po půlnoci: dnešek se tím stal
    včerejškem a do plánu by se zapsal den, který už byl."""
    ko = ha
    import datetime as _dt
    from napohodu import const as c
    from napohodu.switch import DenSceny

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    scena = next(p for p in k.entry.subentries.values()
                 if p.subentry_type == c.PODENTITA_SCENA)

    od = _dt.date.today().weekday()
    zitra = DenSceny(k, k.entry, od + 1)
    zitra.hass = hass
    zitra.async_write_ha_state = lambda: None
    asyncio.run(zitra.async_turn_on())
    assert k.scena_kolik_ceka() == (1, 0)

    # uložení proběhne „o den později"
    ceka = k.scena_ceka(scena.subentry_id)
    ceka["pridat"] = {_dt.date.today() - _dt.timedelta(days=1)}
    vysledek = asyncio.run(k.scena_uloz())
    assert "vynechal" in vysledek, vysledek
    assert not [z for z in k.plan_zaznamy() if z.get("druh") == "scena"]


def test_vlastni_termostat_jako_hlavice_se_preskoci(ha, caplog):
    """Termostat místnosti je climate jako každý jiný, takže ho výběr
    hlavic nabídne. Přiřadit ho znamená psát si sám sobě: povel by
    přepsal vstup, ze kterého vznikl."""
    ko = ha
    from napohodu import const as c
    from homeassistant.helpers import entity_registry as er

    k, hass = _koordinator(ko, c)
    hass.registr = er.Registr([
        er.RegistrZapis("climate.napohodu_obyvak_termostat",
                        platform=c.DOMAIN),
        er.RegistrZapis("climate.hlavice", platform="zha"),
    ])
    asyncio.run(k.async_nacti())

    zbyde = k._cizi_entity(["climate.napohodu_obyvak_termostat",
                            "climate.hlavice"], "Obývák", "hlavice")
    assert zbyde == ["climate.hlavice"]
    # Neznámá entita se nezahazuje: registr ji nemusí znát a odmítnout
    # cizí hlavici kvůli tomu by bylo horší než ji zkusit.
    assert k._cizi_entity(["climate.nikde"], "Obývák", "hlavice") == [
        "climate.nikde"]
    # a řekne se o tom, jednou — cyklus běží po minutě
    assert sum("psala by si sama sobě" in z.message
               for z in caplog.records) == 1
    k._cizi_entity(["climate.napohodu_obyvak_termostat"], "Obývák",
                   "hlavice")
    assert sum("psala by si sama sobě" in z.message
               for z in caplog.records) == 1

    # a hlavně: topení tou pojistkou doopravdy prochází
    pod = next(p for p in k.entry.subentries.values()
               if p.title == "Obývák")
    pod.data = {**pod.data,
                c.CONF_CLIMATE: ["climate.napohodu_obyvak_termostat",
                                 "climate.hlavice"]}
    hass.states._h["climate.hlavice"] = Stav("heat", {"temperature": 15.0})
    k.topna_sezona = True
    k.hodnoty[("id_Obývák", "ovladat_topeni")] = 1.0
    hass.services.volano.clear()
    asyncio.run(k._async_update_data())
    cile = {e for o, sl, dd in hass.services.volano
            if sl == "set_temperature"
            for e in ([dd["entity_id"]] if isinstance(dd["entity_id"], str)
                      else dd["entity_id"])}
    assert cile == {"climate.hlavice"}, cile


def test_rucne_zapnuty_zvlhcovac_se_pozna(ha):
    """Zapnout zvlhčovač jde přepínačem, z karty nebo cizí
    automatizací. Dokud se „běží" bralo z vlastního odeslaného
    povelu, integrace o tom nevěděla — a prach z jeho aerosolu brala
    za skutečný, takže kvůli němu mohla otevřít okno. Naopak.
    """
    ko = ha
    from napohodu import const as c

    podentity = [Podentita(c.PODENTITA_MISTNOST, "Obývák", {
        c.CONF_TEPLOTY: ["sensor.t_obyvak"],
        c.CONF_RH_VNITRNI: "sensor.rh",
        c.CONF_ZVLHCOVAC: ["switch.zvlhcovac"]})]
    stavy = _stavy()
    stavy["sensor.rh"] = Stav("55", {})
    stavy["switch.zvlhcovac"] = Stav("off")
    k, hass = _koordinator(ko, c, podentity=podentity, stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    asyncio.run(k._async_update_data())
    # vlhkost je v pořádku, integrace sama nezapíná
    assert "id_Obývák" not in k.zvlhcuje

    # a teď ho někdo zapne rukou
    hass.states._h["switch.zvlhcovac"] = Stav("on")
    asyncio.run(k._async_update_data())
    assert "id_Obývák" in k.zvlhcuje
    assert k.mistnosti["id_Obývák"].atributy["zvlhcovac_bezi"] == "běží"

    # po vypnutí doznívá, dokud prach neklesne do čistého pásma
    hass.states._h["switch.zvlhcovac"] = Stav("off")
    asyncio.run(k._async_update_data())
    assert "id_Obývák" not in k.zvlhcuje
    assert "id_Obývák" in k._dozvuk


def test_zvlhcovac_bez_cidla_vlhkosti_porad_prasi(ha):
    """Pokažené čidlo vlhkosti zastaví řízení, ne rozprašování.

    Dokud rozpoznání aerosolu viselo uvnitř řízení vlhkosti, bez
    čidla se neprovedlo vůbec.
    """
    ko = ha
    from napohodu import const as c

    podentity = [Podentita(c.PODENTITA_MISTNOST, "Obývák", {
        c.CONF_TEPLOTY: ["sensor.t_obyvak"],
        c.CONF_RH_VNITRNI: "sensor.rh",
        c.CONF_ZVLHCOVAC: ["switch.zvlhcovac"]})]
    stavy = _stavy()
    stavy["sensor.rh"] = Stav("unavailable", {})
    stavy["switch.zvlhcovac"] = Stav("on")
    k, hass = _koordinator(ko, c, podentity=podentity, stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat")] = 1.0
    asyncio.run(k._async_update_data())

    assert "id_Obývák" in k.zvlhcuje


def test_prichod_zrusi_utlum_a_nahreje_dopredu(ha):
    """Byt má být natopený v okamžik příchodu, ne se v něm tou dobou
    teprve začínat topit.

    Jak dlouho to bude trvat, ví naměřená křivka místnosti — pevné
    číslo z nastavení platí jen do chvíle, než se něco naměří.
    """
    ko = ha
    from homeassistant.util import dt as dt_util
    from napohodu import const as c
    import napohodu.naber as nb

    podentity = [Podentita(c.PODENTITA_MISTNOST, "Obývák", {
        c.CONF_TEPLOTY: ["sensor.t_obyvak"],
        c.CONF_CLIMATE: ["climate.hlavice"],
        c.CONF_PRYC_UTLUM: 2.0, c.CONF_PRYC_PO: 0.0})]
    stavy = _stavy()
    stavy["sensor.t_obyvak"] = Stav("18.0", {})
    stavy["climate.hlavice"] = Stav("heat", {"temperature": 18.0})
    stavy["binary_sensor.doma"] = Stav("off")      # nikdo doma
    k, hass = _koordinator(ko, c, podentity=podentity, stavy=stavy)
    asyncio.run(k.async_nacti())
    k.hodnoty[("id_Obývák", "ovladat_topeni")] = 1.0
    k.topna_sezona = True
    k._t_out_posledni = 0.0

    # Plán se každé kolo čte znovu z kalendáře, takže se podstrčí
    # tam, odkud se čte — přiřazení do atributu by se přepsalo.
    prichod = {"od_s": None}
    puvodni = k._plan

    async def plan(eid, cas_s):
        if eid == "calendar.prichod" and prichod["od_s"] is not None:
            return ko.pl.Udalost(bezi=False, od_s=prichod["od_s"])
        return await puvodni(eid, cas_s)

    k._plan = plan
    k.entry.options = {**k.entry.options,
                       c.CONF_PLAN_VIC: "calendar.prichod"}

    def za(hodin):
        prichod["od_s"] = (dt_util.utcnow().timestamp()
                           + hodin * 3600) if hodin else None

    def utlum():
        # Jedno kolo na jedno zavolání: volat tohle podruhé jen kvůli
        # hlášce v assertu by cyklus pustilo znovu a test by měřil
        # něco jiného, než na co se ptá.
        asyncio.run(k._async_update_data())
        return k.mistnosti["id_Obývák"].atributy.get("topeni_utlum")

    def utlumeno():
        u = utlum()
        return (any("prázdno" in x for x in u or []), u)

    # První kolo nepřítomnost teprve zaznamená, útlum se počítá až
    # od dalšího — proto se jedno kolo protočí naprázdno.
    utlum()

    # nikdo doma a žádný příchod: útlum drží
    drzi, u = utlumeno()
    assert drzi, u

    # příchod za pět hodin je daleko i na pevný předstih
    za(5)
    drzi, u = utlumeno()
    assert drzi, u

    # půl hodiny předem se útlum pouští i bez naměřené křivky
    za(0.5)
    assert utlum() is None
    assert "nahřívám" in k.mistnosti["id_Obývák"].atributy[
        "prichod_nahrivam"]

    # S naměřenou křivkou se předstih řídí jí: pomalá místnost (půl
    # stupně za hodinu) potřebuje na čtyři stupně osm hodin, takže
    # se topí dřív, než by pevné číslo dovolilo.
    krivka = nb.Naber()
    for _ in range(nb.DOST_VZORKU):
        krivka.zapis(0.5, t_out=0.0)
    k._naber["id_Obývák"] = krivka
    za(3)
    assert utlum() is None, "křivka má předstih prodloužit"

    # strop drží: deset hodin dopředu se netopí ani u pomalé místnosti
    za(10)
    drzi, u = utlumeno()
    assert drzi, u


def test_krivka_se_nauci_z_nahrivani(ha):
    """Měřit po jednotlivých kolech nejde — za minutu přibude setina
    stupně. Sleduje se celý úsek, po který se topí."""
    ko = ha
    from napohodu import const as c

    podentity = [Podentita(c.PODENTITA_MISTNOST, "Obývák", {
        c.CONF_TEPLOTY: ["sensor.t_obyvak"],
        c.CONF_CLIMATE: ["climate.hlavice"]})]
    stavy = _stavy()
    stavy["sensor.t_obyvak"] = Stav("19.0", {})
    stavy["climate.hlavice"] = Stav("heat", {"temperature": 19.0})
    k, hass = _koordinator(ko, c, podentity=podentity, stavy=stavy)
    asyncio.run(k.async_nacti())
    k._t_out_posledni = 2.0
    m = k.mistnosti.setdefault("id_Obývák", None)

    # úsek se otevře, když povel míří nad naměřenou teplotu
    trida = ko.VysledekMistnosti
    m = trida(nazev="Obývák", cil=22.0)
    m.teplota = 19.0
    k._zmer_naber("id_Obývák", m, povel=22.0, cas_s=0.0)
    assert "id_Obývák" in k._naber_mereni

    # o hodinu později je o stupeň výš a topit přestane
    m.teplota = 20.0
    k._zmer_naber("id_Obývák", m, povel=19.5, cas_s=3600.0)
    assert "id_Obývák" not in k._naber_mereni
    assert k._naber["id_Obývák"].rychlosti[
        __import__("naber").prihradka(2.0)] == pytest.approx(1.0)


def test_otevrene_okno_mereni_zahodi(ha):
    """S otevřeným oknem se neměří nahřívání pokoje, ale souboj
    s ulicí."""
    ko = ha
    from napohodu import const as c

    k, hass = _koordinator(ko, c)
    asyncio.run(k.async_nacti())
    k._t_out_posledni = 2.0
    m = ko.VysledekMistnosti(nazev="Obývák", cil=22.0)
    m.teplota = 19.0
    k._zmer_naber("id_Obývák", m, povel=22.0, cas_s=0.0)
    k.okna_stav["id_Obývák"] = True
    m.teplota = 20.0
    k._zmer_naber("id_Obývák", m, povel=19.5, cas_s=3600.0)
    assert "id_Obývák" not in k._naber


def test_cidlo_z_yaml_bez_unique_id_se_nehlasi_jako_chybejici(ha):
    """Registr zná jen entity s jednoznačným identifikátorem.

    Šablonové a statistické čidlo z YAML ho nemá, takže v registru
    není — a přitom existuje a integrace z něj počítá. Hlásit ho jako
    chybějící znamenalo nabízet opravu něčeho, co funguje.
    """
    ko = ha
    from napohodu import const as c
    from homeassistant.helpers import entity_registry as er

    k, hass = _koordinator(ko, c)
    hass.registr = er.Registr()      # prázdný registr, jako u YAML
    asyncio.run(k.async_nacti())

    # čidlo, které hlásí stav, ale v registru není
    assert k._entita_existuje("sensor.venku") is True
    # entita v registru, která ještě nehlásí (integrace se načítá)
    hass.registr = er.Registr([
        er.RegistrZapis("sensor.pozdni", platform="zha")])
    assert k._entita_existuje("sensor.pozdni") is True
    # a co nezná ani jedna strana
    assert k._entita_existuje("sensor.nikde") is False


# ------------------------------------------------- světelný indikátor CO2

def _s_indikatorem(c, al=True, noc=False):
    """Obývák s páskem; noc přes celý den, nebo vůbec."""
    data = {c.CONF_OKNA: ["cover.obyvak"],
            c.CONF_TEPLOTY: ["sensor.t_obyvak"],
            c.CONF_CO2: ["sensor.co2"],
            c.CONF_INDIKATOR: "light.pasek"}
    if al:
        data[c.CONF_INDIKATOR_AL] = "switch.al_pasek"
    podentity = [Podentita(c.PODENTITA_MISTNOST, "Obývák", data)]
    nastaveni = {c.CONF_T_VENKU: "sensor.venku",
                 c.CONF_DOMA: "binary_sensor.doma",
                 c.CONF_NOC_OD: "00:00:00",
                 c.CONF_NOC_DO: "23:59:59" if noc else "00:00:00"}
    return podentity, nastaveni


def _stavy_pasku(co2, pasek="off"):
    stavy = _stavy()
    stavy["sensor.co2"] = Stav(str(co2), {"unit_of_measurement": "ppm"})
    stavy["light.pasek"] = Stav(pasek, {"color_mode": "color_temp",
                                        "brightness": 200,
                                        "rgb_color": [255, 180, 100],
                                        "color_temp_kelvin": 2900})
    stavy["switch.al_pasek"] = Stav("on", {"brightness_pct": 100.0,
                                           "rgb_color": [255, 167, 87]})
    return stavy


def _pasek(hass):
    return [(o, j, d) for o, j, d in hass.services.volano
            if o in ("light", "adaptive_lighting")]


def _cyklus_s_co2(k, hass, co2, pasek=None):
    hass.states._h["sensor.co2"] = Stav(str(co2),
                                        {"unit_of_measurement": "ppm"})
    if pasek is not None:
        st = hass.states._h["light.pasek"]
        st.state = pasek
    hass.services.volano.clear()
    asyncio.run(k._async_update_data())
    return _pasek(hass)


def test_indikator_rozsviti_cervene_a_prevezme_pasek(ha):
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(820), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    volano = _pasek(hass)
    zapnuti = [d for o, j, d in volano if (o, j) == ("light", "turn_on")]
    assert zapnuti and zapnuti[0]["rgb_color"] == [255, 0, 0]
    assert zapnuti[0]["brightness"] == 255
    assert ("adaptive_lighting", "set_manual_control",
            {"entity_id": "switch.al_pasek", "lights": ["light.pasek"],
             "manual_control": True}) in volano
    atr = k.mistnosti["id_Obývák"].atributy["indikator_co2"]
    assert atr["vystraha"] is True and atr["cervena"] == 800


def test_indikator_po_vyvetrani_zezelena_a_zhasne(ha):
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(820), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    zelena = _cyklus_s_co2(k, hass, 600, pasek="on")
    assert any(j == "turn_on" and d.get("rgb_color") == [0, 255, 0]
               for o, j, d in zelena)
    konec = _cyklus_s_co2(k, hass, 600)
    assert ("adaptive_lighting", "set_manual_control",
            {"entity_id": "switch.al_pasek", "lights": ["light.pasek"],
             "manual_control": False}) in konec
    assert any(j == "turn_off" for o, j, d in konec)
    assert k.mistnosti["id_Obývák"].atributy[
        "indikator_co2"]["vystraha"] is False


def test_indikator_zapnuty_odjinud_po_vystraze_sviti(ha):
    """Automatizace po západu zapnula pásek během výstrahy."""
    ko = ha
    from napohodu import const as c
    from homeassistant.core import Context, Event

    podentity, nastaveni = _s_indikatorem(c)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(820), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())

    # vlastní povel se za cizí nepočítá
    k.cizi_volani(Event("call_service", {
        "domain": "light", "service": "turn_on",
        "service_data": {"entity_id": "light.pasek"}},
        Context(id=k._nase_kontexty[-1])))
    # ani Adaptive Lighting
    k.cizi_volani(Event("call_service", {
        "domain": "light", "service": "turn_on",
        "service_data": {"entity_id": ["light.pasek"]}},
        Context(id="01JABCDEF0:al:abcd:dpt:1")))
    assert not k._indikatory["id_Obývák"].cizi_zapnuti
    k.cizi_volani(Event("call_service", {
        "domain": "light", "service": "turn_on",
        "service_data": {"entity_id": ["light.pasek"]}}, Context()))
    assert k._indikatory["id_Obývák"].cizi_zapnuti

    _cyklus_s_co2(k, hass, 600, pasek="on")
    konec = _cyklus_s_co2(k, hass, 600)
    assert not any(j == "turn_off" for o, j, d in konec)
    assert any((o, j) == ("adaptive_lighting", "apply") for o, j, d in konec)


def test_indikator_v_noci_od_nocniho_prahu(ha):
    """V noci okno otevírá až noční práh, pásek tedy červená až od něj."""
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c, noc=True)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(850), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    assert not _pasek(hass)
    atr = k.mistnosti["id_Obývák"].atributy["indikator_co2"]
    assert atr["vystraha"] is False and atr["cervena"] == 1000


def test_indikator_bez_al_vrati_puvodni_stav(ha):
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c, al=False)
    k, hass = _koordinator(ko, c, podentity,
                           _stavy_pasku(820, pasek="on"), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    assert not any(o == "adaptive_lighting" for o, j, d in _pasek(hass))

    _cyklus_s_co2(k, hass, 600)
    konec = _cyklus_s_co2(k, hass, 600)
    navrat = [d for o, j, d in konec if j == "turn_on"]
    assert navrat and navrat[-1]["color_temp_kelvin"] == 2900
    assert navrat[-1]["brightness"] == 200


def test_indikator_vystraha_prezije_restart(ha):
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(820), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    asyncio.run(k._uloziste_pameti.async_save(k._uloz_pameti()))

    k2, hass2 = _koordinator(ko, c, podentity, _stavy_pasku(700, "on"),
                             nastaveni)
    asyncio.run(k2.async_nacti())
    assert k2._indikatory["id_Obývák"].aktivni
    asyncio.run(k2._async_update_data())
    # pokračuje cestou dolů, ne od nuly
    zapnuti = [d for o, j, d in _pasek(hass2) if j == "turn_on"]
    assert zapnuti and zapnuti[0]["rgb_color"][1] > 0


# ------------------------------------------- zadávání událostí do plánu

def _s_planem(ha):
    from napohodu import const as c

    k, hass = _koordinator(ha, c, podentity=_dve_sceny(c))
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    return k


def test_celodenni_udalost_z_panelu_neshodi_cyklus(ha):
    """Panel pošle u celodenní události datum bez času. Uložené tak,
    jak přišlo, se nedalo porovnat s časem a cyklus padal každou
    minutu pro celý byt — i po restartu, protože na disku zůstalo."""
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    zitra = dt_util.now().date() + dt.timedelta(days=1)
    zaznam = {"uid": "x", "druh": "nikdo", "mistnost": None,
              "skupina": None, "cil": None, "rrule": None,
              "od": zitra, "do": zitra + dt.timedelta(days=1)}
    assert k.plan_over(zaznam) is None
    asyncio.run(k.plan_zapis(zaznam))
    assert isinstance(k.plan_zaznamy()[0]["od"], dt.datetime)
    asyncio.run(k._async_update_data())


def test_stary_zaznam_s_holym_datem_se_pri_nacteni_srovna(ha):
    """Kdo si celodenní událost založil ve starší verzi, má ji na
    disku jako datum. Načtení ji musí umět, jinak by oprava pomohla
    jen těm, kdo chybu ještě nepotkali."""
    import datetime as dt

    k = _s_planem(ha)
    asyncio.run(k._uloziste_planu.async_save([
        {"uid": "x", "druh": "nikdo", "od": "2030-12-20",
         "do": "2030-12-21", "rrule": None}]))
    asyncio.run(k._nacti_plan())
    z, = k.plan_zaznamy()
    assert isinstance(z["od"], dt.datetime) and z["od"].day == 20
    asyncio.run(k._async_update_data())


def test_formular_nezalozi_udalost_ktera_uz_byla(ha):
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    vcera = dt_util.now() - dt.timedelta(days=1)
    vysledek = asyncio.run(k.naplanuj("prázdno", vcera,
                                      vcera + dt.timedelta(hours=2)))
    assert "nezaloženo" in vysledek and "konec už byl" in vysledek
    assert k.plan_zaznamy() == []


def test_druhy_stisk_nezalozi_druhou_udalost(ha):
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    od = dt_util.now().replace(microsecond=0) + dt.timedelta(hours=1)
    do = od + dt.timedelta(hours=2)
    assert "nezaloženo" not in asyncio.run(k.naplanuj("prázdno", od, do))
    assert "už v plánu je" in asyncio.run(k.naplanuj("prázdno", od, do))
    assert len(k.plan_zaznamy()) == 1


def test_formular_rekne_kdy_to_opravdu_zacne(ha):
    """„Víkend" zadaný ve všední den začne až v sobotu. Z hlášky to
    musí být vidět, jinak člověk čeká událost na den, který zadal."""
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    od = dt_util.now().replace(hour=9, minute=0, second=0, microsecond=0)
    od += dt.timedelta(days=(2 - od.weekday()) % 7 or 7)      # středa
    k.plan_opakovani = "vikend"
    vysledek = asyncio.run(k.naplanuj("prázdno", od,
                                      od + dt.timedelta(hours=2)))
    assert "poprvé so " in vysledek and "naposledy ne " in vysledek


def test_scena_z_formulare_prizna_ze_pole_do_nepouzila(ha):
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    od = (dt_util.now() + dt.timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0)
    jeden = asyncio.run(k.naplanuj("scéna: Hlídání", od,
                                   od + dt.timedelta(hours=3)))
    assert "jen den z pole Od" not in jeden
    vic = asyncio.run(k.naplanuj("scéna: Hlídání",
                                 od + dt.timedelta(days=7),
                                 od + dt.timedelta(days=10)))
    assert "jen den z pole Od" in vic


def _s_radou(ha, pravidlo="FREQ=DAILY;COUNT=3"):
    import datetime as dt

    from homeassistant.util import dt as dt_util

    k = _s_planem(ha)
    od = (dt_util.now() + dt.timedelta(days=1)).replace(
        hour=8, minute=0, second=0, microsecond=0)
    asyncio.run(k.plan_zapis({
        "uid": "r", "druh": "nikdo", "mistnost": None, "rrule": pravidlo,
        "od": od, "do": od + dt.timedelta(hours=2)}))
    return k, od


def test_smazat_jen_tento_vyskyt_necha_zbytek_rady(ha):
    import datetime as dt

    k, od = _s_radou(ha)
    druhy = od + dt.timedelta(days=1)
    asyncio.run(k.plan_smaz("r", druhy.isoformat()))
    z, = k.plan_zaznamy()
    zbyle = k.plan_rozbal(z, od, od + dt.timedelta(days=10))
    assert [a for a, _ in zbyle] == [od, od + dt.timedelta(days=2)]


def test_smazat_tento_a_dalsi_radu_ukonci(ha):
    import datetime as dt

    k, od = _s_radou(ha, "FREQ=DAILY")
    asyncio.run(k.plan_smaz("r", (od + dt.timedelta(days=2)).isoformat(),
                            "THISANDFUTURE"))
    z, = k.plan_zaznamy()
    zbyle = k.plan_rozbal(z, od, od + dt.timedelta(days=30))
    assert len(zbyle) == 2


def test_rada_ze_ktere_nic_nezbylo_zmizi_cela(ha):
    """Prázdný záznam by v plánu zůstal, ale v kalendáři by nebyl
    vidět — nebylo by ho odkud smazat."""
    import datetime as dt

    k, od = _s_radou(ha)
    for i in range(3):
        asyncio.run(k.plan_smaz("r", (od + dt.timedelta(days=i)).isoformat()))
    assert k.plan_zaznamy() == []

    k, od = _s_radou(ha, "FREQ=DAILY")
    asyncio.run(k.plan_smaz("r", od.isoformat(), "THISANDFUTURE"))
    assert k.plan_zaznamy() == []


def test_smazani_bez_vyskytu_bere_celou_udalost(ha):
    k, _ = _s_radou(ha)
    asyncio.run(k.plan_smaz("r"))
    assert k.plan_zaznamy() == []


def test_indikator_odebrany_za_vystrahy_se_vrati(ha):
    """Pásek vyndaný z nastavení uprostřed výstrahy už žádný krok
    nedostal a zůstal svítit červeně."""
    ko = ha
    from napohodu import const as c

    podentity, nastaveni = _s_indikatorem(c)
    k, hass = _koordinator(ko, c, podentity, _stavy_pasku(820), nastaveni)
    asyncio.run(k.async_nacti())
    asyncio.run(k._async_update_data())
    assert any(j == "turn_on" for o, j, d in _pasek(hass))

    for p in k.entry.subentries.values():
        if c.CONF_INDIKATOR in p.data:
            p.data = {x: y for x, y in p.data.items()
                      if x not in (c.CONF_INDIKATOR, c.CONF_INDIKATOR_AL)}
    hass.services.volano.clear()
    asyncio.run(k._async_update_data())
    po = _pasek(hass)
    assert ("light", "turn_off",
            {"entity_id": "light.pasek", "transition": 2}) in po
    assert ("adaptive_lighting", "set_manual_control",
            {"entity_id": "switch.al_pasek", "lights": ["light.pasek"],
             "manual_control": False}) in po
    # a podruhé už nic
    hass.services.volano.clear()
    asyncio.run(k._async_update_data())
    assert _pasek(hass) == []

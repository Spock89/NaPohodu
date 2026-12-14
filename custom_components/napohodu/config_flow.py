"""Konfigurační dialogy integrace Pohoda.

Všechno se nastavuje v UI. Do configuration.yaml se nesahá.

Hlavní záznam drží společné věci — venkovní čidla, počasí, přítomnost.
Místnosti a zóny se přidávají jako podentity tlačítkem, takže jich může
být libovolně a dají se kdykoli upravit bez restartu.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow

try:  # podentity přibyly v HA 2025.2
    from homeassistant.config_entries import ConfigSubentryFlow, SubentryFlowResult
    PODENTITY = True
except ImportError:  # pragma: no cover - starší Home Assistant
    ConfigSubentryFlow = object  # type: ignore[assignment, misc]
    SubentryFlowResult = dict  # type: ignore[assignment, misc]
    PODENTITY = False
from homeassistant.core import callback
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.helpers import selector

from . import const as c, karty, podklady, vybava as vb

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------- selektory


# Položka rolovátka: ukazuje `label`, ukládá `value`. Jedno jméno pro
# tvar, který si mezi sebou předává půlka formulářů.
Volby = list[selector.SelectOptionDict]

# Pole formuláře: klíčem je `vol.Optional`/`vol.Required`, hodnotou
# výběr nebo validátor.
Pole = dict[Any, Any]


def _ent(domeny: list[str], vic: bool = False,
         trida: list[str] | None = None) -> selector.EntitySelector:
    nastaveni = selector.EntitySelectorConfig(domain=domeny, multiple=vic)
    if trida:
        nastaveni["device_class"] = trida
    return selector.EntitySelector(nastaveni)


def _cislo(min_: float, max_: float, krok: float = 0.5,
           jednotka: str = "°C") -> selector.NumberSelector:
    """Číselné pole. Výchozí jednotka jsou stupně, protože jich je
    nejvíc — u ostatních se musí uvést, jinak se u čísla objeví °C."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=min_, max=max_, step=krok,
            unit_of_measurement=jednotka,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _volba(moznosti: list[str],
           klic: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=moznosti,
            translation_key=klic,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


# ---------------------------------------------------------------- hlavní

SCHEMA_GLOBAL = vol.Schema(
    {
        vol.Required(c.CONF_T_VENKU): _ent(["sensor"], trida=["temperature"]),
        vol.Optional(c.CONF_T_PRUMER): _ent(["sensor"], trida=["temperature"]),
        vol.Optional(c.CONF_T_SEZONA): _ent(["sensor"], trida=["temperature"]),
        vol.Optional(c.CONF_TOPENI_OBNOVA, default=30):
            _cislo(0, 240, 5, "min"),
        vol.Optional(c.CONF_SEZONA_REZIM, default="podle_prumeru"): _volba(
            c.REZIMY_SEZONY, "sezona_rezim"),
        vol.Optional(c.CONF_ZMENA_PODMINEK, default=2.0):
            _cislo(0, 10, 0.5),
        vol.Optional(c.CONF_NEJDRIV_ZNOVU, default=60):
            _cislo(5, 240, 5, "min"),
        vol.Optional(c.CONF_SEZONA_PRAH, default=13.0): _cislo(8, 22),
        vol.Optional(c.CONF_SEZONA_HYSTEREZE, default=1.0): _cislo(0, 5, 0.5),
        vol.Optional(c.CONF_RH_VENKU): _ent(["sensor"], trida=["humidity"]),
        vol.Optional(c.CONF_ZARENI): _ent(["sensor"]),
        vol.Optional(c.CONF_SMOG): _ent(
            ["binary_sensor", "input_boolean", "switch"]),
        vol.Optional(c.CONF_PM25_VENKU): _ent(["sensor"]),
        vol.Optional(c.CONF_PM10_VENKU): _ent(["sensor"]),
        vol.Optional(c.CONF_VITR): _ent(["sensor"]),
        vol.Optional(c.CONF_NARAZ): _ent(["sensor"]),
        vol.Optional(c.CONF_DEST): _ent(["sensor"]),
        vol.Optional(c.CONF_DOMA): _ent(["input_boolean", "binary_sensor", "person"]),
        vol.Optional(c.CONF_DOMA_OBRACENE, default=False):
            selector.BooleanSelector(),
        # Plán: kalendář i týdenní rozvrh umí říct, co platí teď a kdy
        # se to změní, takže se berou oba a klidně víc najednou.
        vol.Optional(c.CONF_PLAN_NIKDO): _ent(["calendar", "schedule"], True),
        vol.Optional(c.CONF_PLAN_VIC): _ent(["calendar", "schedule"], True),
        vol.Optional(c.CONF_PREDVETRAT, default=60):
            _cislo(0, 240, 15, "min"),
        vol.Optional(c.CONF_PRYC_UTLUM, default=0.0): _cislo(0, 3, 0.5),
        vol.Optional(c.CONF_PRYC_PO, default=0.0): _cislo(0, 12, 0.5, "h"),
        vol.Optional(c.CONF_NOC_PREDSTIH, default=60):
            _cislo(0, 240, 15, "min"),
        vol.Optional(c.CONF_ZIMA_PRAH, default=7.0): _cislo(0, 15, 0.5),
        vol.Optional(c.CONF_ZIMA_O_KOLIK, default=1.0):
            _cislo(0, 2, 0.1),
        vol.Optional(c.CONF_ZIMA_NAJEZD, default=2.5): _cislo(0, 8, 0.5),
        vol.Optional(c.CONF_CIL_MIN, default=20.0): _cislo(15, 24),
        vol.Optional(c.CONF_CIL_MAX, default=27.0): _cislo(22, 32),
        vol.Optional(c.CONF_NOC_OD, default="22:00:00"): selector.TimeSelector(),
        vol.Optional(c.CONF_NOC_DO, default="06:30:00"): selector.TimeSelector(),
        vol.Optional(c.CONF_ZPRAVY): _ent(["notify"], True),
        vol.Optional(c.CONF_ZPRAVY_DRUHY,
                     default=["vitr", "dest", "chyba", "souhrn"]):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=c.DRUHY_ZPRAV, multiple=True,
                translation_key="zpravy_druhy",
                mode=selector.SelectSelectorMode.LIST)),
        vol.Optional(c.CONF_SOUHRN_CAS, default="21:00:00"):
            selector.TimeSelector(),
        vol.Optional(c.CONF_NARAZOVE, default=False):
            selector.BooleanSelector(),
        vol.Optional(c.CONF_NARAZOVE_ODSTUP, default=15.0):
            _cislo(2, 30, 0.5),
        vol.Optional(c.CONF_VITR_PRAH, default=7.0): _cislo(3, 30, 0.5, "m/s"),
        vol.Optional(c.CONF_NARAZ_PRAH, default=11.0): _cislo(3, 40, 0.5, "m/s"),
        vol.Optional(c.CONF_VITR_KLID, default=5.0): _cislo(2, 25, 0.5, "m/s"),
        vol.Optional(c.CONF_VITR_KLID_MIN, default=10.0):
            _cislo(0, 120, 1, "min"),
    }
)


class NaPohoduConfigFlow(ConfigFlow, domain=c.DOMAIN):
    """Založení integrace. Jen jednou, zbytek jsou podentity."""

    VERSION = 1

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(c.DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="NaPohodu", data=user_input)
        return self.async_show_form(step_id="user", data_schema=SCHEMA_GLOBAL)

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, entry: ConfigEntry) -> dict[str, Any]:
        if not PODENTITY:
            return {}
        # Pořadí rozhoduje: Home Assistant podle něj řadí jak tlačítka
        # na přidání, tak seznam už založených podpoložek. Od toho,
        # čeho je nejmíň a co se zakládá naposled, po to, čeho je
        # nejvíc — scéna, oblast, skupina, pokoj, klima — ať se
        # stejné věci drží u sebe a nemíchají se mezi sebou.
        return {
            c.PODENTITA_SCENA: ScenaSubentryFlow,
            c.PODENTITA_ZONA: ZonaSubentryFlow,
            c.PODENTITA_SKUPINA: SkupinaSubentryFlow,
            c.PODENTITA_MISTNOST: MistnostSubentryFlow,
            c.PODENTITA_KLIMA: KlimaSubentryFlow,
        }

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return NaPohoduOptionsFlow()


SCHEMA_TESTER = vol.Schema(
    {
        vol.Required(c.CONF_ZALUZIE): _ent(["cover"]),
        vol.Required(c.CONF_SEKVENCE): selector.TextSelector(),
        vol.Optional(c.CONF_TIMEOUT, default=30): _cislo(5, 180, 5, "s"),
    }
)

SCHEMA_STAVY_VYBER = vol.Schema(
    {vol.Required(c.CONF_ZALUZIE): _ent(["cover"])}
)

SCHEMA_STAVY_TEXT = vol.Schema(
    {
        vol.Optional(c.CONF_STAVY_TEXT, default=""): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)
        ),
    }
)

SCHEMA_ULOZENI = vol.Schema(
    {
        vol.Optional(c.CONF_NAZEV_STAVU): selector.TextSelector(),
    }
)


def _poskladej(stare: dict[str, Any], schema: vol.Schema, user_input: dict[str, Any]) -> dict[str, Any]:
    """Výsledek kroku: co formulář poslal, plus to, na co se neptal.

    Vymazané pole se ve výsledku formuláře neobjeví **vůbec** — pozná
    se jen tím, že klíč chybí. Dokud se nové hodnoty jen přisypávaly
    k starým (`update`), vymazané čidlo se vrátilo: formulář ho po
    uložení zase ukázal a integrace podle něj dál počítala. Klíče, na
    které se tenhle krok ptal a nepřišly, se proto zahazují; ostatní
    (z jiných kroků) zůstávají.
    """
    ptal_se = {str(k.schema) for k in schema.schema}
    nove = {k: v for k, v in stare.items() if k not in ptal_se}
    nove.update(user_input)
    return nove


def _global_pro(data: dict[str, Any]) -> vol.Schema:
    """Společné nastavení bez polí, která nemají ke komu patřit.

    Prahy větru bez čidla větru se nikdy neuplatní — ale člověk jimi
    při hledání projde pokaždé. Čidlo samotné zůstává: bez něj by
    nebylo jak ho přidat.

    **Předvětrání se takhle schovat nedá**, i když to tak vypadá.
    Příchody nejdou jen z cizího kalendáře vybraného v nastavení,
    ale i z vlastního kalendáře integrace, kam se události přidávají
    z dashboardu — tedy dlouho potom, co se integrace nastavovala.
    Prázdné pole pro cizí kalendář tedy neznamená, že žádné příchody
    nejsou.

    Zakládací formulář tím neprochází, tam se ta čidla teprve vybírají
    a schovávat co řádek to, co se zrovna vyplnilo, by poskakovalo.
    """
    bez: set[str] = set()
    if not vb.ma_vitr(data):
        bez |= {c.CONF_VITR_PRAH, c.CONF_NARAZ_PRAH,
                c.CONF_VITR_KLID, c.CONF_VITR_KLID_MIN}
    if not bez:
        return SCHEMA_GLOBAL
    return vol.Schema({k: v for k, v in SCHEMA_GLOBAL.schema.items()
                       if str(k.schema) not in bez})


class NaPohoduOptionsFlow(OptionsFlow):
    """Společná nastavení a tester žaluzií."""

    def __init__(self) -> None:
        self._tester: dict[str, Any] = {}
        self._vysledek: dict[str, Any] = {}
        self._zaluzie: str = ""
        self._chyba: str = ""

    async def async_step_init(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=["nastaveni", "tester", "stavy", "karta"]
        )

    async def async_step_nastaveni(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        soucasne = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            # Nastavení se čte jako data překrytá options. Uložení
            # psalo jen do options, takže vymazané čidlo se vracelo
            # z data — ve formuláři i ve výpočtu. Přepisuje se proto
            # obojí naráz.
            nove = _poskladej(
                {**self.config_entry.data, **self.config_entry.options},
                _global_pro(soucasne), user_input)
            self.hass.config_entries.async_update_entry(
                self.config_entry, data=nove, options=nove)
            return self.async_create_entry(data=nove)
        return self.async_show_form(
            step_id="nastaveni",
            data_schema=self.add_suggested_values_to_schema(
                _global_pro(soucasne), soucasne),
        )

    # ------------------------------------------------------------ karta

    async def async_step_karta(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Výběr podoby: jedna karta, nebo celá stránka."""
        return self.async_show_menu(
            step_id="karta",
            menu_options=["karta_jedna", "karta_stranka", "karta_panel"])

    async def async_step_karta_jedna(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._vypis("karta", user_input)

    async def async_step_karta_stranka(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._vypis("stranka", user_input)

    async def async_step_karta_panel(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._vypis("panel", user_input)

    async def _vypis(self, podoba: str,
                     user_input: dict[str, Any] | None = None
                     ) -> ConfigFlowResult:
        """Vypíše hotovou kartu na dashboard.

        Text je v poli, ze kterého se dá vybrat a zkopírovat. Vkládat ho
        za uživatele nechceme — dashboard si kreslí sám a přepsat mu ho
        by bylo drzé.
        """
        # Zaškrtávátka se vyhodnotí a karta se vygeneruje znovu —
        # krok se tím nezavře, takže jde ubírat a přidávat, dokud to
        # nesedí. Zavřít ho jde tlačítkem Zpět.
        bloky = set(karty.BLOKY)
        if user_input is not None:
            bloky = {b for b in karty.BLOKY if user_input.get(b, True)}


        p = podklady.podklady(self.config_entry.subentries.values(),
                              self.hass.states.get)
        mistnosti, oblasti = p.pop("mistnosti"), p.pop("oblasti")

        g = {**self.config_entry.data, **self.config_entry.options}
        try:
            text = karty.dashboard(
                mistnosti, oblasti,
                lambda e: self.hass.states.get(e) is not None,
                bloky=bloky, venku=g.get(c.CONF_T_VENKU),
                podoba=podoba, **p)
        except Exception as e:  # pragma: no cover
            # Chyba v generování nesmí položit celý dialog nastavení.
            _LOGGER.exception("NaPohodu: kartu se nepodařilo poskládat")
            text = f"# Kartu se nepodařilo poskládat: {e}"

        return self.async_show_form(
            step_id={"karta": "karta_jedna", "stranka": "karta_stranka",
                     "panel": "karta_panel"}[podoba],
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({
                    vol.Optional(c.CONF_KARTA_YAML, default=""):
                        selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)),
                    **{vol.Optional(b, default=True):
                       selector.BooleanSelector() for b in karty.BLOKY},
                }),
                {c.CONF_KARTA_YAML: text,
                 **{b: b in bloky for b in karty.BLOKY}},
            ),
            description_placeholders={
                "pocet": str(len(mistnosti)),
                "oblasti": str(len(oblasti)),
            },
        )

    # ------------------------------------------------------------ stavy

    async def async_step_stavy(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Výběr žaluzie, jejíž stavy se budou upravovat."""
        if user_input is not None:
            self._zaluzie = user_input[c.CONF_ZALUZIE]
            return await self.async_step_stavy_text()
        return self.async_show_form(
            step_id="stavy", data_schema=SCHEMA_STAVY_VYBER
        )

    async def async_step_stavy_text(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Všechny stavy jedné žaluzie jako text, po řádcích."""
        from .services import nacti_stavy, uloz_hromadne
        from . import sekvence as sq

        chyby = {}
        if user_input is not None:
            vysledek = await uloz_hromadne(
                self.hass, self._zaluzie, user_input.get(c.CONF_STAVY_TEXT, "")
            )
            if vysledek.get("povedlo_se"):
                return await self.async_step_init()
            chyby["base"] = "sekvence"
            self._chyba = vysledek.get("chyba", "")

        text = user_input.get(c.CONF_STAVY_TEXT) if user_input else \
            sq.do_textu(nacti_stavy(self.hass, self._zaluzie))

        return self.async_show_form(
            step_id="stavy_text",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA_STAVY_TEXT, {c.CONF_STAVY_TEXT: text}
            ),
            errors=chyby,
            description_placeholders={
                "zaluzie": self._zaluzie,
                "chyba": getattr(self, "_chyba", ""),
            },
        )

    # ------------------------------------------------------------ tester

    async def async_step_tester(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Vyzkouší posloupnost na skutečné žaluzii a ukáže, co se stalo."""
        if user_input is not None:
            self._tester = dict(user_input)
            from .services import proved_sekvenci

            self._vysledek = await proved_sekvenci(
                self.hass,
                user_input[c.CONF_ZALUZIE],
                user_input[c.CONF_SEKVENCE],
                float(user_input.get(c.CONF_TIMEOUT, 30)),
            )
            return await self.async_step_vysledek()

        return self.async_show_form(
            step_id="tester",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA_TESTER, self._tester
            ),
        )

    async def async_step_vysledek(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ukáže výsledek a nechá rozhodnout, co dál.

        Uložit jde jen povedený pokus — u chyby by to nemělo smysl.
        """
        v = self._vysledek
        if v.get("povedlo_se"):
            volby = ["ulozit", "znovu", "hotovo"]
        else:
            volby = ["znovu", "hotovo"]

        return self.async_show_menu(
            step_id="vysledek",
            menu_options=volby,
            description_placeholders={"shrnuti": self._shrnuti()},
        )

    def _shrnuti(self) -> str:
        v = self._vysledek
        if not v.get("povedlo_se"):
            return f"Nepovedlo se: {v.get('chyba')}"
        return (
            f"Hotovo za {v.get('trvani_s')} s.\n\n"
            f"Poloha před: {v.get('poloha_pred')} %\n"
            f"Poloha po: {v.get('poloha_po')} %\n"
            f"Provedeno: {', '.join(v.get('provedeno') or [])}\n\n"
            f"Podívej se z okna. Když lamely vypadají, jak mají, ulož to."
        )

    async def async_step_znovu(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Zpět na tester s předvyplněnou posloupností."""
        return await self.async_step_tester()

    async def async_step_hotovo(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_init()

    async def async_step_ulozit(self,
            user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            nazev = (user_input.get(c.CONF_NAZEV_STAVU) or "").strip()
            if nazev:
                from .services import uloz_stav_stineni

                await uloz_stav_stineni(
                    self.hass, self._tester[c.CONF_ZALUZIE], nazev,
                    self._vysledek.get("sekvence")
                    or self._tester[c.CONF_SEKVENCE],
                )
                return await self.async_step_init()
        from .services import nacti_stavy

        jmena = list(nacti_stavy(self.hass, self._tester[c.CONF_ZALUZIE]))
        return self.async_show_form(
            step_id="ulozit",
            data_schema=vol.Schema({
                vol.Required(c.CONF_NAZEV_STAVU): _stav_vyber(jmena),
            }),
            description_placeholders={
                "sekvence": self._vysledek.get("sekvence", ""),
            },
        )


# ---------------------------------------------------------------- místnost

def _stav_vyber(nazvy: list[str]) -> selector.SelectSelector:
    """Nabídne už uložené stavy, ale nechá napsat i nový."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=sorted(nazvy), custom_value=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _schema_mistnost() -> vol.Schema:
    """Co místnost má: čidla a zařízení. Bez tohohle kroku integrace neví, co ovládat."""
    return vol.Schema(
    {
        # --- Místnost ---
        vol.Required(c.CONF_NAZEV): selector.TextSelector(),
        vol.Optional(c.CONF_PORADI, default=0): _cislo(0, 99, 1, ""),
        # --- Čidla v místnosti ---
        vol.Optional(c.CONF_TEPLOTY): _ent(["sensor"], True, ["temperature"]),
        vol.Optional(c.CONF_CO2): _ent(["sensor"], True),
        vol.Optional(c.CONF_PM25): _ent(["sensor"], True),
        vol.Optional(c.CONF_PM10): _ent(["sensor"], True),
        vol.Optional(c.CONF_PM_PLATNY): _ent(["binary_sensor", "switch"]),
        vol.Optional(c.CONF_RH_VNITRNI): _ent(["sensor"], trida=["humidity"]),
        # --- Venkovní čidla, když se liší od zbytku bytu ---
        vol.Optional(c.CONF_T_VENKU_M): _ent(["sensor"], trida=["temperature"]),
        vol.Optional(c.CONF_RH_VENKU_M): _ent(["sensor"], trida=["humidity"]),
        # --- Okno ---
        vol.Optional(c.CONF_OKNA): _ent(["cover"], True),
        vol.Optional(c.CONF_KONTAKT_M): _ent(["binary_sensor"], True),
        vol.Optional(c.CONF_ZDROJ_OKENNIHO_M, default="nase_otevreni"): _volba(
            c.ZDROJ_OKENNIHO, "zdroj_okenniho"),
        vol.Optional(c.CONF_VYNUCENO_M): _ent(
            ["input_boolean", "switch", "binary_sensor"], True),
        vol.Optional(c.CONF_VETRAT): _ent(
            ["input_boolean", "switch", "binary_sensor"], True),
        vol.Optional(c.CONF_ZASKLENI, default="dvojsklo"): _volba(
            list(c.ZASKLENI_PODIL), "zaskleni"),
        # --- Topení a stínění ---
        vol.Optional(c.CONF_CLIMATE): _ent(["climate"], True),
        vol.Optional(c.CONF_ZALUZIE): _ent(["cover"], True),
        vol.Optional(c.CONF_AZIMUT, default=180): _cislo(0, 359, 1, "°"),
        # --- Pomocníci ---
        vol.Optional(c.CONF_CISTICKA): _ent(
            ["fan", "switch", "input_boolean"], True),
        vol.Optional(c.CONF_ZVLHCOVAC): _ent(
            ["humidifier", "switch", "fan", "input_boolean"], True),
        # --- Světelný indikátor CO2 ---
        vol.Optional(c.CONF_INDIKATOR): _ent(["light"]),
        vol.Optional(c.CONF_INDIKATOR_AL): _adaptive_lighting(),
    }
)


def _adaptive_lighting() -> selector.EntitySelector:
    """Přepínač Adaptive Lighting. Nabízí jen jeho přepínače, jinak by
    se v seznamu ztratil mezi všemi ostatními."""
    return selector.EntitySelector(selector.EntitySelectorConfig(
        domain=["switch"], integration="adaptive_lighting"))

def _schema_chovani(mistnosti: Volby | None = None,
                    data: dict[str, Any] | None = None,
                    v_zone: bool = False) -> vol.Schema:
    """Jak se to má chovat.

    Všechno má rozumnou výchozí hodnotu, takže se tím dá při zakládání
    proklikat. Z `data` se bere, co místnost doopravdy má: ptát se na
    chování stínění tam, kde žádná žaluzie není, znamená proklikat se
    desítkami polí, ze kterých polovina nic nedělá.

    Pole pro přiřazení zařízení jsou jinde, v základním kroku, takže
    se tímhle nedá zabouchnout dveře — zařízení jde přidat vždycky
    a jeho nastavení se objeví hned potom.
    """
    d = data or {}
    vse = data is None
    # Co má v místnosti význam, ví `vybava` — tím samým pravidlem se
    # řídí i zakládání entit a úklid registru. Kdyby si to tenhle
    # formulář rozhodoval sám, rozešlo by se to: nastavení by se ptalo
    # na útlum, který nemá čím topit, a dashboard by na něj neměl
    # šoupátko.
    v = vb.vlastnosti(d, v_zone, vse=vse)
    ma_okna = v[vb.OKNA]
    ma_zaluzie = v[vb.ZALUZIE]
    ma_zvlhcovac = v[vb.ZVLHCOVAC]
    ma_prach = v[vb.PRACH]
    ma_topeni = v[vb.TOPENI]
    vetra_se_tu = v[vb.VETRA_SE]
    ma_indikator = v[vb.INDIKATOR]

    # Klíče schématu jsou `vol.Optional`/`vol.Required`, ne text.
    def kdyz(podminka: bool, pole: Pole) -> Pole:
        return pole if podminka else {}

    return vol.Schema(
    {
        **kdyz(ma_okna, {
            # --- Časování oken ---
            # Bez vlastního okna není co načasovat: místnost v zóně si
            # říká o vyvětrání prahy níž, ne dobou projezdu pohonu.
            vol.Optional(c.CONF_PROJEZD_M, default=120):
                _cislo(10, 600, 10, "s"),
            vol.Optional(c.CONF_MIN_DRZENI, default=20):
                _cislo(1, 120, 1, "min"),
            vol.Optional(c.CONF_NARAZOVE_MAX, default=30):
                _cislo(5, 120, 5, "min"),
            vol.Optional(c.CONF_RUCNI_KLID, default=30):
                _cislo(0, 240, 5, "min"),
        }),
        **kdyz(vetra_se_tu, {
            # --- Vzduch: CO2 ---
            vol.Optional(c.CONF_CO2_OTEVRIT, default=800):
                _cislo(500, 2000, 25, "ppm"),
            vol.Optional(c.CONF_CO2_ZAVRIT, default=650):
                _cislo(400, 1500, 25, "ppm"),
            vol.Optional(c.CONF_CO2_NOC, default=1000):
                _cislo(600, 2000, 25, "ppm"),
            vol.Optional(c.CONF_CO2_NOC_KRIZE, default=1250):
                _cislo(800, 2500, 25, "ppm"),
        }),
        **kdyz(ma_indikator, {
            # --- Světelný indikátor CO2 ---
            vol.Optional(c.CONF_INDIKATOR_NABEH, default=55):
                _cislo(0, 300, 5, "ppm"),
        }),
        **kdyz(ma_prach, {
            # --- Vzduch: prach ---
            vol.Optional(c.CONF_PM_SPATNE, default=35):
                _cislo(10, 100, 1, "µg/m³"),
            vol.Optional(c.CONF_PM_CISTO, default=20):
                _cislo(5, 60, 1, "µg/m³"),
            vol.Optional(c.CONF_CISTICKA_OD, default=35):
                _cislo(5, 100, 1, "µg/m³"),
        }),
        # Odchylka od cíle platí všude: posouvá cílovou teplotu,
        # ať se v místnosti větrá nebo ne.
        vol.Optional(c.CONF_ODCHYLKA, default=0.0): _cislo(-5, 5, 0.5),
        **kdyz(vetra_se_tu, {
            # --- Teplota: pásmo kolem cíle ---
            vol.Optional(c.CONF_HYST_DEN_OTEVRIT, default=2.5):
                _cislo(0, 8, 0.5),
            vol.Optional(c.CONF_HYST_DEN_ZAVRIT, default=1.0):
                _cislo(0, 8, 0.5),
            vol.Optional(c.CONF_HYST_NOC_OTEVRIT, default=2.5):
                _cislo(0, 8, 0.5),
            vol.Optional(c.CONF_HYST_NOC_ZAVRIT, default=1.0):
                _cislo(0, 8, 0.5),
            # --- Teplota: kdy má větrání smysl ---
            vol.Optional(c.CONF_REZERVA_VENKU, default=2.0):
                _cislo(0, 8, 0.5),
            vol.Optional(c.CONF_CHLAZENI_MIN_VENKU, default=7.0):
                _cislo(-20, 10, 0.5),
            vol.Optional(c.CONF_MEZ_DOLNI, default=18.0):
                _cislo(10, 24, 0.5),
            vol.Optional(c.CONF_MEZ_HORNI, default=27.0):
                _cislo(22, 35, 0.5),
        }),
        **kdyz(vetra_se_tu, {
            # --- Kdy se smí větrat ---
            vol.Optional(c.CONF_PRO_POHODU, default=True):
                selector.BooleanSelector(),
            vol.Optional(c.CONF_I_KDYZ_NIKDO, default=False):
                selector.BooleanSelector(),
            vol.Optional(c.CONF_OCHOTA, default="normalne"): _volba(
                c.OCHOTA_VETRAT, "ochota_vetrat"),
            vol.Optional(c.CONF_DEST_PRAH, default=0.3):
                _cislo(0, 20, 0.1, "mm/h"),
        }),
        **kdyz(ma_topeni, {
            # --- Topení ---
            vol.Optional(c.CONF_TOPIT_PRI_OKNU, default="nechat"): _volba(
                c.PRI_OKNU, "topit_pri_oknu"),
            vol.Optional(c.CONF_UTLUM, default=16.0): _cislo(5, 20),
            vol.Optional(c.CONF_PRYC_UTLUM, default=0.0): _cislo(0, 3, 0.5),
            vol.Optional(c.CONF_PRYC_PO, default=0.0):
                _cislo(0, 12, 0.5, "h"),
            vol.Optional(c.CONF_NOC_POSUN, default=0.0): _cislo(-5, 5, 0.5),
            vol.Optional(c.CONF_SEZONU_RIDI_HLAVICE, default=True):
                selector.BooleanSelector(),
            vol.Optional(c.CONF_ZNACKA_OKNO, default=5.5):
                _cislo(4, 12, 0.1),
            vol.Optional(c.CONF_ZNACKA_MIMO, default=7.7):
                _cislo(4, 15, 0.1),
            vol.Optional(c.CONF_ODVZDUSNENI_H, default=24):
                _cislo(0, 96, 1, "h"),
            vol.Optional(c.CONF_ODVZDUSNENI_T, default=28.0):
                _cislo(22, 32),
        }),
        **kdyz(ma_zaluzie, {
            # --- Stínění ---
            vol.Optional(c.CONF_STINENI_PREDSTIH, default=0.0):
                _cislo(0, 5, 0.5),
            vol.Optional(c.CONF_KLID_STINENI_MIN, default=15):
                _cislo(1, 120, 1, "min"),
            vol.Optional(c.CONF_RUCNI_KLID_ZALUZIE, default=120):
                _cislo(0, 480, 5, "min"),
        }),
        **kdyz(ma_zvlhcovac, {
            # --- Zvlhčovač ---
            vol.Optional(c.CONF_RH_MIN, default=38.0):
                _cislo(20, 55, 1, "%"),
            vol.Optional(c.CONF_RH_MAX, default=60.0):
                _cislo(40, 80, 1, "%"),
            vol.Optional(c.CONF_ZVLHCOVAC_KDY, default="vzdy"): _volba(
                c.ZVLHCOVAC_KDY, "zvlhcovac_kdy"),
            vol.Optional(c.CONF_ZVLHCOVAC_VE_SPANKU, default=True):
                selector.BooleanSelector(),
            vol.Optional(c.CONF_VLHKOST_DOSAH, default="byt"): _volba(
                c.DOSAHY, "dosah"),
            vol.Optional(c.CONF_VLHKOST_MISTNOSTI): _vyber(mistnosti or []),
        }),
        **kdyz(ma_prach, {
            vol.Optional(c.CONF_PRACH_DOSAH, default="byt"): _volba(
                c.DOSAHY, "dosah"),
            vol.Optional(c.CONF_PRACH_MISTNOSTI): _vyber(mistnosti or []),
        }),
    }
)


SCHEMA_PRITOMNOST = vol.Schema(
    {
        vol.Optional(c.CONF_ZDROJ_OBSAZENOSTI, default="vzdy"): _volba(
            ["vzdy", "cidlo", "spanek", "cidlo_nebo_spanek", "nikdy"],
            "zdroj_obsazenosti",
        ),
        vol.Optional(c.CONF_SPANEK): _ent(["input_boolean", "binary_sensor"]),
        vol.Optional(c.CONF_PRITOMNOST): _ent(["binary_sensor"]),
        vol.Optional(c.CONF_PRITOMNOST_OBRACENE, default=False):
            selector.BooleanSelector(),
        # Plán místnosti. Přebíjí plán bytu a hodí se tam, kde nejsou
        # čidla a obsazenost se mění po týdnech.
        vol.Optional(c.CONF_PLAN_OBSAZENO): _ent(["calendar", "schedule"], True),
        vol.Optional(c.CONF_PLAN_PRAZDNO): _ent(["calendar", "schedule"], True),
        vol.Optional(c.CONF_DOBEH, default=30): _cislo(0, 240, 5, "min"),
        vol.Optional(c.CONF_MAX_STARI, default=6): _cislo(1, 48, 1, "h"),
        vol.Optional(c.CONF_STINENI_PRYC, default="nic"): _volba(
            ["nic", "roztahnout", "zatahnout"], "stineni_pryc"
        ),
    }
)

SCHEMA_INDICIE = vol.Schema(
    {
        vol.Optional(c.CONF_INDICIE_STAV): _ent(
            ["media_player", "light", "switch", "binary_sensor"], True
        ),
        vol.Optional(c.CONF_INDICIE_VYKON): _ent(["sensor"], True),
        vol.Optional(c.CONF_PRAH_VYKONU, default=15.0): _cislo(1, 500, 1, "W"),
        vol.Optional(c.CONF_INDICIE_DOBEH, default=10): _cislo(0, 120, 5, "min"),
    }
)


def _zkontroluj_prahy(data: dict[str, Any]) -> dict[str, Any]:
    """Prahy musí jít vzestupně, jinak dávají nesmysl.

    Zavírací práh nad otevíracím obrátí mrtvou zónu naruby: okno by se
    otevřelo a hned zavřelo. Noční práh pod denním by znamenal, že se
    v noci větrá ochotněji než přes den.
    """
    chyby = {}
    otevrit = data.get(c.CONF_CO2_OTEVRIT)
    zavrit = data.get(c.CONF_CO2_ZAVRIT)
    noc = data.get(c.CONF_CO2_NOC)
    krize = data.get(c.CONF_CO2_NOC_KRIZE)

    if otevrit is not None and zavrit is not None and zavrit >= otevrit:
        chyby[c.CONF_CO2_ZAVRIT] = "zavrit_nad_otevrit"
    if otevrit is not None and noc is not None and noc < otevrit:
        chyby[c.CONF_CO2_NOC] = "noc_pod_dnem"
    if noc is not None and krize is not None and krize <= noc:
        chyby[c.CONF_CO2_NOC_KRIZE] = "krize_pod_noci"
    return chyby


class MistnostSubentryFlow(ConfigSubentryFlow):
    """Přidání a úprava místnosti. Tři kroky, ať formulář není nekonečný."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._uprava = False        # rozlišuje přidání od úpravy

    def _platne(self, pod_id: str, ulozene: dict[str, Any]) -> dict[str, Any]:
        """Hodnoty, které právě platí — ne ty naposledy uložené.

        Posuvník na dashboardu zapisuje do běžící paměti, formulář čte
        uloženou konfiguraci. Bez tohohle by každý ukazoval něco jiného
        a nebylo by poznat, co platí.
        """
        # Celé je to jen pohodlí navíc. Když se k běžícím hodnotám
        # nedostaneme, formulář to nesmí položit — ukáže se prostě to,
        # co je uložené.
        try:
            from .number import MISTNOST

            k = self._get_entry().runtime_data
            aktualni = dict(ulozene)
            for posuvnik in MISTNOST:
                hodnota = k.hodnoty.get((pod_id, posuvnik.klic))
                if hodnota is not None:
                    aktualni[posuvnik.klic] = hodnota
            return aktualni
        except Exception:  # pragma: no cover
            _LOGGER.debug("NaPohodu: běžící hodnoty nejsou k dispozici",
                          exc_info=True)
            return ulozene

    def _stavy(self) -> list[str]:
        """Jména stavů uložených u kterékoli žaluzie, pro nabídku."""
        try:
            from .services import vsechna_jmena_stavu

            return vsechna_jmena_stavu(self.hass)
        except Exception:  # pragma: no cover
            return []

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self.async_step_zaklad(user_input)

    async def async_step_zaklad(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        chyby = {}
        if user_input is not None:
            chyby = _zkontroluj_prahy(user_input)
            if not chyby:
                self._data = _poskladej(
                    self._data, _schema_mistnost(), user_input)
                return await self.async_step_chovani()
        return self.async_show_form(
            step_id="zaklad",
            data_schema=self.add_suggested_values_to_schema(
                _schema_mistnost(), user_input or {}),
            errors=chyby)

    async def async_step_chovani(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Druhý krok: jak se to má chovat. Dá se proklikat."""
        chyby = {}
        if user_input is not None:
            chyby = _zkontroluj_prahy({**self._data, **user_input})
            if not chyby:
                self._data = _poskladej(
                    self._data,
                    _schema_chovani(self._ostatni_mistnosti(),
                                    self._data, self._je_v_zone()),
                    user_input)
                return await self.async_step_stineni()
        return self.async_show_form(
            step_id="chovani",
            data_schema=self.add_suggested_values_to_schema(
                _schema_chovani(self._ostatni_mistnosti(),
                                self._data, self._je_v_zone()),
                user_input or {}),
            errors=chyby)

    def _ostatni_mistnosti(self) -> Volby:
        """Místnosti k výběru dosahu. Ukládá se identifikátor, aby
        přejmenování odkaz nerozbilo."""
        vstup = self._get_entry()
        return [{"value": pod.subentry_id, "label": pod.title}
                for pod in vstup.subentries.values()
                if pod.subentry_type == c.PODENTITA_MISTNOST]

    def _je_v_zone(self) -> bool:
        """Patří tahle místnost do nějaké oblasti?

        Místnost bez vlastního okna, ale v oblasti s místností, která
        okno má, si o vyvětrání řekne sousedovi — a kdy, to určují
        právě její prahy CO2 a pásmo kolem cíle. Schovat je takové
        místnosti by znamenalo vzít jí jediný způsob, jak se vyjádřit.

        Zakládaná místnost ještě v žádné oblasti být nemůže, takže se
        jí ta pole objeví, až ji do oblasti přidáš a nastavení
        otevřeš znovu.
        """
        muj = getattr(self, "_pod_id", None) or (
            self._get_reconfigure_subentry().subentry_id
            if self.source == "reconfigure" else None)
        if not muj:
            return False
        return vb.je_v_zone(self._get_entry().subentries.values(), muj)

    def _jmeno_zaluzie(self, eid: str, poradi: int) -> str:
        """Čitelné jméno žaluzie pro popisky polí."""
        st = self.hass.states.get(eid)
        jmeno = (st.attributes.get("friendly_name") if st else None) or eid
        return f"{poradi + 1}. {jmeno}"

    def _klice_stineni(
            self,
            zaluzie: list[str]) -> dict[str, tuple[str, str, str]]:
        """Popisky polí a co za nimi je.

        Klíč pole je zároveň jeho popiskem — Home Assistant umí přeložit
        jen názvy známé předem, a tyhle vznikají podle toho, jaké
        žaluzie v místnosti jsou. Text proto musí dávat smysl sám o sobě.
        """
        ROLE = (("zastinit", "stav pro zastínění"),
                ("odstinit", "stav pro odclonění"),
                ("soukromi", "stav pro soukromí"),
                ("pryc", "stav při prázdném bytě"),
                ("vychozi", "výchozí stav"))
        CHOVANI = (("rezim", "kdy smí automatika hýbat"),
                   ("soukromi_kdy", "kdy zatáhnout kvůli soukromí"),
                   ("vychozi_kdy", "kdy vrátit do výchozího stavu"))

        klice = {}
        for i, z in enumerate(zaluzie):
            jmeno = self._jmeno_zaluzie(z, i)
            for role, popis in ROLE:
                klice[f"{jmeno} — {popis}"] = (z, "role", role)
            for co, popis in CHOVANI:
                klice[f"{jmeno} — {popis}"] = (z, "chovani", co)
        return klice

    async def async_step_stineni(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ke každé žaluzii se přiřadí, který její stav plní kterou roli.

        Dvě žaluzie v jednom pokoji můžou mít stavy pojmenované jinak,
        proto se nabízejí jen ty, které daná žaluzie skutečně má.
        """
        zaluzie = self._data.get(c.CONF_ZALUZIE) or []
        if not zaluzie:
            self._data.pop(c.CONF_STINENI_MAPA, None)
            return await self._dal()

        if user_input is not None:
            # Klíč pole je pořadí žaluzie, ne její entity_id — do názvů
            # polí patří co nejmíň a entity_id se v nich dá poškodit.
            mapa: dict[str, dict[str, Any]] = {}
            chovani: dict[str, dict[str, Any]] = {}
            klice = self._klice_stineni(zaluzie)
            for popisek, hodnota in user_input.items():
                if popisek not in klice:
                    continue
                z, druh, co = klice[popisek]
                if druh == "role":
                    if hodnota:
                        mapa.setdefault(z, {})[co] = hodnota
                elif co == "rezim":
                    chovani.setdefault(z, {})[c.CONF_STINENI_REZIM] = hodnota
                elif co == "soukromi_kdy":
                    chovani.setdefault(z, {})[c.CONF_SOUKROMI_KDY] = hodnota
                elif co == "vychozi_kdy" and hodnota:
                    chovani.setdefault(z, {})[c.CONF_VYCHOZI_KDY] = hodnota
            self._data[c.CONF_STINENI_MAPA] = mapa
            self._data[c.CONF_STINENI_CHOVANI] = chovani
            return await self._dal()

        from .services import nacti_stavy

        ulozene = self._data.get(c.CONF_STINENI_MAPA) or {}
        chovani = self._data.get(c.CONF_STINENI_CHOVANI) or {}
        predvyplnit: dict[str, str] = {}
        pole = {}
        stavy_zaluzie = {z: sorted(nacti_stavy(self.hass, z))
                         for z in zaluzie}

        for popisek, (z, druh, co) in self._klice_stineni(zaluzie).items():
            vlastni = chovani.get(z) or {}
            if druh == "role":
                pole[vol.Optional(popisek)] = _stav_vyber(stavy_zaluzie[z])
                drive = ulozene.get(z)
                if isinstance(drive, dict) and drive.get(co):
                    predvyplnit[popisek] = drive[co]
                elif ulozene.get(f"{z}|{co}"):
                    predvyplnit[popisek] = ulozene[f"{z}|{co}"]
            elif co == "rezim":
                pole[vol.Optional(popisek)] = _volba(
                    c.REZIMY_STINENI, "stineni_rezim")
                predvyplnit[popisek] = vlastni.get(
                    c.CONF_STINENI_REZIM, "vzdy")
            elif co == "soukromi_kdy":
                pole[vol.Optional(popisek)] = _volba(
                    c.SOUKROMI_KDY, "soukromi_kdy")
                predvyplnit[popisek] = vlastni.get(
                    c.CONF_SOUKROMI_KDY, "nikdy")
            else:
                pole[vol.Optional(popisek)] = selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=c.SPOUSTECE_VYCHOZIHO, multiple=True,
                        translation_key="vychozi_kdy",
                        mode=selector.SelectSelectorMode.LIST))
                if vlastni.get(c.CONF_VYCHOZI_KDY) is not None:
                    predvyplnit[popisek] = vlastni[c.CONF_VYCHOZI_KDY]

        return self.async_show_form(
            step_id="stineni",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(pole), predvyplnit
            ),
            description_placeholders={"zaluzie": ", ".join(zaluzie)},
        )

    async def _dal(self) -> SubentryFlowResult:
        """Po stavech žaluzií: při přidávání pokračuj, při úpravě ulož."""
        if not self._uprava:
            return await self.async_step_pritomnost()
        return self.async_update_and_abort(
            self._get_entry(),
            self._get_reconfigure_subentry(),
            data=self._data,
            title=self._data[c.CONF_NAZEV],
        )

    async def async_step_pritomnost(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self._data = _poskladej(
                self._data, SCHEMA_PRITOMNOST, user_input)
            return await self.async_step_indicie()
        return self.async_show_form(
            step_id="pritomnost", data_schema=SCHEMA_PRITOMNOST
        )

    async def async_step_indicie(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self._data = _poskladej(self._data, SCHEMA_INDICIE, user_input)
            return self.async_create_entry(
                title=self._data[c.CONF_NAZEV], data=self._data
            )
        return self.async_show_form(step_id="indicie", data_schema=SCHEMA_INDICIE)

    async def async_step_reconfigure(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        self._uprava = True
        pod = self._get_reconfigure_subentry()
        chyby = {}
        if user_input is not None:
            chyby = _zkontroluj_prahy(user_input)
            if not chyby:
                # Jeden formulář se ptá na všechny čtyři kroky naráz,
                # takže vymazané pole se pozná jen chybějícím klíčem.
                self._data = _poskladej(
                    self._data,
                    _schema_mistnost()
                    .extend(_schema_chovani(
                        self._ostatni_mistnosti(), self._data,
                        self._je_v_zone()).schema)
                    .extend(SCHEMA_PRITOMNOST.schema)
                    .extend(SCHEMA_INDICIE.schema),
                    user_input)
                # žaluzie mohly přibýt, projde se i krok se stavy
                return await self.async_step_stineni()
        self._data = dict(self._get_reconfigure_subentry().data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_mistnost()
                .extend(_schema_chovani(
                    self._ostatni_mistnosti(), self._data,
                    self._je_v_zone()).schema)
                .extend(SCHEMA_PRITOMNOST.schema)
                .extend(SCHEMA_INDICIE.schema),
                {**self._platne(pod.subentry_id, self._data),
                 **(user_input or {})},
            ),
            errors=chyby,
        )


# ---------------------------------------------------------------- zóna

def _vyber(
        polozky: list[selector.SelectOptionDict]) -> selector.SelectSelector:
    """Ukazuje jméno, ukládá identifikátor. Přejmenování pak odkaz nerozbije."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=polozky or [],
            multiple=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _schema_zona(mistnosti: Volby, sousedi: Volby | None = None) -> vol.Schema:
    """Oblast je jen propojení místností. Okna a prahy patří místnostem."""
    return vol.Schema(
        {
            vol.Required(c.CONF_NAZEV): selector.TextSelector(),
            vol.Required(c.CONF_MISTNOSTI): _vyber(mistnosti),
            vol.Optional(c.CONF_SOUSEDI): _vyber(sousedi or []),
            vol.Optional(c.CONF_DVERE): _ent(["binary_sensor"], True),
        }
    )


class ZonaSubentryFlow(ConfigSubentryFlow):
    """Zóna je jedno okno a místnosti, které jím dýchají."""

    def _seznam(self, typ: str, krome: str | None = None) -> Volby:
        try:
            entry = self._get_entry()
        except Exception:  # pragma: no cover - starší API
            return []
        return [{"value": p.subentry_id, "label": p.title}
                for p in entry.subentries.values()
                if p.subentry_type == typ and p.subentry_id != krome]

    def _zony(self) -> Volby:
        """Možní sousedé: jiné oblasti i místnosti bez oblasti.

        Místnost, která oblast nepotřebuje, musí jít taky vybrat —
        jinak by ložnice, co stojí sama, nemohla nikoho zastoupit.
        """
        try:
            sam = self._get_reconfigure_subentry().subentry_id
        except Exception:  # pragma: no cover
            sam = None
        polozky = self._seznam(c.PODENTITA_ZONA, krome=sam)
        obsazene = set(self._obsazene(krome=sam))
        for m in self._seznam(c.PODENTITA_MISTNOST):
            if m["value"] not in obsazene:
                polozky.append({"value": m["value"],
                                "label": f"{m['label']} (samostatná)"})
        return polozky

    def _mistnosti(self) -> Volby:
        return self._seznam(c.PODENTITA_MISTNOST)

    def _obsazene(self, krome: str | None = None) -> dict[str, str]:
        """Místnosti, které už patří jiné zóně."""
        try:
            entry = self._get_entry()
        except Exception:  # pragma: no cover
            return {}
        mapa = {}
        for q in entry.subentries.values():
            if q.subentry_type != c.PODENTITA_ZONA or q.subentry_id == krome:
                continue
            for m in (q.data.get(c.CONF_MISTNOSTI) or []):
                mapa[m] = q.title
        return mapa

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        chyby = {}
        if user_input is not None:
            kolize = [m for m in (user_input.get(c.CONF_MISTNOSTI) or [])
                      if m in self._obsazene()]
            if kolize:
                chyby["base"] = "mistnost_uz_ma_zonu"
            else:
                return self.async_create_entry(
                    title=user_input[c.CONF_NAZEV], data=user_input
                )
        return self.async_show_form(
            step_id="user",
            data_schema=_schema_zona(self._mistnosti(), self._zony()),
            errors=chyby,
        )

    async def async_step_reconfigure(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        pod = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_entry(), pod, data=user_input,
                title=user_input[c.CONF_NAZEV],
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_zona(self._mistnosti(), self._zony()), pod.data
            ),
        )


# ---------------------------------------------------------------- klima

def _schema_klima(mistnosti: Volby) -> vol.Schema:
    """Sdílená klimatizace na celý byt.

    Vnitřní jednotka v každé místnosti sem nepatří — tu zadáš u té
    místnosti a řídí se sama. Tady je jen jednotka, která obsluhuje víc
    místností a musí se rozhodnout, komu vyhoví.
    """
    jmena: Volby = [{"value": m["value"], "label": m["label"]}
                    for m in mistnosti]
    return vol.Schema(
        {
            vol.Required(c.CONF_NAZEV): selector.TextSelector(),
            vol.Required(c.CONF_KLIMA_ENTITA): _ent(["climate"]),
            vol.Optional(c.CONF_KLIMA_UMI, default="chlazeni"): _volba(
                c.UMI_KLIMA, "klima_umi"),
            vol.Optional(c.CONF_KLIMA_V_POKOJI): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=jmena, mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Optional(c.CONF_KLIMA_POKOJE): _vyber(jmena),
            vol.Optional(c.CONF_KLIMA_CHLADIT_OD, default=1.0):
                _cislo(0.5, 5, 0.5),
            vol.Optional(c.CONF_KLIMA_TOPIT_OD, default=1.0):
                _cislo(0.5, 5, 0.5),
            vol.Optional(c.CONF_KLIMA_UTLUM_CHLAZENI, default=28.0):
                _cislo(22, 32),
            vol.Optional(c.CONF_KLIMA_UTLUM_TOPENI, default=16.0):
                _cislo(8, 20),
            vol.Optional(c.CONF_KLIMA_SUSIT_OD, default=0):
                _cislo(0, 80, 1, "%"),
            vol.Optional(c.CONF_KLIMA_DLOUHA): _ent(
                ["input_boolean", "switch", "binary_sensor"]),
            vol.Optional(c.CONF_KLIMA_DLOUHA_H, default=24):
                _cislo(2, 168, 1, "h"),
        }
    )


def _schema_skupina(mistnosti: Volby) -> vol.Schema:
    """Skupina místností: společné plánování a společná obsazenost.

    Není to zóna — vzduch se v ní nesdílí a větrání se podle ní
    nerozhoduje. Slouží k tomu, aby se jedna událost dala zadat celému
    patru místo každé místnosti zvlášť, a aby se celé patro dalo
    jedním čidlem označit za prázdné.

    To čidlo smí obsazenost jen ubrat: co místnost vidí sama, skupina
    nepřebije. Jinak by stačil jeden ztuhlý senzor a vychladl by pokoj,
    ve kterém někdo sedí.
    """
    jmena: Volby = [{"value": m["label"], "label": m["label"]}
                    for m in mistnosti]
    return vol.Schema(
        {
            vol.Required(c.CONF_NAZEV): selector.TextSelector(),
            vol.Required(c.CONF_SKUPINA_MISTNOSTI): _vyber(jmena),
            vol.Optional(c.CONF_SKUPINA_PRITOMNOST): _ent(
                ["binary_sensor", "input_boolean", "person", "group"]),
            vol.Optional(c.CONF_SKUPINA_OBRACENE, default=False):
                selector.BooleanSelector(),
        }
    )


class SkupinaSubentryFlow(ConfigSubentryFlow):
    """Přidání a úprava skupiny místností pro plánování."""

    def _mistnosti(self) -> Volby:
        try:
            entry = self._get_entry()
        except Exception:  # pragma: no cover
            return []
        return [{"value": p.subentry_id, "label": p.title}
                for p in entry.subentries.values()
                if p.subentry_type == c.PODENTITA_MISTNOST]

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[c.CONF_NAZEV], data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema_skupina(self._mistnosti()))

    async def async_step_reconfigure(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        pod = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_entry(), pod, data=user_input,
                title=user_input[c.CONF_NAZEV])
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_skupina(self._mistnosti()), pod.data))


def _schema_scena(mistnosti: Volby) -> vol.Schema:
    """Scéna: pojmenovaná sada dopadů na místnosti.

    Dny se pak jen označí v jejím vlastním kalendáři. Cíl se zadává
    každé místnosti zvlášť, protože jedno číslo pro všechny by u home
    office znamenalo vytopit i pokoje, kde nikdo nebude.

    Okno dne platí pro celodenní události. Událost se zadaným časem
    si ho přebije, když má člověk jednou kratší den.
    """
    jmena: Volby = [{"value": m["label"], "label": m["label"]}
                    for m in mistnosti]
    pole = {
        vol.Required(c.CONF_NAZEV): selector.TextSelector(),
        vol.Optional(c.CONF_SCENA_OD, default="07:00:00"):
            selector.TimeSelector(),
        vol.Optional(c.CONF_SCENA_DO, default="18:00:00"):
            selector.TimeSelector(),
        vol.Optional(c.CONF_SCENA_PRAZDNO): _vyber(jmena),
        vol.Optional(c.CONF_SCENA_ZAVRENO): _vyber(jmena),
        vol.Optional(c.CONF_SCENA_POPIS): selector.TextSelector(),
    }
    for m in mistnosti:
        pole[vol.Optional(c.PREFIX_SCENA_CIL + c.klic(m["label"]))] = _cislo(
            10, 28, 0.5, "°C")
    return vol.Schema(pole)


class ScenaSubentryFlow(ConfigSubentryFlow):
    """Přidání a úprava scény."""

    def _mistnosti(self) -> Volby:
        try:
            entry = self._get_entry()
        except Exception:  # pragma: no cover
            return []
        return [{"value": p.subentry_id, "label": p.title}
                for p in entry.subentries.values()
                if p.subentry_type == c.PODENTITA_MISTNOST]

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[c.CONF_NAZEV], data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema_scena(self._mistnosti()))

    async def async_step_reconfigure(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        pod = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_entry(), pod, data=user_input,
                title=user_input[c.CONF_NAZEV])
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_scena(self._mistnosti()), pod.data))


class KlimaSubentryFlow(ConfigSubentryFlow):
    """Přidání a úprava sdílené klimatizace."""

    def _mistnosti(self) -> Volby:
        try:
            entry = self._get_entry()
        except Exception:  # pragma: no cover
            return []
        return [{"value": p.subentry_id, "label": p.title}
                for p in entry.subentries.values()
                if p.subentry_type == c.PODENTITA_MISTNOST]

    async def async_step_user(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[c.CONF_NAZEV], data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema_klima(self._mistnosti()))

    async def async_step_reconfigure(self,
            user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        pod = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_entry(), pod, data=user_input,
                title=user_input[c.CONF_NAZEV])
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_klima(self._mistnosti()), pod.data))

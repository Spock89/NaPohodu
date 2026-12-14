"""Posuvníky na ladění. To, co bylo v Node-REDu konstantou v kódu."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.components.number import (NumberEntity, NumberMode,
                                             RestoreNumber)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_CHLAZENI_MIN_VENKU, CONF_CO2_NOC, CONF_CO2_NOC_KRIZE,
    CONF_CO2_OTEVRIT, CONF_CO2_ZAVRIT, CONF_HYST_DEN_OTEVRIT,
    CONF_HYST_DEN_ZAVRIT, CONF_HYST_NOC_OTEVRIT, CONF_HYST_NOC_ZAVRIT,
    CONF_INDIKATOR_NABEH, CONF_MEZ_DOLNI, CONF_MEZ_HORNI, CONF_MIN_DRZENI,
    CONF_NARAZOVE_MAX, CONF_NARAZOVE_ODSTUP,
    CONF_NEJDRIV_ZNOVU, CONF_NOC_POSUN, CONF_ODCHYLKA, CONF_PM_CISTO,
    ODCHYLKA_KROK, ODCHYLKA_MEZ,
    CONF_PLAN_CIL, CONF_PLAN_KOLIKRAT, CONF_PREDVETRAT,
    CONF_PM_SPATNE, CONF_REZERVA_VENKU, CONF_RH_MAX, CONF_RH_MIN,
    CONF_PRYC_PO, CONF_PRYC_UTLUM,
    CONF_RUCNI_KLID, CONF_RUCNI_KLID_ZALUZIE, CONF_UTLUM,
    CONF_ZMENA_PODMINEK, DOMAIN,
    PODENTITA_MISTNOST,
)
from . import vybava as vb
from .entity import NaPohoduEntity
from .indikator import NABEH_PPM
from .typy import NaPohoduEntry

if TYPE_CHECKING:
    # Koordinátor si bere seznam šoupátek odsud, takže zpětný import
    # smí být jen pro kontrolu typů — jinak se moduly zacyklí.
    from .coordinator import NaPohoduCoordinator


@dataclass(frozen=True)
class Posuvnik:
    klic: str
    min: float
    max: float
    krok: float
    jednotka: str | None
    vychozi: float


# Globální hodnoty nepatří místnosti, ale celému bytu. Jsou to pořád
# čísla, takže si zaslouží posuvník stejně jako ta místnostní.
CELY_BYT = [
    Posuvnik(CONF_NARAZOVE_ODSTUP, 2, 30, 0.5, UnitOfTemperature.CELSIUS,
             15.0),
    Posuvnik(CONF_ZMENA_PODMINEK, 0, 10, 0.5, UnitOfTemperature.CELSIUS,
             2.0),
    Posuvnik(CONF_NEJDRIV_ZNOVU, 5, 240, 5, "min", 60.0),
    Posuvnik(CONF_PREDVETRAT, 0, 240, 15, "min", 60.0),
    # Plánovač: kolikrát se má událost zopakovat a jakou cílovou
    # teplotu nese, když se plánuje právě ta.
    Posuvnik(CONF_PLAN_KOLIKRAT, 0, 52, 1, "×", 8.0),
    Posuvnik(CONF_PLAN_CIL, 10, 30, 0.5, UnitOfTemperature.CELSIUS, 21.0),
]

MISTNOST = [
    Posuvnik(CONF_ODCHYLKA, -ODCHYLKA_MEZ, ODCHYLKA_MEZ, ODCHYLKA_KROK,
             UnitOfTemperature.CELSIUS, 0.0),
    Posuvnik(CONF_NOC_POSUN, -5, 5, 0.5, UnitOfTemperature.CELSIUS,
             0.0),
    Posuvnik(CONF_HYST_DEN_OTEVRIT, 0, 8, 0.5, UnitOfTemperature.CELSIUS,
             2.5),
    Posuvnik(CONF_HYST_DEN_ZAVRIT, 0, 8, 0.5, UnitOfTemperature.CELSIUS,
             1.0),
    Posuvnik(CONF_HYST_NOC_OTEVRIT, 0, 8, 0.5, UnitOfTemperature.CELSIUS,
             2.5),
    Posuvnik(CONF_HYST_NOC_ZAVRIT, 0, 8, 0.5, UnitOfTemperature.CELSIUS,
             1.0),
    Posuvnik(CONF_REZERVA_VENKU, 0, 8, 0.5, UnitOfTemperature.CELSIUS,
             2.0),
    Posuvnik(CONF_MEZ_DOLNI, 10, 24, 0.5, UnitOfTemperature.CELSIUS,
             18.0),
    Posuvnik(CONF_MEZ_HORNI, 22, 35, 0.5, UnitOfTemperature.CELSIUS,
             27.0),
    Posuvnik(CONF_CHLAZENI_MIN_VENKU, -20, 10, 0.5,
             UnitOfTemperature.CELSIUS, 7.0),
    Posuvnik(CONF_MIN_DRZENI, 1, 120, 1, "min", 20.0),
    Posuvnik(CONF_NARAZOVE_MAX, 5, 120, 5, "min", 30.0),
    Posuvnik(CONF_RUCNI_KLID, 0, 240, 5, "min", 30.0),
    Posuvnik(CONF_RUCNI_KLID_ZALUZIE, 0, 480, 5, "min", 120.0),
    Posuvnik(CONF_PM_SPATNE, 10, 100, 1, "µg/m³", 35.0),
    Posuvnik(CONF_PM_CISTO, 5, 60, 1, "µg/m³", 20.0),
    Posuvnik(CONF_RH_MIN, 20, 55, 1, PERCENTAGE, 38.0),
    Posuvnik(CONF_RH_MAX, 40, 80, 1, PERCENTAGE, 60.0),
    Posuvnik(CONF_UTLUM, 5, 20, 0.5, UnitOfTemperature.CELSIUS, 16.0),
    Posuvnik(CONF_CO2_OTEVRIT, 500, 2000, 25, "ppm", 800.0),
    Posuvnik(CONF_CO2_ZAVRIT, 400, 1500, 25, "ppm", 700.0),
    Posuvnik(CONF_CO2_NOC, 600, 2000, 25, "ppm", 1000.0),
    Posuvnik(CONF_CO2_NOC_KRIZE, 800, 2500, 25, "ppm", 1250.0),
    Posuvnik(CONF_INDIKATOR_NABEH, 0, 300, 5, "ppm", NABEH_PPM),
]




# Šoupátka, která potřebují hlavici. Výchozí hodnotu si berou
# z nastavení bytu, takže se nastavují na jednom místě a místnosti se
# odchylují jen tam, kde je proč.
TOPENI = [
    Posuvnik(CONF_PRYC_UTLUM, 0, 3, 0.5, UnitOfTemperature.CELSIUS, 0.0),
    Posuvnik(CONF_PRYC_PO, 0, 12, 0.5, "h", 0.0),
]


# Entity samy nic nedotazují — stav do nich tlačí koordinátor a povely
# jdou přes služby Home Assistantu, takže není co omezovat. Nula tedy
# znamená bez omezení, a hlavně je to řečeno nahlas: bez téhle deklarace
# se u platformy nedá poznat, jestli se na to zapomnělo.
PARALLEL_UPDATES = 0

async def async_setup_entry(hass: HomeAssistant, entry: NaPohoduEntry,
                            pridat: AddConfigEntryEntitiesCallback) -> None:
    k = entry.runtime_data
    pridat([NaPohoduNumber(k, None, p, entry) for p in CELY_BYT])
    for pod in entry.subentries.values():
        if pod.subentry_type != PODENTITA_MISTNOST:
            continue          # prahy vzduchu patří místnosti, ta se rozhoduje
        # Šoupátko k tomu, co v místnosti není, nic neudělá — jen na
        # dashboardu tvrdí, že se tím něco ovládá. Co na čem závisí,
        # ví vybava.POTREBUJE, odkud se tím samým pravidlem řídí
        # i nastavení a úklid registru.
        v = vb.pro_mistnost(entry, pod)
        sada = [p for p in MISTNOST + TOPENI if vb.ma_smysl(p.klic, v)]
        pridat([NaPohoduNumber(k, pod, p, entry) for p in sada],
               config_subentry_id=pod.subentry_id)


class NaPohoduNumber(NaPohoduEntity, RestoreNumber, NumberEntity):
    """Šoupátko a pole ve formuláři ukazují tutéž hodnotu.

    Jediné, kde hodnota doopravdy žije, je koordinátor. Šoupátko do něj
    zapisuje a zároveň z něj čte, takže když někdo změní pole v nastavení
    místnosti, šoupátko se posune taky. Dvě místa pro tutéž hodnotu jsou
    past: člověk pak neví, co platí.
    """

    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, k: "NaPohoduCoordinator",
                 pod: ConfigSubentry | None,
                 p: Posuvnik, entry: NaPohoduEntry | None = None) -> None:
        if pod is None:
            # Posuvník pro celý byt visí na hlavním zařízení integrace
            # a zápis konfigurace k tomu potřebuje — jiné místo, odkud
            # vzít jeho identifikátor, není.
            assert entry is not None
            CoordinatorEntity.__init__(self, k)
            self.pod = None      # posuvník bytu podentitu nemá
            self.pod_id = entry.entry_id
            self._attr_translation_key = p.klic
            self._attr_unique_id = f"{entry.entry_id}_{p.klic}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry.entry_id)},
                name="NaPohodu", manufacturer="NaPohodu", model="Byt")
            data = {**entry.data, **entry.options}
        else:
            super().__init__(k, pod, p.klic)
            # Co místnost nemá vyplněné, bere z nastavení bytu. Jedna
            # hodnota na jednom místě a odchylka jen tam, kde je proč
            # — ne dvě čísla na totéž.
            byt = {**entry.data, **entry.options} if entry else {}
            data = {**byt, **pod.data}
        self._p = p
        self._attr_native_min_value = p.min
        self._attr_native_max_value = p.max
        self._attr_native_step = p.krok
        self._attr_native_unit_of_measurement = p.jednotka
        self._vychozi = float(data.get(p.klic, p.vychozi))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        klic = (self.pod_id, self._p.klic)
        hodnota = self._vychozi
        ulozene = await self.async_get_last_number_data()
        if ulozene and ulozene.native_value is not None:
            hodnota = float(ulozene.native_value)
        # Formulář vyhrává, když ho člověk právě přepsal — je to výslovný
        # pokyn, kdežto uložená hodnota šoupátka je jen minulý stav.
        if self.coordinator.prepsano_formularem(klic):
            hodnota = self._vychozi
        self.coordinator.hodnoty[klic] = hodnota

    @property
    def native_value(self) -> float:
        return self.coordinator.hodnoty.get(
            (self.pod_id, self._p.klic), self._vychozi)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """U odchylky i to, co z ní vyšlo: cíl a naměřená teplota.

        Dlaždice na dashboardu umí ukázat jen stav a atributy **své**
        entity. Bez tohohle by na jedné dlaždici šla mít buď tlačítka
        na odchylku, nebo výsledná cílová teplota — ne obojí, protože
        cíl nese samostatné čidlo.
        """
        if self._p.klic != CONF_ODCHYLKA or self.pod is None:
            return None
        m = self.coordinator.mistnosti.get(self.pod_id)
        if m is None:
            return None
        # Text, ne číslo: dlaždice atribut vypíše tak, jak je, a bez
        # jednotky by vedle „+0.5 °C" stálo holé „21.5". Číselný cíl
        # nese čidlo cílové teploty, tohle je k zobrazení.
        return {"cil": f"{m.cil:.1f} °C"}

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.hodnoty[(self.pod_id, self._p.klic)] = value
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

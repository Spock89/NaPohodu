"""Vlastní kalendář plánu.

Zakládat kalendář ručně a hlídat, který znamená co, je zbytečná past.
Integrace si proto vyrobí vlastní — `calendar.napohodu_plan` — a sama
ví, co která událost znamená: význam je v uloženém záznamu, ne
v názvu, takže ho nejde pokazit překlepem.

Ukazuje se v panelu Kalendář jako každý jiný, takže se do něj dá
přidávat a mazat i odtud. A protože se tam události zakládají přes
rozhraní entity, ne přes akci `calendar.create_event`, **funguje
i opakování** — akce pole pro opakování nemá, kdežto entita ano.
"""

from __future__ import annotations

import logging
from typing import Any
import uuid
from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.components.calendar.const import CalendarEntityFeature
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback)
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import planovac as pz
from .coordinator import NaPohoduCoordinator
from .typy import NaPohoduEntry

from .const import DOMAIN, PODENTITA_SCENA

_LOGGER = logging.getLogger(__name__)

try:      # dateutil je v Home Assistantu běžně k dispozici
    from dateutil.rrule import rrulestr
except ImportError:      # pragma: no cover - bez něj se jen neopakuje
    rrulestr = None


# Entity samy nic nedotazují — stav do nich tlačí koordinátor a povely
# jdou přes služby Home Assistantu, takže není co omezovat. Nula tedy
# znamená bez omezení, a hlavně je to řečeno nahlas: bez téhle deklarace
# se u platformy nedá poznat, jestli se na to zapomnělo.
PARALLEL_UPDATES = 0

async def async_setup_entry(hass: HomeAssistant, entry: NaPohoduEntry,
                            pridat: AddConfigEntryEntitiesCallback) -> None:
    k = entry.runtime_data
    pridat([KalendarPlanu(k, entry)])
    # Každá scéna má vlastní kalendář. Den se v něm označí kliknutím
    # a nic se nepojmenovává — význam nese kalendář sám, takže
    # odpadá jediná křehká věc ručního zadávání, totiž trefit se
    # do názvu události.
    for pod in entry.subentries.values():
        if pod.subentry_type == PODENTITA_SCENA:
            pridat([KalendarSceny(k, entry, pod)],
                   config_subentry_id=pod.subentry_id)
    # Na kartě je jeden kalendář pro tu scénu, kterou ukazuje
    # rolovátko. S kalendářem ke každé scéně by karta s každou novou
    # narostla a musela by se generovat znovu.
    #
    # Zakládá se vždycky, i bez scény — prázdný kalendář je lepší než
    # žádný. Na chybějící entitu totiž kalendářová karta nečeká
    # s hláškou, ale s točícím se kolečkem, takže by vygenerovaný
    # dashboard po smazání poslední scény vypadal rozbitě.
    pridat([KalendarVybraneSceny(k, entry)])


def _udalosti(z: dict[str, Any], od: datetime, do: datetime,
              nazev: str) -> list[CalendarEvent]:
    """Výskyty jednoho záznamu jako události kalendáře.

    Výskyt z opakování si nese pravidlo a svůj začátek v řadě. Podle
    toho panel pozná, že jde o řadu, a při mazání se zeptá, jestli
    jen tenhle výskyt, nebo i všechny další — bez toho by se zeptal
    jen „smazat?" a zmizela by celá řada.
    """
    return [CalendarEvent(
        start=a, end=b, uid=z["uid"], summary=nazev,
        description=z.get("popis") or "",
        rrule=z.get("rrule") if puvod is not None else None,
        recurrence_id=puvod.isoformat() if puvod is not None else None)
        for a, b, puvod in pz.rozbal_s_puvodem(z, od, do, rrulestr)]


# Jak se scéna jmenuje v kalendáři plánu a jak se do něj píše.
PRED_SCENOU = "scéna:"


def _zaznam_sceny(pid: str | None, d: dict[str, Any],
                  kw: dict[str, Any]) -> dict[str, Any]:
    """Záznam scény z události panelu.

    Celodenní událost pozná podle toho, že panel pošle datum bez
    času. Okno dne se k záznamu uloží opsané, ne odkazem: rozbalení
    pak nepotřebuje znát scénu a funguje i po jejím smazání.
    """
    zacatek = kw.get("dtstart") or kw.get("start")
    return {
        "uid": uuid.uuid4().hex,
        "druh": "scena",
        "scena": pid,
        "nazev_sceny": d.get("nazev"),
        # Opis pro případ, že scénu smažeš: plán se tím nerozsype,
        # jen zamrzne v podobě, v jaké byl zadán. Stejné pravidlo
        # jako u skupin.
        "opis": {"prazdno": d.get("prazdno") or [],
                 "zavreno": d.get("zavreno") or [],
                 "cil": d.get("cil") or {}},
        "celodenni": not isinstance(zacatek, datetime),
        "okno": d.get("okno") or ["07:00", "18:00"],
        "od": zacatek, "do": kw.get("dtend") or kw.get("end"),
        "rrule": kw.get("rrule"),
        "popis": kw.get("description") or d.get("popis") or "",
    }


async def _zaloz(k: NaPohoduCoordinator, zaznam: dict[str, Any]) -> None:
    """Zapíše záznam, nebo dialogu v panelu řekne, proč to nejde."""
    potiz = k.plan_over(zaznam)
    if potiz:
        raise HomeAssistantError(potiz)
    await k.plan_zapis(zaznam)


class KalendarPlanu(CoordinatorEntity[NaPohoduCoordinator], CalendarEntity):
    """Plán obsazenosti jako kalendář."""

    _attr_has_entity_name = True
    _attr_translation_key = "plan"
    _attr_supported_features = (CalendarEntityFeature.CREATE_EVENT
                                | CalendarEntityFeature.DELETE_EVENT)

    def __init__(self, k: NaPohoduCoordinator, entry: ConfigEntry) -> None:
        super().__init__(k)
        self._attr_unique_id = f"{entry.entry_id}_plan"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="NaPohodu", manufacturer="NaPohodu", model="Byt")

    @property
    def event(self) -> CalendarEvent | None:
        """Co platí teď, jinak co bude nejblíž."""
        ted = dt_util.now()
        vse = self._udalosti(ted - timedelta(days=1), ted + timedelta(days=30))
        bezici = [u for u in vse if u.start <= ted < u.end]
        if bezici:
            return bezici[0]
        budouci = [u for u in vse if u.start > ted]
        return min(budouci, key=lambda u: u.start) if budouci else None

    async def async_get_events(self, hass: HomeAssistant, start: datetime,
                               end: datetime) -> list[CalendarEvent]:
        return self._udalosti(start, end)

    def _udalosti(self, od: datetime, do: datetime) -> list[CalendarEvent]:
        """Záznamy rozložené na jednotlivé výskyty.

        Opakovaná událost se musí vrátit rozbalená; jeden záznam
        s pravidlem by panel ani jádro nepoznaly.
        """
        out = []
        sceny = self.coordinator.sceny()
        for z in self.coordinator.plan_zaznamy():
            # Stará nepochopená událost se jmenuje tak, jak ji člověk
            # napsal — jinak by nepoznal, kterou má smazat. Nová už
            # nevznikne, odmítne se při zadání.
            if z.get("druh") == "scena":
                # Plán je jeden a scény do něj patří: přehled, ve
                # kterém chybí půlka toho, co je naplánované, není
                # přehled. Jméno se bere živé, opis je pro scénu,
                # která už neexistuje.
                ziva = sceny.get(z.get("scena") or "") or {}
                nazev = (f"{PRED_SCENOU} "
                         f"{ziva.get('nazev') or z.get('nazev_sceny') or '?'}")
            elif z.get("druh") == "nerozumim":
                nazev = f"nerozumím: {z.get('nazev_rucne') or '?'}"
            else:
                nazev = pz.nazev(z["druh"],
                                 z.get("mistnost") or z.get("skupina"),
                                 z.get("cil"))
            out += _udalosti(z, od, do, nazev)
        return sorted(out, key=lambda u: u.start)

    async def async_create_event(self, **kw: Any) -> None:
        """Událost z panelu Kalendář.

        Panel posílá i pravidlo opakování, takže odtud jde založit
        i opakovaná událost. Význam se čte z názvu, protože nic
        jiného panel nenabízí. Čemu nerozumíme, to se nezaloží
        a dialog řekne, jak to napsat — uložit to a ozvat se den
        před událostí by bylo pozdě.
        """
        nazev = (kw.get("summary") or "").strip()
        if nazev.lower().startswith(PRED_SCENOU):
            # Scéna se pozná podle jména za dvojtečkou. Neznámé jméno
            # se odmítne — záznam by neměl na co odkazovat.
            jmeno = nazev[len(PRED_SCENOU):].strip().lower()
            sceny = self.coordinator.sceny()
            pid = next((x for x, d in sceny.items()
                        if str(d.get("nazev") or "").lower() == jmeno), None)
            if pid is None:
                znam = ", ".join(f"„{PRED_SCENOU} {d.get('nazev')}“"
                                 for d in sceny.values()) or "žádnou"
                raise HomeAssistantError(
                    f"Scénu „{nazev[len(PRED_SCENOU):].strip()}“ neznám. "
                    f"Znám: {znam}.")
            await _zaloz(self.coordinator,
                         _zaznam_sceny(pid, sceny[pid], kw))
            return
        druh, mistnost, skupina, cil = self.coordinator.plan_z_nazvu(nazev)
        await _zaloz(self.coordinator, {
            "uid": uuid.uuid4().hex,
            "druh": druh, "mistnost": mistnost, "cil": cil,
            "skupina": skupina,
            "clenove": (self.coordinator.plan_skupiny().get(skupina, [])
                        if skupina else None),
            "od": kw.get("dtstart") or kw.get("start"),
            "do": kw.get("dtend") or kw.get("end"),
            "rrule": kw.get("rrule"),
            "popis": kw.get("description") or "",
            "nazev_rucne": kw.get("summary") or "",
        })

    async def async_delete_event(self, uid: str,
                                 recurrence_id: str | None = None,
                                 recurrence_range: str | None = None) -> None:
        """Smaže, co panel řekl: výskyt, řadu od něj dál, nebo vše."""
        await self.coordinator.plan_smaz(uid, recurrence_id,
                                         recurrence_range)


class KalendarSceny(CoordinatorEntity[NaPohoduCoordinator], CalendarEntity):
    """Dny, kdy platí jedna scéna.

    Událost nenese nic než odkaz na scénu. Co scéna dělá, se čte z ní
    samotné, takže úprava scény se promítne do všech naplánovaných
    dní — přesně proto se zadává jednou a den se jen označí.

    Celodenní událost znamená „použij okno dne té scény". Platit celou
    noc by u home office nedávalo smysl a zadávat pokaždé čas by
    z jednoho kliknutí udělalo formulář.
    """

    _attr_has_entity_name = True
    # V panelu Kalendář není: všechno, co je naplánované, ukazuje
    # kalendář plánu, a tenhle by každý den scény ukázal podruhé —
    # a kalendář vybrané scény potřetí. Entita zůstává pro karty
    # a kdo ji v panelu chce, odkryje si ji v jejím nastavení.
    _attr_entity_registry_visible_default = False
    _attr_icon: str | None = "mdi:calendar-star"
    _attr_supported_features = (CalendarEntityFeature.CREATE_EVENT
                                | CalendarEntityFeature.DELETE_EVENT)

    def __init__(self, k: NaPohoduCoordinator, entry: ConfigEntry,
                 pod: ConfigSubentry) -> None:
        super().__init__(k)
        # Kalendář vybrané scény svoji podentitu nemá, viz potomek.
        self._pod_id: str | None = pod.subentry_id
        # Jméno entity nese zařízení, aby z toho vzniklo
        # `calendar.napohodu_<scéna>` — stejně jako u všech ostatních
        # entit scény, místnosti i zóny.
        self._attr_name = None
        self._attr_unique_id = f"{entry.entry_id}_{pod.subentry_id}_scena"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, pod.subentry_id)},
            name=f"NaPohodu {pod.title}",
            manufacturer="NaPohodu", model="Scéna")

    def _definice(self) -> dict[str, Any]:
        return self.coordinator.sceny().get(self._pod_id or "") or {}

    def _moje(self) -> list[dict[str, Any]]:
        return [z for z in self.coordinator.plan_zaznamy()
                if z.get("druh") == "scena"
                and z.get("scena") == self._pod_id]

    def _komu(self) -> str | None:
        """Do které scény se zakládá. Potomek si to přepíše."""
        return str(self._pod_id) if self._pod_id else None

    @property
    def event(self) -> CalendarEvent | None:
        ted = dt_util.now()
        vse = self._udalosti(ted - timedelta(days=1), ted + timedelta(days=30))
        bezici = [u for u in vse if u.start <= ted < u.end]
        if bezici:
            return bezici[0]
        budouci = [u for u in vse if u.start > ted]
        return min(budouci, key=lambda u: u.start) if budouci else None

    async def async_get_events(self, hass: HomeAssistant, start: datetime,
                               end: datetime) -> list[CalendarEvent]:
        return self._udalosti(start, end)

    def _udalosti(self, od: datetime, do: datetime) -> list[CalendarEvent]:
        nazev = self._definice().get("nazev") or "scéna"
        out = []
        for z in self._moje():
            out += _udalosti(z, od, do, nazev)
        return sorted(out, key=lambda u: u.start)

    async def async_create_event(self, **kw: Any) -> None:
        """Den označený v kalendáři scény."""
        await _zaloz(self.coordinator,
                     _zaznam_sceny(self._komu(), self._definice(), kw))

    async def async_delete_event(self, uid: str,
                                 recurrence_id: str | None = None,
                                 recurrence_range: str | None = None) -> None:
        await self.coordinator.plan_smaz(uid, recurrence_id,
                                         recurrence_range)


class KalendarVybraneSceny(KalendarSceny):
    """Dny té scény, kterou zrovna ukazuje rolovátko.

    Dědí všechno od kalendáře scény a mění jen jedno: která scéna to
    je. Díky tomu zůstává karta pořád stejná — nová scéna se jen
    objeví v rolovátku.
    """

    _attr_translation_key = "vybrana_scena"
    # Ikonu si bere z icons.json podle klíče výš. Nadřazená třída má
    # ikonu v kódu, protože se jmenuje scénou a klíč nemá — jenže
    # kdyby se zdědila, přebila by tabulku: ikona ve stavu entity má
    # před překladovou ikonou přednost.
    _attr_icon = None

    def __init__(self, k: NaPohoduCoordinator, entry: ConfigEntry) -> None:
        # Základ chce podentitu; tahle entita ale patří bytu, takže se
        # zařízení i jméno přepíšou hned za ním.
        CoordinatorEntity.__init__(self, k)
        self._pod_id = None
        # Jméno nechává na překladu. Přepsat ho na „Scéna: Home
        # Office" by znamenalo, že se jméno — a s ním i identifikátor
        # entity — mění s vybranou scénou. Která to je, stojí
        # v rolovátku hned nad kalendářem.
        self._attr_unique_id = f"{entry.entry_id}_vybrana_scena"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="NaPohodu", manufacturer="NaPohodu", model="Byt")

    @property
    def _scena_id(self) -> str | None:
        return self.coordinator.scena_vybrana()[0]

    def _definice(self) -> dict[str, Any]:
        return self.coordinator.scena_vybrana()[1]

    def _moje(self) -> list[dict[str, Any]]:
        pid = self._scena_id
        if pid is None:
            return []
        return [z for z in self.coordinator.plan_zaznamy()
                if z.get("druh") == "scena" and z.get("scena") == pid]

    def _komu(self) -> str | None:
        return self._scena_id

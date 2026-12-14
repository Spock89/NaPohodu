"""Konstanty integrace NaPohodu."""

import unicodedata


def klic(nazev: str) -> str:
    """Jméno na identifikátor: bez diakritiky, malé, podtržítka.

    Jedno místo pro celou integraci. Z téhle funkce vznikají jména
    entit i klíče ve scénách, takže dvě skoro stejné kopie by znamenaly
    dvě sady klíčů, které se jednou rozejdou.
    """
    bez = unicodedata.normalize(
        "NFKD", nazev).encode("ascii", "ignore").decode()
    return "".join(z if z.isalnum() else "_" for z in bez.lower()).strip("_")


DOMAIN = "napohodu"

PODENTITA_MISTNOST = "mistnost"
PODENTITA_ZONA = "zona"
PODENTITA_KLIMA = "klima"
# Skupina místností jen pro plánování. Není to zóna: nesdílí vzduch
# a do rozhodování nemluví, slouží jen k tomu, aby se jedna událost
# dala zadat celému patru místo každé místnosti zvlášť.
PODENTITA_SKUPINA = "skupina"
# Scéna: pojmenovaná sada dopadů na místnosti, kterou pak stačí
# naklikat do jejího vlastního kalendáře. Význam nese kalendář,
# ne název události, takže se nedá pokazit překlepem.
PODENTITA_SCENA = "scena"

# --- globální nastavení ---
CONF_T_VENKU = "t_venku"
CONF_T_PRUMER = "t_prumer"          # týdenní průměr pro adaptivní cíl
CONF_T_SEZONA = "t_sezona"          # třídenní průměr pro topnou sezónu
CONF_SEZONA_REZIM = "sezona_rezim"
REZIMY_SEZONY = ["podle_prumeru", "vzdy", "nikdy"]
# Pod touhle venkovní teplotou se chlazení větráním nespustí.
CONF_CHLAZENI_MIN_VENKU = "chlazeni_min_venku"
# Hysterezní pásmo kolem cíle, zvlášť pro den a pro noc, a absolutní
# pojistky, které zavřou okno bez ohledu na důvod.
CONF_HYST_DEN_OTEVRIT = "hyst_den_otevrit"
CONF_HYST_DEN_ZAVRIT = "hyst_den_zavrit"
CONF_HYST_NOC_OTEVRIT = "hyst_noc_otevrit"
CONF_HYST_NOC_ZAVRIT = "hyst_noc_zavrit"
# O kolik musí být venkovní vzduch za dojezdem pásma, aby se vyplatilo
# větrat — jinak cyklus hranu nikdy nepřejde.
CONF_REZERVA_VENKU = "rezerva_venku"
CONF_MEZ_DOLNI = "mez_dolni"
CONF_MEZ_HORNI = "mez_horni"
# Smí se otevírat i tehdy, když k tomu není důvod, jen pro pohodu?
CONF_PRO_POHODU = "pro_pohodu"
# Smí zvlhčovač běžet i ve spánku?
CONF_ZVLHCOVAC_VE_SPANKU = "zvlhcovac_ve_spanku"
# Kam až dosáhne aerosol ze zvlhčovače a kam až na něj působí otevřené
# okno. Zóna je definovaná sdílením vzduchu kvůli CO2 a jemné kapičky
# ani vlhkost se jí nedrží.
CONF_PRACH_DOSAH = "prach_dosah"
CONF_PRACH_MISTNOSTI = "prach_mistnosti"
CONF_VLHKOST_DOSAH = "vlhkost_dosah"
CONF_VLHKOST_MISTNOSTI = "vlhkost_mistnosti"
DOSAHY = ["mistnost", "zona", "vybrane", "byt"]
# Po marném větrání se čeká na změnu venkovních podmínek (celý byt).
CONF_ZMENA_PODMINEK = "zmena_podminek"
CONF_NEJDRIV_ZNOVU = "nejdriv_znovu_min"
CONF_TOPENI_OBNOVA = "topeni_obnova_min"
CONF_SEZONA_PRAH = "sezona_prah"
CONF_SEZONA_HYSTEREZE = "sezona_hystereze"
CONF_RH_VENKU = "rh_venku"
CONF_ZARENI = "zareni"
CONF_VITR = "vitr"
CONF_NARAZ = "naraz_vetru"
CONF_DEST = "dest"
CONF_DOMA = "doma"
# Někdo má čidlo, které hlásí opačně — zapnuto znamená „nikdo doma".
# Otáčí se jen hodnota, ne neznámý stav.
CONF_DOMA_OBRACENE = "doma_obracene"
# Plán obsazenosti: kalendář nebo týdenní rozvrh. Význam dává pole,
# do kterého se entita vloží, ne název události — překlep v názvu by
# tiše nic neudělal a přišlo by se na to v lednu.
CONF_PLAN_NIKDO = "plan_nikdo_doma"
CONF_PLAN_VIC = "plan_vic_lidi"
CONF_PREDVETRAT = "predvetrat_min"
# Plánovač na dashboardu: kolikrát opakovat a jakou cílovou
# teplotu naplánovat.
CONF_PLAN_KOLIKRAT = "plan_kolikrat"
CONF_PLAN_CIL = "plan_cil"
# Zimní přitápění. Adaptivní křivka podle EN 16798-1 je psaná na letní
# komfort a v zimě se opře o dolní hranici. V mrazu ale chladnou stěny
# a okna, klesá radiační teplota a při stejném vzduchu je člověku
# chladněji — tohle je vědomé doplnění normy.
# Útlumy topení. Nejsou to absolutní teploty, ale odečty od cíle, aby
# zůstala zachovaná adaptivní křivka.
CONF_NOC_POSUN = "noc_posun"
CONF_NOC_PREDSTIH = "noc_utlum_predstih"
CONF_PRYC_UTLUM = "pryc_utlum_topeni"
CONF_PRYC_PO = "pryc_utlum_po_hodinach"
# Obojí se dá nastavit i místnosti; hodnota bytu je pak
# výchozí pro ty, které si svou nenastavily.
CONF_ZIMA_PRAH = "zima_prah"
CONF_ZIMA_O_KOLIK = "zima_o_kolik"
CONF_ZIMA_NAJEZD = "zima_najezd"

CONF_CIL_MIN = "cil_min"
CONF_CIL_MAX = "cil_max"
CONF_NOC_OD = "noc_od"
CONF_NOC_DO = "noc_do"
CONF_VITR_PRAH = "vitr_prah"       # průměrná rychlost
CONF_NARAZ_PRAH = "naraz_prah"     # nárazy, ty poškodí pohon dřív
CONF_VITR_KLID = "vitr_klid"      # pod tím blokace povolí
CONF_VITR_KLID_MIN = "vitr_klid_min"   # a jak dlouho musí klid vydržet

# --- společné nárazové větrání ---
CONF_NARAZOVE = "narazove_vetrani"
CONF_NARAZOVE_ODSTUP = "narazove_odstup"

# --- místnost ---
CONF_NAZEV = "nazev"
# Pořadí na kartě. Bez toho se místnosti řadí podle toho, jak vznikly,
# což nikomu nic neříká.
CONF_PORADI = "poradi"
CONF_TEPLOTY = "teploty"
CONF_CO2 = "co2"
CONF_PM25 = "pm25"
CONF_PM10 = "pm10"
CONF_SMOG = "smog_venku"           # zvenčí nemá smysl brát vzduch
CONF_PM25_VENKU = "pm25_venku"     # prach venku, rozhoduje o smyslu větrání
CONF_PM10_VENKU = "pm10_venku"
CONF_PM_PLATNY = "pm_platny"
CONF_SPANEK = "spanek"
CONF_PRITOMNOST = "pritomnost"
CONF_PRITOMNOST_OBRACENE = "pritomnost_obracene"
# Plán pro jednu místnost. Hodí se tam, kde nejsou čidla a obsazenost
# se mění po týdnech.
CONF_PLAN_OBSAZENO = "plan_obsazeno"
CONF_PLAN_PRAZDNO = "plan_prazdno"
CONF_ZDROJ_OBSAZENOSTI = "zdroj_obsazenosti"
CONF_DOBEH = "dobeh_min"
CONF_MAX_STARI = "max_stari_h"
CONF_CLIMATE = "climate"                 # radiátory, jen topí

# --- řízení topení v místnosti ---
CONF_TOPIT_PRI_OKNU = "topit_pri_oknu"
CONF_SEZONU_RIDI_HLAVICE = "sezonu_ridi_hlavice"
PRI_OKNU = ["nechat", "znacka", "utlum", "vypnout"]
CONF_ZNACKA_OKNO = "znacka_okno"
CONF_ZNACKA_MIMO = "znacka_mimo_sezonu"
CONF_ODVZDUSNENI_H = "odvzdusneni_h"
CONF_ODVZDUSNENI_T = "odvzdusneni_t"
CONF_UTLUM = "utlum"
CONF_ODCHYLKA = "odchylka"
# Meze posuvníku odchylky. Na jednom místě proto, že z nich vychází
# i rozsah kolečka na termostatové kartě — tam se nenastavuje teplota,
# ale právě tahle odchylka, takže se dál než sem dojet nedá.
ODCHYLKA_MEZ = 3.0
ODCHYLKA_KROK = 0.5
# O kolik pod noční mez smí teplota ve spánku spadnout, než se okno
# zavře. Ve spánku se kvůli teplotě nevětrá, tohle je jen pojistka.
CONF_STINENI_PRYC = "stineni_pryc"

# nucená ventilace (ventilátor, rekuperace)
CONF_CISTICKA = "cisticka"
# Od jaké úrovně prachu čistička pracuje. Dřív to bylo natvrdo v kódu.
CONF_CISTICKA_OD = "cisticka_od_pm"
# Prachové prahy: od kolika je vzduch špinavý a od kolika zase čistý.
CONF_PM_SPATNE = "pm_spatne_od"
CONF_PM_CISTO = "pm_cisto_pod"
# Zvlhčovač: kdy smí běžet a jak dobré je zasklení (kvůli kondenzaci).
CONF_ZVLHCOVAC_KDY = "zvlhcovac_kdy"
CONF_ZASKLENI = "zaskleni"
ZVLHCOVAC_KDY = ["vzdy", "doma", "v_pokoji", "pri_klidu"]
# podíl rozdílu teplot, který sežere sklo
ZASKLENI_PODIL = {"trojsklo": 0.08, "dvojsklo": 0.2,
                  "starsi_dvojsklo": 0.33, "jednoduche": 0.55}
CONF_RH_VNITRNI = "rh_vnitrni"
CONF_RH_MAX = "rh_max"
CONF_ZVLHCOVAC = "zvlhcovac"
CONF_RH_MIN = "rh_min"
# Ventilátorů může být kolik chceš, každý s vlastním úkolem. Ukládají
# se jako seznam, ne jako pevně daná pole — odtah v koupelně a
# rekuperace v pokoji spolu nemají nic společného.
# k čemu ventilátor je. Vyjmenovat všechno nejde, tak ať se dá vybrat.

# indicie obsazenosti
CONF_INDICIE_STAV = "indicie_stav"      # entity, kde "on"/"playing" = obsazeno
CONF_INDICIE_VYKON = "indicie_vykon"    # číselné entity s prahem
CONF_PRAH_VYKONU = "prah_vykonu"
CONF_INDICIE_DOBEH = "indicie_dobeh_min"

# --- zóna ---
CONF_MISTNOSTI = "mistnosti"
CONF_SOUSEDI = "sousedi"
CONF_DVERE = "dvere"
CONF_CO2_OTEVRIT = "co2_otevrit"
CONF_CO2_ZAVRIT = "co2_zavrit"
CONF_CO2_NOC = "co2_noc"              # v noci se otevírá až od tohoto
CONF_CO2_NOC_KRIZE = "co2_noc_krize"  # tohle přebije i teplotní mez

# stínění zóny: jména uložených stavů
CONF_STINENI_MAPA = "stineni_mapa"   # {"cover.o1|zastinit": "zastíněno"}
CONF_KLID_STINENI_MIN = "klid_stineni_min"
CONF_STINENI_PREDSTIH = "stineni_predstih"
# Po ručním přestavení žaluzií se s nimi chvíli nehýbe. Obdoba
# ručního klidu u okna, jen vlastní číslo: s žaluziemi si člověk
# polohu vybírá vědomě a automatika mu do ní nemá hned sahat.
CONF_RUCNI_KLID_ZALUZIE = "rucni_klid_zaluzie_min"

# --- okna místnosti ---
CONF_OKNA = "okna"
CONF_PROJEZD_M = "projezd_okna_s"
CONF_MIN_DRZENI = "min_drzeni_min"
# Nejdelší doba, po kterou smí okno zůstat otevřené při nárazovém
# větrání. Každé okno ji má svoji: velké okno vymění vzduch rychleji
# než ventilačka.
CONF_NARAZOVE_MAX = "narazove_max_min"
CONF_RUCNI_KLID = "rucni_klid_min"
CONF_KONTAKT_M = "kontakt_okna"
CONF_ZDROJ_OKENNIHO_M = "zdroj_okenniho"
CONF_VYNUCENO_M = "vynuceno_okno"
CONF_VETRAT = "vetrat"             # ruční žádost o vyvětrání
CONF_DEST_PRAH = "dest_prah"
CONF_I_KDYZ_NIKDO = "i_kdyz_nikdo_doma"
CONF_OCHOTA = "ochota_vetrat"
OCHOTA_VETRAT = ["ochotna", "normalne", "nerada"]
CONF_T_VENKU_M = "t_venku_mistni"

# Světelný indikátor CO2: pásek, který barvou ukazuje vydýchaný vzduch.
# Adaptive Lighting je nepovinné — když je, bere se z něj výchozí barva
# a jas a po výstraze se mu pásek vrátí.
CONF_INDIKATOR = "indikator_co2"
CONF_INDIKATOR_AL = "indikator_al"
CONF_INDIKATOR_NABEH = "indikator_nabeh"
CONF_RH_VENKU_M = "rh_venku_mistni"


CONF_STINENI_REZIM = "stineni_rezim"
CONF_SOUKROMI_KDY = "soukromi_kdy"
# Kdy vrátit žaluzii do výchozího stavu. Prázdné znamená nikdy —
# samovolné vracení dělalo nesmysly.
CONF_VYCHOZI_KDY = "vychozi_kdy"
# Chování jednotlivých žaluzií. Dvě okna v jednom pokoji míří jinam
# a člověk je chce často řídit každé jinak.
CONF_STINENI_CHOVANI = "stineni_chovani"
CHOVANI_KLICE = (CONF_STINENI_REZIM, CONF_SOUKROMI_KDY, CONF_VYCHOZI_KDY)
SPOUSTECE_VYCHOZIHO = ["konec_klidu", "rozednilo"]
REZIMY_STINENI = ["vzdy", "prazdna", "jen_pryc", "nikdy"]
SOUKROMI_KDY = ["nikdy", "hned", "pri_pohybu"]

# --- okna pro sluneční zisk ---
CONF_AZIMUT = "azimut"

ZDROJ_OKENNIHO = ["fyzicke", "nase_otevreni", "oboji", "nikdy"]

# tester žaluzií
CONF_ZALUZIE = "zaluzie"
CONF_SEKVENCE = "sekvence"
CONF_TIMEOUT = "timeout_polohy_s"
CONF_NAZEV_STAVU = "nazev_stavu"
CONF_STAVY_TEXT = "stavy_text"
CONF_KARTA_YAML = "karta_yaml"

# --- sdílená klimatizace ---
CONF_KLIMA_ENTITA = "klima_entita"
CONF_KLIMA_UMI = "klima_umi"
CONF_KLIMA_V_POKOJI = "klima_v_pokoji"
CONF_KLIMA_POKOJE = "klima_pokoje"

# --- skupina místností pro plánování a společnou obsazenost ---
CONF_SKUPINA_MISTNOSTI = "skupina_mistnosti"
# Čidlo, které platí pro celou skupinu — třeba jedno „nikdo v patře".
# Smí obsazenost jen ubrat: co vidí místnost sama, skupina nepřebije.
CONF_SKUPINA_PRITOMNOST = "skupina_pritomnost"
CONF_SKUPINA_OBRACENE = "skupina_obracene"

# --- scéna ---
# Výchozí okno dne. Celodenní událost v kalendáři scény znamená
# „použij tohle okno" — běžný home office je pak jedno kliknutí.
CONF_SCENA_OD = "scena_od"
CONF_SCENA_DO = "scena_do"
CONF_SCENA_PRAZDNO = "scena_prazdno"
CONF_SCENA_ZAVRENO = "scena_zavreno"
CONF_SCENA_POPIS = "scena_popis"   # opíše se do každého dne
# Cílová teplota se zadává každé místnosti zvlášť, klíč je
# „scena_cil_" plus klíč místnosti.
PREFIX_SCENA_CIL = "scena_cil_"
CONF_KLIMA_CHLADIT_OD = "chladit_od"
CONF_KLIMA_TOPIT_OD = "topit_od"
CONF_KLIMA_UTLUM_CHLAZENI = "utlum_chlazeni"
CONF_KLIMA_UTLUM_TOPENI = "utlum_topeni"
CONF_KLIMA_SUSIT_OD = "susit_od"
CONF_KLIMA_DLOUHA = "dlouha_nepritomnost"
CONF_KLIMA_DLOUHA_H = "dlouha_nepritomnost_h"
UMI_KLIMA = ["chlazeni", "topeni", "oboji"]

# --- zprávy ---
CONF_ZPRAVY = "zpravy_kam"
CONF_ZPRAVY_DRUHY = "zpravy_druhy"
CONF_SOUHRN_CAS = "souhrn_cas"
DRUHY_ZPRAV = ["vitr", "dest", "nouzove", "vetrani", "zavirani", "obnova",
               "zaluzie", "chyba", "plan", "souhrn"]

INTERVAL_S = 60

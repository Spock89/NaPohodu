"""Testy rozhodovacího jádra."""

from core import (Akce, Nastaveni, Pamet, Vstup, cil_adaptivni, rozhodni,
                  rosny_bod)

N = Nastaveni(narazove_odstup=4.0)


def krok(v: Vstup, p: Pamet | None = None, **kw):
    # výchozí paměť: minimální držení stavu už uplynulo,
    # ale obnova povelu ještě nenastala
    p = p or Pamet(cas_povelu_s=v.cas_s - N.min_drzeni_s - 60)
    for k, val in kw.items():
        setattr(p, k, val)
    return rozhodni(v, p, N), p


def stary(**kw):
    """Vstup s časem, který nikdy neblokuje minimální držení stavu."""
    kw.setdefault("t_out", 15.0)     # venku neutrálně, ať to nerozhoduje
    return Vstup(cas_s=100000, **kw)


# ---------------------------------------------------------------- pomocné

def test_rosny_bod():
    assert abs(rosny_bod(20, 50) - 9.3) < 0.2
    assert abs(rosny_bod(0, 100) - 0.0) < 0.2
    rosny_bod(20, 0)          # nesmí spadnout


def test_cil_pres_rok():
    assert cil_adaptivni(-5) == 20.0        # zima, oříznuto zdola
    assert cil_adaptivni(20.5) == 25.6
    assert cil_adaptivni(30) == 27.0        # léto, oříznuto shora
    assert cil_adaptivni(20.5, posun=-1) == 24.6


# ---------------------------------------------------------------- priority

def test_vitr_prebiji_i_rucni():
    r, _ = krok(stary(vitr_blokuje=True, vynuceno=True), otevreno=True)
    assert r.akce is Akce.ZAVRIT and "větr" in r.duvod


def test_nepritomnost_zavira():
    r, _ = krok(stary(doma=False, co2=1500), otevreno=True)
    assert r.akce is Akce.ZAVRIT


def test_plan_zavrena_okna_zavira_i_kdyz_se_smi_vetrat_bez_lidi():
    """Povel z kalendáře. Zaškrtnutí „Větrat i když nikdo není doma"
    ho obejít nesmí: to je výjimka pro krátkodobou nepřítomnost
    z čidla, ne pro plánovaně prázdné patro. Proto se posílá
    `doma=True` — přesně tak to dělá koordinátor."""
    r, _ = krok(stary(plan_zavreno=True, doma=True, co2=1500),
                otevreno=True)
    assert r.akce is Akce.ZAVRIT and "plán" in r.duvod


def test_plan_zavrena_okna_nepustí_k_oknu_pojistky_ani_naraz():
    """Zavřeno znamená zavřeno: ani zóna, ani nárazové větrání, ani
    krizové CO2 s tím nehýbou."""
    for kw in ({"co2": 3000}, {"narazove": True}, {"cizi_chlazeni": True},
               {"t_in": 5.0}, {"predvetrat": True}):
        r, _ = krok(stary(plan_zavreno=True, **kw))
        assert r.akce is not Akce.OTEVRIT, kw


def test_plan_zavrena_okna_zavira_hned():
    """Nejkratší doba držení se nečeká — zavřít okno nikoho
    neobtěžuje a o nic jiného u prázdného patra nejde. Čeká se jen na
    dojezd pohonu, aby povel nešel do rozjezdu."""
    v = stary(plan_zavreno=True)
    # okno se otevřelo před pěti minutami: nejkratší držení (20 min)
    # ještě neuplynulo, dojezd pohonu (2 min) ano
    r, _ = krok(v, Pamet(otevreno=True, cas_povelu_s=v.cas_s - 300))
    assert r.akce is Akce.ZAVRIT
    # bez povelu z plánu by se čekalo
    r2, _ = krok(stary(co2=500, t_in=16.0),
                 Pamet(otevreno=True, cas_povelu_s=v.cas_s - 300))
    assert r2.akce is Akce.NIC and r2.kod == "drzeni"


def test_ruku_na_okne_plan_neprebije():
    """Ruka na okně je nejsilnější důkaz, že tam někdo je."""
    v = stary(plan_zavreno=True)
    r, _ = krok(v, Pamet(otevreno=True, rucni_do_s=v.cas_s + 600))
    assert r.akce is Akce.NIC and "nechávám to na tobě" in r.duvod


def test_rucni_otevreni_bez_limitu():
    r, _ = krok(stary(vynuceno=True, t_out=-5))
    assert r.akce is Akce.OTEVRIT and r.limit_s is None


# ---------------------------------------------------------------- vzduch

def test_mrtva_zona_nespousti():
    r, _ = krok(stary(co2=750, cil=25.5, t_out=10))
    assert r.akce is Akce.NIC


def test_rozdelane_vetrani_pokracuje_jen_dokud_je_otevreno():
    """Otevřené okno dojede k prahu zavření, zavřené čeká na svůj práh.

    Pravidlo „rozdělané větrání pokračuje níž" je o **otevřeném**
    okně. Dokud platilo i na zavřené, pokoj, kterému se větrání
    nedotáhlo do konce, se otevíral o celou hysterezi dřív — a hláška
    pak uváděla spodní práh, který s otevíráním nemá co dělat.
    """
    v = stary(co2=850, cil=25.5, t_out=10)
    r, p = krok(v)
    assert r.akce is Akce.OTEVRIT

    # otevřené okno se na 738 nezavírá, větrání pokračuje
    p.cas_povelu_s = 0
    r2 = rozhodni(stary(co2=738, cil=25.5, t_out=10), p, N)
    assert r2.akce is not Akce.ZAVRIT, r2.duvod

    # zavřené čeká na svůj práh
    p.otevreno = False
    r3 = rozhodni(stary(co2=738, cil=25.5, t_out=10), p, N)
    assert r3.akce is not Akce.OTEVRIT, r3.duvod
    r4 = rozhodni(stary(co2=850, cil=25.5, t_out=10), p, N)
    assert r4.akce is Akce.OTEVRIT
    assert f"{N.co2_otevrit:.0f}" in r4.duvod, r4.duvod




def test_prach_bez_ventilatoru_ma_vyssi_prah():
    a, _ = krok(stary(co2=600, pm25=45, pm_platny=False, cil=25.5, t_out=10))
    assert a.akce is Akce.NIC, a.duvod
    b, _ = krok(stary(co2=600, pm25=55, pm_platny=False, cil=25.5, t_out=10))
    assert b.akce is Akce.OTEVRIT


def test_zamrzly_prach_neblokuje_zavreni():
    r, _ = krok(stary(co2=500, pm25=45, pm_platny=False, cil=25.5, t_out=10),
                otevreno=True, cas_povelu_s=0)
    assert r.akce is Akce.ZAVRIT


def test_prumer_prachu_se_neuci_bez_ventilatoru():
    _, p = krok(stary(pm25=45, pm_platny=False), pm_prumer=10.0)
    assert p.pm_prumer == 10.0
    _, p2 = krok(stary(pm25=45, pm_platny=True), pm_prumer=10.0)
    assert p2.pm_prumer > 10.0


def test_smog_blokuje_prach_ale_ne_co2():
    r, _ = krok(stary(co2=600, pm25=90, smog=True, cil=25.5, t_out=10))
    assert r.akce is Akce.NIC
    r2, _ = krok(stary(co2=900, pm25=90, smog=True, cil=25.5, t_out=10))
    assert r2.akce is Akce.OTEVRIT


# ---------------------------------------------------------------- teploty

def test_komfort_jen_kdyz_neni_pod_cilem():
    """Reálný případ: 23,9 uvnitř, 19,4 venku, cíl 25,5 – táhne."""
    r, _ = krok(stary(co2=550, t_in=23.9, t_out=19.4, cil=25.5, hodina=20))
    assert r.akce is Akce.NIC, r.duvod






def test_chlazeni_nefunguje_v_mrazu():
    r, _ = krok(stary(co2=550, t_in=22, t_out=-3, cil=20, hodina=2))
    assert r.akce is not Akce.OTEVRIT, r.duvod


def test_pulz_je_delsi_pri_malem_rozdilu():
    a, _ = krok(stary(co2=900, t_in=21, t_out=14.5, cil=25.5))
    b, _ = krok(stary(co2=900, t_in=21, t_out=-5, cil=20))
    assert a.limit_s > b.limit_s


# ---------------------------------------------------------------- noc

def test_noc_otevira_az_od_vyssiho_prahu():
    a, _ = krok(stary(co2=900, t_in=20.3, cil=25.5, hodina=2))
    assert a.akce is Akce.NIC
    b, _ = krok(stary(co2=1100, t_in=20.3, cil=25.5, hodina=2))
    assert b.akce is Akce.OTEVRIT







def test_projezd_blokuje_opacny_povel():
    p = Pamet(otevreno=True, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=500, cil=25.5, cas_s=30, t_out=15.0), p, N)
    assert r.akce is Akce.NIC
    # hláška má říct, co se chce a jak dlouho se ještě drží
    assert "zavřít" in r.duvod and "držím" in r.duvod


def test_hlaska_o_cekani_je_srozumitelna():
    p = Pamet(otevreno=False, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=1200, cil=25.5, t_out=10, cas_s=30), p, N)
    assert "chci otevřít" in r.duvod
    assert "min" in r.duvod          # dlouhé čekání v minutách, ne v sekundách


def test_teplota_se_nijak_neupravuje():
    """Rozhoduje se podle toho, co čidlo hlásí. Dopočítávaná korekce
    by neodpovídala ničemu, co jde ověřit."""
    for otevreno in (False, True):
        r, _ = krok(stary(t_in=21, t_out=14.5), otevreno=otevreno)
        assert r.t_in_korig == 21


# ---------------------------------------------------------------- odolnost



def test_nulova_vlhkost_nespadne():
    r, _ = krok(stary(co2=900, rh_out=0, cil=25.5, t_out=10))
    assert r.akce in (Akce.OTEVRIT, Akce.NIC)


def test_stejna_teplota_uvnitr_i_venku():
    r, _ = krok(stary(co2=900, t_in=21, t_out=21, cil=25.5))
    assert r.limit_s is None or r.limit_s > 0


# ---------------------------------------------------------- min a max čidlo

def test_v_horku_rozhoduje_nejteplejsi_cidlo():
    """Kuchyň 27, ložnice 22, venku 29. Průměr by svedl k větrání,
    ale do přehřáté kuchyně vedro pouštět nechceme."""
    r, _ = krok(stary(co2=550, t_in=22, t_in_max=27, t_out=29, cil=25))
    assert r.akce is not Akce.OTEVRIT, r.duvod


def test_v_zime_rozhoduje_nejchladnejsi_cidlo():
    """Rosný bod hrozí na nejchladnějším místě, ne na nejteplejším."""
    a, _ = krok(stary(co2=900, t_in=18, t_in_max=24, t_out=16, rh_out=95,
                      cil=22))
    b, _ = krok(stary(co2=900, t_in=24, t_in_max=24, t_out=16, rh_out=95,
                      cil=22))
    assert a.rosny_bod == b.rosny_bod
    # obě varianty se rozhodují, jen podle jiného čidla
    assert a.akce in (Akce.OTEVRIT, Akce.NIC)
    assert b.akce in (Akce.OTEVRIT, Akce.NIC)


def test_chlazeni_se_ridi_nejteplejsim():
    r, _ = krok(stary(co2=550, t_in=22, t_in_max=27, t_out=19, cil=24,
                      hodina=2))
    assert r.akce is Akce.OTEVRIT and "chladím" in r.duvod


def test_bez_druheho_cidla_se_chova_stejne():
    a, _ = krok(stary(co2=550, t_in=26, t_out=29, cil=24))
    b, _ = krok(stary(co2=550, t_in=26, t_in_max=26, t_out=29, cil=24))
    assert a.akce is b.akce and a.duvod == b.duvod


# ---------------------------------------------------------- zástupce

def test_se_zastupcem_se_v_noci_neotevre():
    """Kuchyňské okno větrá za ložnici, ta zůstane zavřená."""
    bez, _ = krok(stary(co2=1100, t_in=20.3, cil=25.5, hodina=2))
    se, _ = krok(stary(co2=1100, t_in=20.3, cil=25.5, hodina=2, 
                       zastupce=True))
    assert bez.akce is Akce.OTEVRIT
    assert se.akce is Akce.NIC


def test_krize_prebiji_i_zastupce():
    """Když ani cizí okno nestačí, otevře se."""
    r, _ = krok(stary(co2=1400, t_in=20.3, cil=25.5, hodina=2, spanek=True,
                      zastupce=True))
    assert r.akce is Akce.OTEVRIT


def test_zastupce_zvedne_prah_i_ve_dne():
    """Když za nás větrá soused, sami otevřeme až když to nestačí.
    Jinak by okno v místnosti pod cílem kmitalo sem a tam."""
    bez, _ = krok(stary(co2=900, t_in=21, t_out=10, cil=25.5, hodina=14))
    se, _ = krok(stary(co2=900, t_in=21, t_out=10, cil=25.5, hodina=14,
                       zastupce=True))
    assert bez.akce is Akce.OTEVRIT
    assert se.akce is Akce.NIC


def test_zastupce_neudusi_kdyz_je_hodne_dusno():
    r, _ = krok(stary(co2=1300, t_in=21, t_out=10, cil=25.5, hodina=14,
                      zastupce=True))
    assert r.akce is Akce.OTEVRIT


# ---------------------------------------------------------- déšť a priorita

def test_dest_prebiji_rucni_otevreni():
    """Ochrana bytu stojí nad ručním rozhodnutím, stejně jako vítr."""
    r, _ = krok(stary(dest=2.0, vynuceno=True), otevreno=True)
    assert r.akce is Akce.ZAVRIT and "dešt" in r.duvod


def test_slaby_dest_nezavira():
    r, _ = krok(stary(dest=0.1, co2=900, t_out=10, cil=25.5))
    assert r.akce is Akce.OTEVRIT


def test_vitr_prebiji_i_dest():
    r, _ = krok(stary(dest=2.0, vitr_blokuje=True), otevreno=True)
    assert r.akce is Akce.ZAVRIT and "větr" in r.duvod


# ------------------------------------------------- projezd a rozejití stavu

def test_po_povelu_se_veri_vlastnimu_stavu():
    """Pohon chvíli jede a hlásí starou polohu. Kdyby jádro vidělo
    zavřeno, chtělo by otevřít znovu a naráželo na držení stavu."""
    p = Pamet(otevreno=False, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=1200, cil=25.5, t_out=10, cas_s=100000), p, N)
    assert r.akce is Akce.OTEVRIT
    assert p.otevreno is True           # jádro si povel zapamatuje
    # hned nato se stejné rozhodnutí neopakuje
    r2 = rozhodni(Vstup(co2=1200, cil=25.5, t_out=10, cas_s=100010), p, N)
    assert r2.akce is Akce.NIC


# ---------------------------------------------------------- diagnostika

def test_diagnostika_vyjmenuje_vsechny_prekazky():
    from core import duvody
    v = stary(co2=500, vitr_blokuje=True, dest=2.0, doma=False, cil=25.5)
    d = duvody(v, Pamet(), N)
    assert any("vítr" in x for x in d)
    assert any("déšť" in x for x in d)
    assert any("nikdo není doma" in x for x in d)




def test_diagnostika_je_prazdna_kdyz_nic_nebrani():
    from core import duvody
    v = stary(co2=1200, t_in=21, t_out=12, cil=25.5, hodina=14)
    assert duvody(v, Pamet(cas_povelu_s=0), N) == []


def test_diagnostika_zminuje_zastupce():
    from core import duvody
    v = stary(co2=900, t_in=21, cil=25.5, hodina=2, spanek=True, zastupce=True)
    assert any("soused" in x for x in duvody(v, Pamet(), N))


# ---------------------------------------------------------- kódy důvodů

def test_kod_odlisi_vitr_od_vyvetrano():
    """„vyvětráno" obsahuje „větr" — rozhodovat se podle textu je past."""
    vitr, _ = krok(stary(vitr_blokuje=True), otevreno=True)
    cisto, _ = krok(stary(co2=500, cil=25.5), otevreno=True, cas_povelu_s=0)
    assert vitr.kod == "vitr"
    assert cisto.kod == "cisto"
    assert "větr" in cisto.duvod        # text mate, kód ne


def test_kody_hlavnich_rozhodnuti():
    dest, _ = krok(stary(dest=2.0), otevreno=True)
    pryc, _ = krok(stary(doma=False), otevreno=True)
    rucni, _ = krok(stary(vynuceno=True))
    assert (dest.kod, pryc.kod, rucni.kod) == ("dest", "pryc", "rucni")




def test_drzeni_stavu_ma_vlastni_kod():
    p = Pamet(otevreno=True, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=500, cil=25.5, cas_s=30, t_out=15.0), p, N)
    assert r.kod == "drzeni"


# ------------------------------------------------- noční hystereze









# ------------------------------------------- společné nárazové větrání

def test_narazove_bezi_tak_dlouho_jak_ma_okno_nastaveno():
    """Délku nárazového pulzu určuje šoupátko okna. Dřív se brala
    stejná jako u běžného větrání, tedy z rozpočtu tepla — a ten
    v mrazu vyjde vždycky na spodní hranici, takže se nedala změnit.
    Výchozí hodnota je těch třicet minut, které platily dosud."""
    from dataclasses import replace

    v = stary(co2=900, t_in=21, t_out=14.5, cil=25.5, narazove=True)
    s, _ = krok(v)
    assert s.limit_s == 30 * 60
    assert "nárazově nejvýš na 30 min" in s.duvod

    kratsi, _ = rozhodni(v, Pamet(cas_povelu_s=v.cas_s - 9999),
                         replace(N, narazove_max_s=10 * 60)), None
    assert kratsi.limit_s == 10 * 60
    assert "nejvýš na 10 min" in kratsi.duvod

    # běžného větrání se nastavení netýká
    bez, _ = krok(stary(co2=900, t_in=21, t_out=14.5, cil=25.5))
    jine, _ = rozhodni(stary(co2=900, t_in=21, t_out=14.5, cil=25.5),
                       Pamet(cas_povelu_s=v.cas_s - 9999),
                       replace(N, narazove_max_s=10 * 60)), None
    assert bez.limit_s == jine.limit_s > 10 * 60


def test_narazove_prebiji_zastupce():
    """Při nárazovém větrání se otevírá všude — o to právě jde."""
    zastoupeno, _ = krok(stary(co2=900, t_in=21, t_out=5, cil=25.5,
                               zastupce=True))
    narazove, _ = krok(stary(co2=900, t_in=21, t_out=5, cil=25.5,
                             zastupce=True, narazove=True))
    assert zastoupeno.akce is Akce.NIC
    assert narazove.akce is Akce.OTEVRIT


def test_narazove_nepusti_okno_pres_ochranu():
    """Vítr, déšť ani noční mez nárazové větrání nepřebije."""
    vitr, _ = krok(stary(co2=900, narazove=True, vitr_blokuje=True),
                   otevreno=True)
    dest, _ = krok(stary(co2=900, narazove=True, dest=2.0), otevreno=True)
    assert vitr.akce is Akce.ZAVRIT and dest.akce is Akce.ZAVRIT




def test_daleko_od_cile_se_neotvira_pro_pohodu():
    """Za prahem je venku tak jiný vzduch, že „venku je příjemně"
    neplatí ani zdaleka. Platí i při vypnutém nárazovém větrání."""
    from core import Nastaveni as N_
    nast = N_(narazove_odstup=10.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    r = rozhodni(stary(co2=500, t_in=21.0, t_in_max=21.2, t_out=-5.0,
                       rh_out=50.0, cil=20.0, hodina=14.0), p, nast)
    assert r.akce is Akce.ZAVRIT and "jen pro pohodu" in r.duvod


# ------------------------------------- komfort a pokles čidla v okně

def test_komfort_nezavre_hned_po_otevreni():
    """Čidlo v okenním rámu po otevření spadne. Bez měření poklesu by
    komfortní režim skončil do minuty po tom, co začal."""
    p = Pamet(cas_povelu_s=0)
    v = stary(co2=550, t_in=25.0, t_out=24.0, cil=25.0, hodina=14)
    prvni = rozhodni(v, p, N)
    assert prvni.akce is Akce.OTEVRIT
    assert p.komfort_start == 25.0

    # čidlo v okně spadlo na 24.2, ale pokoj se nevychladil
    druhy = rozhodni(Vstup(co2=550, t_in=24.2, t_out=24.0, cil=25.0,
                           hodina=14, cas_s=100200), p, N)
    assert druhy.akce is not Akce.ZAVRIT


def test_komfort_zavre_na_denni_mezi():
    """Mez se odvozuje od cíle: při cíli 21 a 1,5 pod ním na 19,5."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    r = rozhodni(stary(co2=550, t_in=19.4, t_out=18.0, cil=21.0, hodina=14),
                 p, N)
    assert r.akce is Akce.ZAVRIT


def test_pri_zavrenem_okne_se_poroznava_s_cilem():
    """Zavřené okno čidlo nezkresluje, takže absolutní porovnání stačí."""
    r, _ = krok(stary(co2=550, t_in=23.9, t_out=19.4, cil=25.5, hodina=20))
    assert r.akce is Akce.NIC


def test_konec_komfortu_zapomene_vychozi_teplotu():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=25.0)
    rozhodni(stary(co2=550, t_in=19.4, t_out=18.0, cil=21.0, hodina=14), p, N)
    assert p.komfort_start is None


# ---------------------------------------------- co změnu spustí



def test_ocekavani_pri_zavrenem_rekne_prah():
    from core import ocekavani
    t = ocekavani(Vstup(co2=720, t_in=22.0, cil=25.5, cas_s=100000, t_out=15.0),
                  Pamet(cas_povelu_s=0), N)
    assert "800" in " ".join(t) and "720" in " ".join(t)






# ------------------------------------------------- prach venku

def test_prach_venku_horsi_neotvira():
    """Částice šly do ložnice zvenčí. Větráním se to nespraví — jen by
    se větralo donekonečna a hodnota by rostla."""
    r, _ = krok(stary(co2=500, pm25=9.0, pm_platny=True, pm25_venku=25.0,
                      t_in=21, t_out=10, cil=25.5))
    assert r.akce is not Akce.OTEVRIT


def test_prach_venku_lepsi_otevira():
    r, _ = krok(stary(co2=500, pm25=40.0, pm_platny=True, pm25_venku=8.0,
                      t_in=21, t_out=10, cil=25.5))
    assert r.akce is Akce.OTEVRIT


def test_prach_venku_horsi_nedrzi_okno_otevrene():
    """Otevřené okno se musí zavřít, i když je vnitřní prach vysoký —
    venku je horší, takže čekat nemá cenu."""
    r, _ = krok(stary(co2=500, pm25=40.0, pm_platny=True, pm25_venku=60.0,
                      t_in=21, t_out=10, cil=25.5),
                otevreno=True, cas_povelu_s=0)
    assert r.akce is Akce.ZAVRIT


def test_bez_venkovniho_cidla_se_nic_nemeni():
    r, _ = krok(stary(co2=500, pm25=40.0, pm_platny=True,
                      t_in=21, t_out=10, cil=25.5))
    assert r.akce is Akce.OTEVRIT


def test_ocekavani_rekne_ze_venku_je_horsi():
    from core import ocekavani
    t = " ".join(ocekavani(
        Vstup(co2=500, pm25=9.0, pm25_venku=25.0, pm_platny=True,
              t_in=21, cil=25.5, cas_s=100000, t_out=15.0), Pamet(cas_povelu_s=0), N))
    assert "nespravím" in t


# ------------------------------- učení bez venkovního čidla na prach

def _vetra(p, pm, cas, co2=1100):
    return rozhodni(Vstup(co2=co2, pm25=pm, pm_platny=True, t_in=21,
                          t_out=10, cil=25.5, cas_s=cas), p, N)


def test_stoupajici_prach_pri_vetrani_se_pozna():
    """Bez venkovního čidla se to pozná z chování: když prach uvnitř
    při otevřeném okně stoupá, tahá se dovnitř."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz")
    _vetra(p, 9.0, 100000)
    assert p.pm_pri_otevreni == 9.0
    _vetra(p, 20.0, 100600)
    assert p.pm_venku_horsi_do_s > 100600


def test_kratke_vetrani_jeste_nestaci():
    """Vzduch se musí promíchat, jinak by poznatek vznikal z šumu."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz")
    _vetra(p, 9.0, 100000)
    _vetra(p, 20.0, 100060)
    assert p.pm_venku_horsi_do_s == 0.0


def test_klesajici_prach_poznatek_nevytvori():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz")
    _vetra(p, 30.0, 100000)
    _vetra(p, 12.0, 100600)
    assert p.pm_venku_horsi_do_s == 0.0


def test_poznatek_zabrani_otevreni_kvuli_prachu():
    p = Pamet(cas_povelu_s=0, pm_venku_horsi_do_s=200000)
    r = rozhodni(Vstup(co2=500, pm25=40.0, pm_platny=True, t_in=21,
                       t_out=10, cil=25.5, cas_s=100000), p, N)
    assert r.akce is not Akce.OTEVRIT


def test_poznatek_vyprsi():
    p = Pamet(cas_povelu_s=0, pm_venku_horsi_do_s=100000)
    r = rozhodni(Vstup(co2=500, pm25=40.0, pm_platny=True, t_in=21,
                       t_out=10, cil=25.5, cas_s=100001), p, N)
    assert r.akce is Akce.OTEVRIT


def test_zavreni_zapomene_vychozi_prach():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz")
    _vetra(p, 9.0, 100000)
    p.otevreno = False
    _vetra(p, 9.0, 100600, co2=500)
    assert p.pm_pri_otevreni is None


def test_ocekavani_rekne_o_poznatku():
    from core import ocekavani
    p = Pamet(cas_povelu_s=0, pm_venku_horsi_do_s=104000)
    t = " ".join(ocekavani(
        Vstup(co2=500, pm25=40.0, pm_platny=True, t_in=21, cil=25.5,
              cas_s=100000, t_out=15.0), p, N))
    assert "tahá zvenčí" in t and "min" in t


# ------------------------------- noční klid se místnosti nemusí týkat

def test_kuchyne_bez_klidu_vetra_i_kdyz_se_vedle_spi():
    """Spánek se bere z té místnosti, ne z celé oblasti. Kuchyň, kde se
    nespí, má vlastní klid vypnutý, i když se spí v obýváku vedle."""
    r, _ = krok(stary(co2=1111, t_in=20.6, t_out=10, cil=25.5, hodina=7,
                      spanek=False))
    assert r.akce is Akce.OTEVRIT



def test_spanek_vedle_nezavre_kuchyni():
    """Kuchyň má klid navázaný na spánek, ale sama se v ní nespí.
    Spánek v obýváku ve stejné oblasti ji nesmí uspat taky."""
    r, _ = krok(stary(co2=1073, t_in=20.6, t_out=8, cil=25.5, hodina=7,
                      spanek=False))
    assert r.akce is Akce.OTEVRIT



def test_klid_podle_noci_plati_v_noci_ne_rano():
    """Volba „podle noci" znamená noční hodiny, ne ranní ruch po nich."""
    v_noci, _ = krok(stary(co2=850, t_in=21, t_out=8, cil=25.5, hodina=2,
                           spanek=True))
    rano, _ = krok(stary(co2=850, t_in=21, t_out=8, cil=25.5, hodina=7,
                         spanek=False))
    assert v_noci.akce is Akce.NIC       # noční práh je 1000
    assert rano.akce is Akce.OTEVRIT     # ráno už noc není


def test_spanek_plati_i_mimo_nocni_hodiny():
    """Zapnutý spánek je výslovný pokyn. Musí platit, i když je klid
    navázaný jen na spánek a ne na hodiny."""
    r, _ = krok(stary(co2=1056, t_in=20.6, t_out=8, cil=25.5, hodina=7.97,
                      spanek=True))
    assert r.akce is Akce.NIC and "klid" in r.duvod


def test_spanek_v_poledne_taky_plati():
    r, _ = krok(stary(co2=900, t_in=21, t_out=8, cil=25.5, hodina=13,
                      spanek=True))
    assert "noc" in r.duvod


def test_bez_spanku_a_bez_nocnich_hodin_denni_rezim():
    for hodina in (2, 7.97, 13):
        r, _ = krok(stary(co2=1056, t_in=20.6, t_out=8, cil=25.5,
                          hodina=hodina, spanek=False))
        assert r.akce is Akce.OTEVRIT, hodina


# ------------------------------------- smog a ruční žádost o vyvětrání

def test_smog_zabrani_otevreni_kvuli_prachu():
    r, _ = krok(stary(co2=500, pm25=60.0, pm_platny=True, smog=True,
                      t_in=21, t_out=10, cil=25.5))
    assert r.akce is not Akce.OTEVRIT


def test_bez_smogu_se_kvuli_prachu_otevre():
    r, _ = krok(stary(co2=500, pm25=60.0, pm_platny=True, smog=False,
                      t_in=21, t_out=10, cil=25.5))
    assert r.akce is Akce.OTEVRIT


def test_rucni_zadost_otevre_i_pri_cistem_vzduchu():
    r, _ = krok(stary(co2=450, vetrat=True, t_in=21, t_out=10, cil=25.5))
    assert r.akce is Akce.OTEVRIT


def test_rucni_zadost_nedrzi_okno_pres_vitr():
    """Na rozdíl od vynuceného otevření platí ochrana dál."""
    r, _ = krok(stary(co2=450, vetrat=True, vitr_blokuje=True),
                otevreno=True)
    assert r.akce is Akce.ZAVRIT


def test_rucni_zadost_brani_prohlaseni_za_vyvetrano():
    r, _ = krok(stary(co2=450, vetrat=True, t_in=21, t_out=10, cil=25.5),
                otevreno=True, cas_povelu_s=0)
    assert r.akce is not Akce.ZAVRIT


# ------------------------------------------------- ruční zásah



def test_po_rucnim_zasahu_se_neotevira():
    p = Pamet(cas_povelu_s=0, rucni_do_s=101000)
    r = rozhodni(Vstup(co2=1400, t_in=21, t_out=10, cil=25.5, cas_s=100000),
                 p, N)
    assert r.akce is Akce.NIC and r.kod == "rucni_zasah"


def test_vitr_prebiji_i_rucni_zasah():
    """Ochrana bytu stojí nad vším."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rucni_do_s=101000)
    r = rozhodni(Vstup(co2=500, vitr_blokuje=True, cas_s=100000, t_out=15.0), p, N)
    assert r.akce is Akce.ZAVRIT and r.kod == "vitr"


def test_dest_prebiji_i_rucni_zasah():
    p = Pamet(otevreno=True, cas_povelu_s=0, rucni_do_s=101000)
    r = rozhodni(Vstup(co2=500, dest=2.0, cas_s=100000, t_out=15.0), p, N)
    assert r.akce is Akce.ZAVRIT and r.kod == "dest"


def test_po_uplynuti_klidu_automatika_pokracuje():
    p = Pamet(cas_povelu_s=0, rucni_do_s=100000)
    r = rozhodni(Vstup(co2=1400, t_in=21, t_out=10, cil=25.5, cas_s=100001),
                 p, N)
    assert r.akce is Akce.OTEVRIT


def test_ocekavani_zminuje_rucni_zasah():
    from core import ocekavani
    p = Pamet(cas_povelu_s=0, rucni_do_s=101200)
    t = " ".join(ocekavani(Vstup(co2=900, t_in=21, cil=25.5, cas_s=100000, t_out=15.0),
                           p, N))
    assert "sáhl jsi na okno" in t


# ------------------------------- couvání a záznam posledního rozhodnutí

def test_uspesne_vyvetrani_zrusi_couvani():
    p = Pamet(otevreno=True, cas_povelu_s=0, pulzy_za_sebou=3)
    r = rozhodni(Vstup(co2=500, t_in=21, t_out=10, cil=25.5, cas_s=100000),
                 p, N)
    assert r.kod == "cisto"
    assert p.pulzy_za_sebou == 0


def test_posledni_rozhodnuti_se_zapamatuje():
    from core import posledni
    p = Pamet(cas_povelu_s=0)
    rozhodni(Vstup(co2=1200, t_in=21, t_out=10, cil=25.5, cas_s=100000), p, N)
    assert p.posledni_akce == "otevřít"
    assert p.posledni_co2 == 1200
    t = " ".join(posledni(p, 100600))
    assert "otevřít" in t and "před 10 min" in t and "1200" in t


def test_bez_rozhodnuti_se_to_prizna():
    from core import posledni
    assert "zatím nic" in " ".join(posledni(Pamet(), 100000))


def test_zaznam_zminuje_opakovana_vetrani():
    from core import posledni
    p = Pamet(posledni_akce="zavřít", posledni_duvod="pulz",
              posledni_kdy_s=100000, pulzy_za_sebou=4)
    assert "4. pulz po sobě" in " ".join(posledni(p, 100000))


def test_narazove_zkraceni_je_videt_v_duvodu():
    """Krátký pulz v mírném počasí mate — má být poznat proč."""
    r, _ = krok(stary(co2=911, t_in=21, t_out=15.5, cil=22, narazove=True))
    assert "nárazově" in r.duvod


def test_bez_narazoveho_se_duvod_nemeni():
    r, _ = krok(stary(co2=911, t_in=21, t_out=15.5, cil=22))
    assert "nárazově" not in r.duvod


# ------------------------------------------- zimní přitápění

def test_pritapeni_roste_s_mrazem():
    """Norma je psaná na letní komfort a v zimě se opře o dolní hranici.
    V mrazu ale chladnou stěny a je nám chladněji."""
    from core import zimni_pritapeni
    # výchozí: práh 7 °C, plná hodnota +1,0 °C, náběh 2,5 °C
    assert zimni_pritapeni(10.0) == 0.0          # nad prahem nic
    assert zimni_pritapeni(7.0) == 0.0           # na prahu ještě ne
    assert zimni_pritapeni(6.0) == 0.4
    assert zimni_pritapeni(5.0) == 0.8
    assert zimni_pritapeni(4.5) == 1.0           # plná hodnota


def test_pritapeni_dal_neroste():
    """Hlubší mrazy na tom nic nemění a v našich šířkách jsou vzácné."""
    from core import zimni_pritapeni
    assert zimni_pritapeni(0.0) == 1.0
    assert zimni_pritapeni(-10.0) == 1.0
    assert zimni_pritapeni(-30.0) == 1.0


def test_pritapeni_jde_vypnout():
    from core import zimni_pritapeni
    assert zimni_pritapeni(-20.0, prah=0) == 0.0


def test_pritapeni_se_pricita_az_za_dolni_hranici():
    """Jinak by ho hranice spolkla právě v mrazu, kde má smysl."""
    from core import cil_adaptivni, zimni_pritapeni
    bez = cil_adaptivni(-10.0, 0.0, 20.0, 27.0)
    s_pritopenim = cil_adaptivni(-10.0, 0.0, 20.0, 27.0,
                                 zimni_pritapeni(-10.0))
    assert bez == 20.0
    assert s_pritopenim == 21.0


def test_pritapeni_neprelezne_horni_hranici():
    from core import cil_adaptivni
    assert cil_adaptivni(25.0, 0.0, 20.0, 27.0, 1.5) == 27.0


# ------------------------------------------- útlumy topení

def test_nocni_utlum_klesa_s_predstihem():
    """Skok by se stejně nestihl projevit — hlavice i zdivo jsou pomalé."""
    from core import nocni_utlum
    u = lambda h: nocni_utlum(h, 22.0, 6.5, 1.0)
    assert u(20.0) == 0.0          # daleko před nocí nic
    assert u(21.0) == 0.0          # předstih je hodina
    assert u(21.5) == 0.5          # v půlce náběhu
    assert u(22.0) == 1.0          # začátek noci, plný útlum
    assert u(3.0) == 1.0
    assert u(6.5) == 0.0           # noc skončila, pouštíme


def test_nocni_utlum_pri_spanku_hned():
    """Zapnutý spánek je výslovný pokyn, hodina nerozhoduje."""
    from core import nocni_utlum
    assert nocni_utlum(14.0, 22.0, 6.5, 1.0, spanek=True) == 1.0


def test_nocni_utlum_jde_vypnout():
    from core import nocni_utlum
    for h in (21.5, 23.0, 3.0):
        assert nocni_utlum(h, 22.0, 6.5, 0.0) == 0.0


def test_nocni_utlum_bez_predstihu_skokem():
    from core import nocni_utlum
    assert nocni_utlum(21.5, 22.0, 6.5, 1.0, predstih_min=0) == 0.0
    assert nocni_utlum(22.5, 22.0, 6.5, 1.0, predstih_min=0) == 1.0


def test_pasmo_pres_pulnoc():
    from core import _v_pasmu
    assert _v_pasmu(23.0, 22.0, 6.5) is True
    assert _v_pasmu(2.0, 22.0, 6.5) is True
    assert _v_pasmu(12.0, 22.0, 6.5) is False


# --------------------- komfortní otevření v noci

def test_komfort_v_noci_zavira_i_bez_klidu():
    """Že je venku příjemně, není ve tři ráno důvod nechat okno
    otevřené — tím se probudí dům, ne místnost."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    r = rozhodni(Vstup(co2=480, t_in=21.0, t_in_max=21.2, t_out=17.0,
                       cil=21.0, hodina=3.0,
                       cas_s=100000), p, N)
    assert r.akce is Akce.ZAVRIT and "noční hodiny" in r.duvod


def test_komfort_potrebuje_prijemno_venku():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    # venku 17 při cíli 21 je mimo pásmo, takže pro pohodu se zavře
    r = rozhodni(Vstup(co2=480, t_in=21.0, t_in_max=21.2, t_out=17.0,
                       cil=21.0, hodina=14.0,
                       cas_s=100000), p, N)
    assert r.akce is Akce.ZAVRIT and "jen pro pohodu" in r.duvod

    # blíž k cíli se nechá otevřeno
    p2 = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
               komfort_start=21.5)
    r2 = rozhodni(Vstup(co2=480, t_in=21.0, t_in_max=21.2, t_out=19.5,
                        cil=21.0, hodina=14.0,
                        cas_s=100000), p2, N)
    assert r2.akce is not Akce.ZAVRIT




# --------------------- noční větrání má skončit, když je vyvětráno

def test_v_noci_se_zavira_i_po_vyvetrani():
    """Dřív se v noci čekalo jen na pokles teploty. Když bylo venku
    mírně, nepřišel nikdy a okno zůstalo otevřené do rána."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(Vstup(co2=480, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=21.0, hodina=3.0, 
                       cas_s=100000), p, N)
    assert r.akce is Akce.ZAVRIT and "vyvětráno" in r.duvod


def test_v_noci_dusno_vetra_dal():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=21.0, hodina=3.0, 
                       cas_s=100000), p, N)
    assert r.akce is not Akce.ZAVRIT




def test_rucni_zadost_v_noci_vetra_i_po_vyvetrani():
    """Tvůj výslovný pokyn vyvětráno nepřebíjí."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(Vstup(co2=450, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=21.0, hodina=3.0, 
                       vetrat=True, cas_s=100000), p, N)
    assert r.akce is not Akce.ZAVRIT







# --------------------- konflikt mezí s cílovou teplotou

def test_pojistka_na_spatne_strane_cile_se_hlasi_vzdy():
    """Pojistka nad cílem zavře okno dřív, než se dá cokoli vyvětrat.
    To je nesmysl v každém počasí."""
    from core import konflikt_mezi

    potize = konflikt_mezi(cil=20.0, otevrit=2.5, zavrit=1.0,
                           mez_dolni=21.0, mez_horni=27.0)
    assert any("je nad cílem" in x for x in potize)

    potize = konflikt_mezi(cil=20.0, otevrit=2.5, zavrit=1.0,
                           mez_dolni=18.0, mez_horni=19.0)
    assert any("je pod cílem" in x for x in potize)


def test_pojistka_uvnitr_pasma_se_v_mrazu_nehlasi():
    """Cíl se hýbe s adaptivní normou, takže dvojice „pojistka uvnitř
    pásma" vzniká a mizí sama. V mrazu navíc ohřívat venkovním
    vzduchem stejně nejde, takže není co překazit."""
    from core import konflikt_mezi

    # přesně případ z provozu: cíl 20, pásmo 2,5, pojistka 18
    assert konflikt_mezi(cil=20.0, otevrit=2.5, zavrit=1.0,
                         mez_dolni=18.0, mez_horni=27.0,
                         t_out=2.0, rezerva=2.0) == []
    # a bez venkovní teploty se taky mlčí, protože se nedá říct nic
    assert konflikt_mezi(cil=20.0, otevrit=2.5, zavrit=1.0,
                         mez_dolni=18.0, mez_horni=27.0) == []


def test_pojistka_uvnitr_pasma_se_hlasi_az_kdyz_prekazi():
    """Když je venku tepleji, než kam pásmo dojede, ohřev větráním by
    dával smysl — a tehdy má cenu říct, že ho pojistka blokuje."""
    from core import konflikt_mezi

    potize = konflikt_mezi(cil=20.0, otevrit=2.5, zavrit=1.0,
                           mez_dolni=18.0, mez_horni=27.0,
                           t_out=26.0, rezerva=2.0)
    assert any("přitopit větráním" in x for x in potize)
    assert any("cíl 20.0" in x for x in potize)


def test_zablokovane_chlazeni_se_hlasi_jen_v_horku():
    from core import konflikt_mezi

    kw = dict(cil=24.0, otevrit=2.5, zavrit=1.0, mez_dolni=18.0,
              mez_horni=26.0, rezerva=2.0, chlazeni_min=7.0)
    # chladný vzduch je k dispozici: pojistka chlazení překazí
    assert any("chladit větráním" in x
               for x in konflikt_mezi(t_out=20.0, **kw))
    # v mrazu by se chladit stejně nemělo čím
    assert konflikt_mezi(t_out=2.0, **kw) == []



# --------------------- bez venkovní teploty se nerozhoduje

def test_bez_venkovni_teploty_se_nic_nedeje():
    """Po restartu čidlo chvíli nehlásí. Dřív se místo něj použila
    vymyšlená patnáctka a na jejím základě se zavíralo okno."""
    p = Pamet(otevreno=True, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=500, t_in=21.0, t_in_max=21.2, cil=21.0,
                       hodina=14.0, t_out=None, cas_s=100000), p, N)
    assert r.akce is not Akce.ZAVRIT
    assert "neznám" in r.duvod


def test_vitr_plati_i_bez_venkovni_teploty():
    """Vítr poškodí pohon bez ohledu na to, kolik je venku stupňů."""
    p = Pamet(otevreno=True, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=500, t_in=21.0, cil=21.0, vitr_blokuje=True,
                       t_out=None, cas_s=100000), p, N)
    assert r.akce is Akce.ZAVRIT


def test_diagnostika_to_rekne():
    from core import duvody
    p = Pamet(cas_povelu_s=0)
    t = duvody(Vstup(co2=500, t_in=21.0, cil=21.0, t_out=None,
                     cas_s=100000), p, N)
    assert "neznám" in " ".join(t)


def test_rosny_bod_bez_vlhkosti_neblokuje():
    """Vymyšlená padesátka umí kondenzaci zatajit i vyrobit."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(Vstup(co2=1200, t_in=21.0, t_in_max=21.2, t_out=18.0,
                       rh_out=None, cil=21.0, hodina=14.0,
                       cas_s=100000), p, N)
    assert r.akce is Akce.OTEVRIT      # rosný bod se nepočítá


def test_rosny_bod_s_vlhkosti_se_pocita():
    """Se známou vlhkostí se rosný bod počítá a diagnostika ho uvede.
    CO2 ho přebíjí — dusno je horší než kondenzace."""
    from core import duvody
    p = Pamet(cas_povelu_s=0)
    t = duvody(Vstup(co2=500, t_in=21.0, t_in_max=21.2, t_out=20.5,
                     rh_out=99.0, cil=21.0, hodina=14.0,
                     cas_s=100000), p, N)
    assert any("rosný" in x for x in t)

    # bez vlhkosti se nepočítá vůbec
    t2 = duvody(Vstup(co2=500, t_in=21.0, t_in_max=21.2, t_out=20.5,
                      rh_out=None, cil=21.0, hodina=14.0,
                      cas_s=100000), p, N)
    assert not any("rosný" in x for x in t2)


# ------------- noční hodiny platí všude, klid je jen spánek

def test_nocni_hodiny_plati_i_bez_spanku():
    """Vyšší práh CO2 v noci není věc jedné místnosti. Dřív se dal
    místnosti vypnout a vznikaly tím tři různé „klidy"."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=900, t_in=21.0, t_out=12.0, cil=21.0,
                       hodina=2.0, spanek=False), p, N)
    # 900 je nad denním prahem, ale pod nočním
    assert r.akce is not Akce.OTEVRIT
    assert "noc" in r.duvod


def test_spanek_uspi_i_mimo_nocni_hodiny():
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=900, t_in=21.0, t_out=12.0, cil=21.0,
                       hodina=14.0, spanek=True), p, N)
    assert "noc" in r.duvod


def test_pres_den_bez_spanku_plati_denni_prah():
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=900, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=21.0, hodina=14.0, spanek=False), p, N)
    assert r.akce is Akce.OTEVRIT


# --------------------- ve spánku se kvůli teplotě nevětrá

def test_ve_spanku_otvira_jen_krize():
    """Rámus okna vzbudí spolehlivěji než CO2, tak se běžné dusno
    vydrží."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=1100, t_in=21.5, t_in_max=21.7, t_out=12.0,
                       cil=22.0, hodina=3.0, spanek=True), p, N)
    assert r.akce is Akce.NIC

    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=1700, t_in=21.5, t_in_max=21.7, t_out=12.0,
                        cil=22.0, hodina=3.0, spanek=True), p2, N)
    assert r2.akce is Akce.OTEVRIT




def test_pojistka_ve_spanku_prece_zavre():
    """V mrazu se ložnice nesmí vychladit donekonečna."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=21.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(stary(co2=1700, t_in=18.9, t_in_max=19.0, t_out=-5.0,
                       cil=22.0, hodina=3.0, spanek=True), p, nast)
    assert r.akce is Akce.ZAVRIT and "kleslo" in r.duvod


def test_bez_spanku_v_nocnich_hodinach_teplota_zavira():
    """Mimo spánek se noční mez drží jako dřív."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=21.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(stary(co2=1100, t_in=20.9, t_in_max=21.0, t_out=12.0,
                       cil=22.0, hodina=3.0), p, nast)
    assert r.akce is Akce.ZAVRIT


def test_zavreni_kvuli_teplote_ma_kod():
    """Podle kódu na něj koordinátor nasadí pauzu, aby okno nelítalo."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    r = rozhodni(stary(co2=550, t_in=19.4, t_in_max=19.6, t_out=18.0,
                       cil=21.0, hodina=14), p, N)
    assert r.akce is Akce.ZAVRIT and r.kod == "teplota"


# --------------------- obrázek hysterezní smyčky











# ------------- okno otevřené před spaním se smí zavřít



def test_nad_krizi_vetra_dal():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(stary(co2=1400, t_in=21.5, t_in_max=21.7, t_out=12.0,
                       cil=22.0, hodina=23.0, spanek=True), p, N)
    assert r.akce is not Akce.ZAVRIT


def test_ve_spanku_je_pasmo_z_nastavenych_prahu():
    """Otevírá krizový práh, zavírá noční. Obojí si uživatel nastavuje
    a vidí, takže je poznat, v jakém pásmu okno zůstane otevřené."""
    assert N.co2_noc < N.co2_noc_krize      # pásmo musí být neprázdné

    # mezi prahy: otevřené zůstane, zavřené se neotevře
    co2 = (N.co2_noc + N.co2_noc_krize) / 2
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    assert rozhodni(stary(co2=co2, t_in=21.5, t_in_max=21.7, t_out=12.0,
                          cil=22.0, hodina=23.0, spanek=True),
                    p, N).akce is not Akce.ZAVRIT

    p2 = Pamet(otevreno=False, cas_povelu_s=0)
    assert rozhodni(stary(co2=co2, t_in=21.5, t_in_max=21.7, t_out=12.0,
                          cil=22.0, hodina=23.0, spanek=True),
                    p2, N).akce is not Akce.OTEVRIT




def test_pm10_se_odvozuje_z_pm25():
    """Prahy PM10 byly zadrátované, takže se s nastavením PM2.5
    nehýbaly — kdo si zvedl jeden, druhý mu zůstal."""
    from core import PM10_NASOBEK, Nastaveni as N_
    nast = N_(pm_prah=50.0)
    assert nast.pm_prah * PM10_NASOBEK == 70.0

    # a prach se pozná i podle PM10
    p = Pamet(cas_povelu_s=0, pm_prumer=10.0)
    r = rozhodni(stary(co2=500, pm25=10, pm10=80, t_in=21.0, t_in_max=21.2,
                       t_out=18.0, cil=21.0, hodina=14.0,
                       pm_platny=True), p, nast)
    assert "prach" in r.duvod.lower() or r.akce is Akce.OTEVRIT


def test_pojmenovane_konstanty_existuji():
    """Zadrátované číslo nikdo nenajde a nikdo neví, proč tam je."""
    from core import PM10_NASOBEK, PM_VYHLAZENI
    assert 1.0 < PM10_NASOBEK < 2.0
    assert 0.0 < PM_VYHLAZENI < 1.0




# --------------------- smyčka musí být souměrná

















def test_v_noci_se_zavira_po_vyvetrani_vzdy():
    """Volba zmizela, zavírání po vyvětrání zůstalo."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc")
    r = rozhodni(stary(co2=480, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=21.0, hodina=3.0), p, N)
    assert r.akce is Akce.ZAVRIT and "vyvětráno" in r.duvod




# --------------------- chlazení dojede na cíl



def test_dve_desetiny_nad_cilem_neni_chlazeni():
    """Jinak by každý pokoj o chlup nad cílem obešel noční pravidlo."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.5)
    r = rozhodni(stary(co2=480, t_in=21.0, t_in_max=21.2, t_out=17.0,
                       rh_out=50.0, cil=21.0, hodina=3.0), p, N)
    assert r.akce is Akce.ZAVRIT and "noční hodiny" in r.duvod


# --------------------- kontrola účinku větrání

def test_bez_ucinku_se_zavre():
    """Marně otevřené okno v zimě stojí teplo a nic za to nevrací."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 1800, ucinek_co2=1100,
              ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert r.akce is Akce.ZAVRIT and r.kod == "bez_ucinku"
    assert "1100" in r.duvod        # je vidět, z čeho a kam


def test_zlepseni_vetra_dal():
    for co2, t_in in ((900, 21.0), (1100, 21.5)):
        p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
                  ucinek_od_s=100000 - 1800, ucinek_co2=1100,
                  ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
        r = rozhodni(stary(co2=co2, t_in=t_in, t_in_max=t_in + 0.2,
                           t_out=12.0, cil=22.0, hodina=14.0), p, N)
        assert r.akce is not Akce.ZAVRIT, (co2, t_in)


def test_zhorseni_zavre_hned_po_dobe():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 1800, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1200, t_in=20.8, t_in_max=21.0, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert r.akce is Akce.ZAVRIT and r.kod == "bez_ucinku"


def test_krize_a_rucni_zadost_kontrolu_prebiji():
    """Nad krizovým prahem se větrá, i když to zabírá málo."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 1800, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1300, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert r.kod != "bez_ucinku"

    p2 = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
               ucinek_od_s=100000 - 1800, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r2 = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                        cil=22.0, hodina=14.0, vetrat=True), p2, N)
    assert r2.kod != "bez_ucinku"




def test_kontrola_ceka_na_svou_dobu():
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 600, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert r.kod != "bez_ucinku"


# --------------------- otevřené okno bez záznamu







# --------------------- ohřev venkovním vzduchem

def test_ohrev_vetranim_ma_vlastni_rezim():
    """Dřív se to jmenovalo „venku je příjemně", takže se nepoznalo,
    že jde o cílené dohánění teploty."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=19.0, t_in_max=19.3, t_out=27.0,
                       rh_out=50.0, cil=23.0, hodina=14.0), p, N)
    assert r.akce is Akce.OTEVRIT and "ohřívám" in r.duvod
    assert p.ohrivam is True and p.chladi is False


def test_ohrev_dojede_na_horni_hranu():
    p = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True, rezim="komfort",
              komfort_start=19.0)
    r = rozhodni(stary(co2=500, t_in=23.1, t_in_max=23.3, t_out=28.0,
                       rh_out=50.0, cil=23.0, hodina=14.0), p, N)
    assert r.akce is not Akce.ZAVRIT      # pásmo sahá do 24,5

    p2 = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True, rezim="komfort",
               komfort_start=19.0)
    r2 = rozhodni(stary(co2=500, t_in=24.5, t_in_max=24.8, t_out=26.0,
                        rh_out=50.0, cil=23.0, hodina=14.0), p2, N)
    # konec ohřevu se pojmenuje podle toho, co se povedlo
    assert r2.akce is Akce.ZAVRIT and "ohřáto na 24.5" in r2.duvod


def test_ohrev_potrebuje_tepleji_venku():
    """Bez teplejšího vzduchu zvenčí není čím ohřívat."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=19.0, t_in_max=19.3, t_out=18.0,
                       rh_out=50.0, cil=23.0, hodina=14.0), p, N)
    assert p.ohrivam is False
    assert "ohřev" not in r.duvod




def test_kontrola_ucinku_plati_i_na_ohrev():
    p = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True, rezim="komfort",
              komfort_start=19.0, ucinek_od_s=100000 - 1800,
              ucinek_co2=500, ucinek_t_in=19.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=500, t_in=19.0, t_in_max=19.2, t_out=24.5,
                       rh_out=50.0, cil=23.0, hodina=14.0), p, N)
    assert r.kod == "bez_ucinku"


# --------------------- kondenzace na skle

def test_max_vlhkost_klesa_s_mrazem():
    """V mrazu má sklo okolo pěti stupňů a rosný bod ho dohoní dřív,
    než vlhkost dojde na nastavenou mez."""
    from core import max_vlhkost
    v10 = max_vlhkost(22.0, 10.0, 0.2)
    v0 = max_vlhkost(22.0, 0.0, 0.2)
    v15 = max_vlhkost(22.0, -15.0, 0.2)
    assert v10 > v0 > v15
    assert 55 < v15 < 65          # kolem 59 %


def test_horsi_sklo_snese_mene():
    from core import max_vlhkost
    trojsklo = max_vlhkost(22.0, -5.0, 0.08)
    dvojsklo = max_vlhkost(22.0, -5.0, 0.2)
    jednoduche = max_vlhkost(22.0, -5.0, 0.55)
    assert trojsklo > dvojsklo > jednoduche
    assert jednoduche < 45


def test_v_teple_strop_neomezuje():
    """V létě sklo chladné není, takže se vlhkost neřeší."""
    from core import max_vlhkost
    assert max_vlhkost(22.0, 24.0, 0.2) == 100.0


def test_teplota_skla():
    from core import teplota_skla
    assert teplota_skla(22.0, -5.0, 0.0) == 22.0      # ideální okno
    assert teplota_skla(22.0, -5.0, 0.2) == 16.6
    assert teplota_skla(22.0, 22.0, 0.5) == 22.0      # bez rozdílu nic






# --------------------- denní hystereze obemyká cíl







# --------------------- proč se kvůli teplotě neotvírá





def test_zavre_kdyz_vzduch_prestane_pomahat():
    """Chladili jsme a venku se oteplilo — držet okno otevřené pak
    znamená tahat dovnitř, co nechceme."""
    p = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
              komfort_start=24.4)
    r = rozhodni(stary(co2=500, t_in=23.5, t_in_max=23.8, t_out=25.0,
                       rh_out=50.0, cil=22.2, hodina=14.0), p, N)
    assert r.akce is Akce.ZAVRIT and "už nechladí" in r.duvod
    assert p.chladi is False

    p2 = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True, rezim="komfort",
               komfort_start=19.0)
    r2 = rozhodni(stary(co2=500, t_in=20.0, t_in_max=20.3, t_out=15.0,
                        rh_out=50.0, cil=22.2, hodina=14.0), p2, N)
    assert r2.akce is Akce.ZAVRIT and "už neohřívá" in r2.duvod




def test_kontrola_ucinku_ceka_na_konec_drzeni():
    """Kontrolovat dřív, než se smí zavřít, nemá smysl — zavřít stejně
    nejde, takže se bere ta delší z obou dob."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=21 * 60)

    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 15 * 60, ucinek_co2=1100,
              ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0), p, nast)
    assert r.kod != "bez_ucinku"          # 15 min < 21 min držení

    p2 = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
               ucinek_od_s=100000 - 22 * 60, ucinek_co2=1100,
               ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r2 = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                        cil=22.0, hodina=14.0), p2, nast)
    assert r2.kod == "bez_ucinku"
    # uvádí se skutečně uplynulá doba, ne ta nastavená
    assert "za 22 min" in r2.duvod




def test_pozorovani_zacina_otevrenim():
    """Nové otevření měří od nuly, ne od toho předchozího."""
    p = Pamet(otevreno=False, cas_povelu_s=0, rezim="pulz")
    r = rozhodni(Vstup(co2=1200, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0, cas_s=200000), p, N)
    assert r.akce is Akce.OTEVRIT
    assert p.ucinek_od_s == 200000
    assert p.ucinek_co2 == 1200


def test_marne_vetrani_pocita_pokusy():
    """Jinak se za dvacet minut otevře znovu a zjistí se totéž."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 22 * 60, ucinek_co2=1100,
              ucinek_t_in=21.0, pulzy_za_sebou=2, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert r.kod == "bez_ucinku"
    assert p.pulzy_za_sebou == 3          # pauza se tím zdvojnásobí


def test_jedna_doba_na_vse():
    """Dvě různé doby na jednu věc jen pletly."""
    from core import Nastaveni as N_
    assert not hasattr(N_(), "ucinek_po_s")


# --------------------- čekání na změnu venkovních podmínek

def test_po_marnem_pokusu_ceka_na_zmenu_venku():
    """Čas je jen zástupná veličina — skutečný důvod, proč to nešlo,
    bylo venku."""
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=2.0, nejdriv_znovu_s=3600)

    def zkus(cas, t_out, co2=500):
        p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
                  marne_t_out=20.0)
        return rozhodni(Vstup(co2=co2, t_in=24.5, t_in_max=24.8,
                              t_out=t_out, rh_out=50.0,
                              cil=22.0, hodina=14.0, cas_s=cas), p, nast)

    # venku se nic nezměnilo → čeká se
    assert zkus(100000 + 600, 20.0).akce is not Akce.OTEVRIT
    assert zkus(100000 + 1800, 20.0).akce is not Akce.OTEVRIT

    # ochladilo se o dva stupně → zkusí hned, nečeká na hodinu
    assert zkus(100000 + 600, 18.0).akce is Akce.OTEVRIT

    # a po hodině se zkusí tak jako tak
    assert zkus(100000 + 4200, 20.0).akce is Akce.OTEVRIT

    # krize CO2 to obejde vždycky
    assert zkus(100000 + 600, 20.0, co2=1400).akce is Akce.OTEVRIT


def test_cas_je_strop_ne_dalsi_podminka():
    """Když se ochladí dřív, zkusí se dřív — čas jen hlídá, aby se
    nečekalo věčně."""
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=2.0, nejdriv_znovu_s=3600)
    p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
              marne_t_out=20.0)
    r = rozhodni(Vstup(co2=500, t_in=24.5, t_in_max=24.8, t_out=15.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=100000 + 600), p, nast)
    assert r.akce is Akce.OTEVRIT


def test_marny_pokus_si_pamatuje_podminky():
    p = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
              komfort_start=25.0, ucinek_od_s=100000 - 22 * 60,
              ucinek_co2=500, ucinek_t_in=24.0)
    r = rozhodni(Vstup(co2=500, t_in=24.5, t_in_max=24.8, t_out=20.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=100000), p, N)
    assert r.kod == "bez_ucinku"
    assert p.marne_t_out == 20.0


def test_hlaska_rozlisi_zhorseni():
    """Nehýbe se to je něco jiného než nevyplácí se to."""
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              ucinek_od_s=100000 - 1800, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r = rozhodni(stary(co2=1200, t_in=20.8, t_in_max=21.0, t_out=12.0,
                       cil=22.0, hodina=14.0), p, N)
    assert "nevyplácí se to" in r.duvod

    p2 = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
               ucinek_od_s=100000 - 1800, ucinek_co2=1100,
               ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    r2 = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                        cil=22.0, hodina=14.0), p2, N)
    assert "nehýbe se to" in r2.duvod


# --------------------- nárazový režim na obě strany

def test_narazovy_rezim_plati_soumerne():
    """V mrazu i v horku je venku tak jiný vzduch, že se otevírá jen
    z důvodu, ne pro pohodu."""
    from core import Nastaveni as N_
    nast = N_(narazove_odstup=15.0)      # cíl 22 → mimo 7 až 37

    def zkus(t_out, rh=50.0):
        p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
                  komfort_start=21.5)
        return rozhodni(stary(co2=500, t_in=21.5, t_in_max=21.7,
                              t_out=t_out, rh_out=rh, cil=22.0,
                              hodina=14.0), p, nast)

    # venku 10 je pod cílem, takže otevřením se k cíli nepřiblížíme —
    # zavírá se, ale z jiného důvodu než kvůli nárazovému režimu
    assert "nárazov" not in zkus(10.0).duvod
    assert "jen pro pohodu" in zkus(5.0).duvod   # mráz
    # v horku: suchý vzduch, ať do toho nemluví rosný bod
    assert "jen pro pohodu" in zkus(40.0, rh=10.0).duvod


def test_narazovy_pulz_zavre_hned_po_splneni():
    """Nečeká se na dojetí cyklu, zavře se, jakmile důvod pomine.

    Hláška přitom slibuje čas, ne splnění podmínky: pulz dojede a
    zavře se i se špatným vzduchem, takže „zavřu, jakmile důvod
    pomine" byl slib, který se neplnil."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=900, t_in=21.0, t_in_max=21.2, t_out=14.5,
                       cil=25.5, narazove=True), p, N)
    assert r.akce is Akce.OTEVRIT
    assert "nárazově nejvýš na" in r.duvod
    assert "pomine" not in r.duvod
    assert p.narazove_pulz
    # a zavře se, jakmile je vyvětráno — bez čekání na dobu držení
    p2 = Pamet(otevreno=True, cas_povelu_s=100000 - 300,
               narazove_pulz=True, vetra_se=True, rezim="pulz")
    r2 = rozhodni(stary(co2=450, t_in=21.0, t_in_max=21.2, t_out=14.5,
                        cil=22.0), p2, N)
    assert r2.akce is Akce.ZAVRIT, r2.duvod


def test_narazove_zavira_bez_cekani_na_drzeni():
    """Bez tohohle by nárazové větrání nedělalo nic jiného než běžné —
    povel zavřít by se o dobu držení zdržel."""
    from core import Nastaveni as N_
    nast = N_(narazove_odstup=4.0, min_drzeni_s=21 * 60)

    def zkus(narazove):
        p = Pamet(otevreno=True, cas_povelu_s=100000 - 300, rezim="pulz",
                  vetra_se=True)
        return rozhodni(Vstup(co2=500, t_in=21.0, t_in_max=21.2,
                              t_out=5.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, narazove=narazove,
                              cas_s=100000), p, nast)

    assert zkus(False).akce is Akce.NIC          # drží stav
    assert zkus(True).akce is Akce.ZAVRIT        # zavře hned


def test_narazove_pozna_se_z_pulzu_ne_z_prahu():
    """Příznak zvenčí platí, dokud je CO2 nad prahem otevření, kdežto
    zavírá se až pod prahem zavření. V tu chvíli je příznak dávno pryč,
    takže se nárazové větrání nestihlo zavřít hned nikdy."""
    from core import Nastaveni as N_
    nast = N_(narazove_odstup=4.0, min_drzeni_s=21 * 60)

    def zkus(pulz):
        p = Pamet(otevreno=True, cas_povelu_s=100000 - 300, rezim="pulz",
                  vetra_se=True, narazove_pulz=pulz)
        return rozhodni(Vstup(co2=500, t_in=19.0, t_in_max=19.2,
                              t_out=2.0, rh_out=50.0, cil=20.5,
                              hodina=8.0, narazove=False,
                              cas_s=100000), p, nast)

    # takhle to vypadá doopravdy: vyvětráno, příznak zvenčí už neplatí
    r = zkus(True)
    assert r.akce is Akce.ZAVRIT and r.kod == "cisto"
    assert zkus(False).akce is Akce.NIC           # běžné větrání drží


def test_narazove_slibuje_jen_to_co_udela():
    """Hláška „zavřu hned" se brala z téhož příznaku, takže slibovala
    něco, co se v tu chvíli už stát nemohlo."""
    from core import Nastaveni as N_, ocekavani
    nast = N_(narazove_odstup=4.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz",
              vetra_se=True, narazove_pulz=True)
    radky = ocekavani(Vstup(co2=900, t_in=19.0, t_in_max=19.2, t_out=2.0,
                            rh_out=50.0, cil=20.5, hodina=8.0,
                            narazove=False, cas_s=100000), p, nast)
    assert any("nárazový režim" in r for r in radky)




def test_predvetrani_vetra_az_do_cista():
    """Začínat na osmi stovkách CO2 ve chvíli, kdy se byt zaplní, je
    pozdě — před návštěvou se proto větrá až na čistou hodnotu."""
    from core import Nastaveni as N_
    nast = N_(co2_otevrit=800, co2_zavrit=700, narazove_odstup=15.0)

    def zkus(co2, predvetrat):
        p = Pamet(otevreno=False, cas_povelu_s=0)
        return rozhodni(Vstup(co2=co2, t_in=22.0, t_in_max=22.2,
                              t_out=14.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=100000,
                              predvetrat=predvetrat), p, nast)

    # mezi prahy: běžně se neotvírá, před návštěvou ano
    assert zkus(750, False).akce is not Akce.OTEVRIT
    assert zkus(750, True).akce is Akce.OTEVRIT
    # pod čistou hodnotou není co řešit ani před návštěvou
    assert zkus(650, True).akce is not Akce.OTEVRIT


# --------------------- venkovní vzduch na správné straně cíle

def test_neotevira_kdyz_je_venku_na_spatne_strane():
    """Cíl 21,9, v pokoji 22,7, venku 22,5: otevřením se k cíli
    nepřiblížíme, jen se zastavíme o kus výš."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=1.5)

    # nad pásmem: vzduch nedosáhne k doběhu, takže se zavře
    for t_max in (24.5, 26.0):
        p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
                  komfort_start=22.0)
        r = rozhodni(stary(co2=500, t_in=22.7, t_in_max=t_max, t_out=22.5,
                           rh_out=50.0, cil=21.9, hodina=14.0), p, nast)
        assert r.akce is Akce.ZAVRIT, t_max
        assert "nestačí" in r.duvod
        assert p.chladi is False


def test_chlazeni_v_horku_zustava_mozne():
    """Cíl se v létě sám zvedá, takže se tím chlazení neblokuje."""
    from core import Nastaveni as N_
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=26.5, t_in_max=27.5, t_out=21.0,
                       rh_out=50.0, cil=25.5, hodina=14.0), p,
                 N_(hyst_den_otevrit=1.5))
    assert r.akce is Akce.OTEVRIT and p.chladi is True


def test_ohrev_nepusti_vedro_do_prehrate_mistnosti():
    """Kuchyň 27, ložnice 22, venku 29. Nejchladnější čidlo volá po
    teple, ale do přehřáté kuchyně ho pouštět nechceme."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=550, t_in=22, t_in_max=27, t_out=29,
                       rh_out=50.0, cil=25, hodina=14.0), p, N)
    assert r.akce is not Akce.OTEVRIT
    assert p.ohrivam is False


def test_co2_vetra_i_kdyz_venku_nepomuze():
    """Dusno přebíjí teplotu — jinak by se v zimě nevyvětralo nikdy."""
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=1200, t_in=21.5, t_in_max=21.7, t_out=10.0,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, N)
    assert r.akce is Akce.OTEVRIT and "CO2" in r.duvod


def test_po_marnem_pokusu_ceka_i_vetrani_kvuli_co2():
    """Dřív prošlo větrání kvůli CO2 a za dvacet minut se zkusilo
    totéž, co minule nezabralo."""
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=2.0, nejdriv_znovu_s=3600)

    def zkus(cas_min, t_out=20.0, co2=900, vetrat=False):
        p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
                  marne_t_out=20.0)
        return rozhodni(Vstup(co2=co2, t_in=21.5, t_in_max=21.7,
                              t_out=t_out, rh_out=50.0, cil=22.0,
                              hodina=14.0, vetrat=vetrat,
                              cas_s=100000 + cas_min * 60), p, nast)

    assert zkus(22).akce is not Akce.OTEVRIT      # čeká se
    assert zkus(65).akce is Akce.OTEVRIT          # strop vypršel
    assert zkus(22, t_out=18.0).akce is Akce.OTEVRIT   # venku se změnilo
    assert zkus(22, co2=1400).akce is Akce.OTEVRIT     # krize
    assert zkus(22, vetrat=True).akce is Akce.OTEVRIT  # ruční žádost


def test_nula_vypne_jen_cekani_na_podminky():
    """Dřív nula vypnula celou bránu a zbyla jen doba držení polohy,
    takže se zkoušelo každých dvacet minut."""
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=0.0, nejdriv_znovu_s=3600,
              min_drzeni_s=21 * 60)

    def zkus(cas_min, t_out=19.0):
        p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
                  marne_t_out=20.0)
        return rozhodni(Vstup(co2=500, t_in=25.0, t_in_max=25.5,
                              t_out=t_out, rh_out=50.0, cil=22.0,
                              hodina=14.0,
                              cas_s=100000 + cas_min * 60), p, nast)

    assert zkus(22).akce is not Akce.OTEVRIT      # strop platí dál
    assert zkus(45).akce is not Akce.OTEVRIT
    assert zkus(65, t_out=15.0).akce is Akce.OTEVRIT   # až po stropu

    # a se změnou podmínek vypnutou se na ni nečeká
    assert "na změnu venku" not in zkus(22).duvod
    assert "ještě" in zkus(22).duvod


# --------------- marný pokus se zapomene, když jeho důvod zmizel

def _po_marnem(proc, **kw):
    """Paměť po marném pokusu: zavřeno, čeká se na změnu venku."""
    p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
              marne_t_out=20.0, marne_proc=proc, pulzy_za_sebou=3,
              pauza_do_s=100000 + 3600)
    for k, val in kw.items():
        setattr(p, k, val)
    return p


def _krok_po_marnem(p, **kw):
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=2.0, nejdriv_znovu_s=3600)
    vstup = dict(co2=500, t_in=22.0, t_in_max=22.2, t_out=20.0,
                 rh_out=50.0, cil=22.0, hodina=14.0, cas_s=100000 + 600)
    vstup.update(kw)
    return rozhodni(Vstup(**vstup), p, nast)


def test_marny_pokus_se_zapomene_az_na_cili():
    """Teplota na cíli znamená, že není co odkládat — karta jinak
    slibovala pokus, ke kterému nedojde, a žebřík pauz zůstával
    nahoře."""
    p = _po_marnem("chlazeni")
    r = _krok_po_marnem(p, t_in=21.6, t_in_max=21.8)
    assert "nepomohlo, čekám" not in r.duvod
    assert p.marne_od_s == 0.0 and p.marne_proc == ""
    assert p.pulzy_za_sebou == 0 and p.pauza_do_s == 0.0


def test_pod_prahem_otevreni_se_marny_pokus_jeste_nezapomina():
    """Práh otevření je tentýž, kterým se větrání spouští: kdyby se
    pod ním zapomínalo, bylo by jedno přesný opak druhého a čekání by
    nemělo kdy platit. Pokoj o desetinu klesne, paměť se smaže, pokoj
    se ohřeje zpátky a otevře se znovu, přestože se venku nic
    nezměnilo."""
    p = _po_marnem("chlazeni")
    # 0,2 °C nad cílem: pod prahem otevření (cíl + 2,5), ale ne na cíli
    r = _krok_po_marnem(p, t_in=22.0, t_in_max=22.2)
    assert "nepomohlo, čekám" in r.duvod
    assert p.marne_od_s > 0 and p.marne_proc == "chlazeni"


def test_vzduch_se_zapomina_az_pod_prahem_zavreni():
    """U vzduchu je tou „návratovou" hodnotou práh zavření: mezi ním
    a prahem otevření je pásmo, kde by stačilo zakmitání o pár desítek
    ppm a čekání by bylo pryč."""
    p = _po_marnem("vzduch")
    # mezi prahem zavření (700) a otevření (800) se ještě čeká
    r = _krok_po_marnem(p, co2=750)
    assert "nepomohlo, čekám" in r.duvod
    p2 = _po_marnem("vzduch")
    r2 = _krok_po_marnem(p2, co2=650)
    assert "nepomohlo, čekám" not in r2.duvod
    assert p2.marne_od_s == 0.0


def test_nad_pasmem_se_marny_pokus_drzi():
    """Případ, pro který couvání vzniklo: pokoj je dál nad pásmem, takže
    zapomenout by znamenalo zkusit totéž, co nepomohlo."""
    # venku je dál čím chladit a venkovní teplota se skoro nezměnila
    p = _po_marnem("chlazeni", marne_t_out=16.0)
    r = _krok_po_marnem(p, t_in=25.0, t_in_max=25.5, t_out=15.5)
    assert "nepomohlo, čekám" in r.duvod
    # a je vidět, co se nepovedlo — jinak se nepozná, čím čekání skončí
    assert "s chlazením" in r.duvod
    assert p.marne_od_s == 100000 and p.pulzy_za_sebou == 3


def test_vzduch_nestacici_venku_neni_zmizely_duvod():
    """Venkovní vzduch, který zrovna nestačí, je překážka dočasná —
    na jeho změnu se čeká dál."""
    p = _po_marnem("chlazeni")
    r = _krok_po_marnem(p, t_in=25.0, t_in_max=25.5, t_out=20.0)
    assert "nepomohlo, čekám" in r.duvod
    assert p.marne_od_s == 100000


def test_marne_vetrani_pro_pohodu_se_nezapomina():
    """Pohoda žádný důvod nemá, takže by nebylo co zmizet — a bez téhle
    výjimky by se okno v příjemném dni otevíralo a zavíralo dokola."""
    p = _po_marnem("pohoda")
    r = _krok_po_marnem(p)
    assert "nepomohlo, čekám" in r.duvod
    assert p.marne_od_s == 100000


def test_marny_pokus_kvuli_vzduchu_se_zapomene_po_vycisteni():
    p = _po_marnem("vzduch")
    _krok_po_marnem(p, co2=500)
    assert p.marne_od_s == 0.0

    p2 = _po_marnem("vzduch")
    r2 = _krok_po_marnem(p2, co2=1000)
    assert "nepomohlo, čekám" in r2.duvod
    assert p2.marne_od_s == 100000


def test_zadost_souseda_zapomenuti_zdrzi():
    """Soused bez okna chce dál chladit, tak tu potřeba nezmizela."""
    p = _po_marnem("chlazeni")
    r = _krok_po_marnem(p, cizi_chlazeni=True)
    assert "nepomohlo, čekám" in r.duvod
    assert p.marne_od_s == 100000


def test_duvod_marneho_pokusu_se_bere_z_rezimu():
    """Větrání kvůli CO2 v teplém pokoji není marné chlazení a čekat
    kvůli němu na chladnější vzduch nemá smysl."""
    from core import Nastaveni as N_, _marne_proc
    nast = N_(min_drzeni_s=20 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=23.0,
              ucinek_bez_zlepseni=1)
    r = rozhodni(Vstup(co2=1100, t_in=23.0, t_in_max=23.2, t_out=12.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=Z + 21 * 60), p, nast)
    assert r.akce is Akce.ZAVRIT
    assert p.marne_proc == "vzduch"      # ne „chlazeni" podle teploty

    assert _marne_proc(Pamet(chladi=True)) == "chlazeni"
    assert _marne_proc(Pamet(ohrivam=True)) == "ohrev"
    assert _marne_proc(Pamet(rezim="komfort")) == "pohoda"


# --------------- vzduch musí dosáhnout tam, kam větrání dojede





def test_zmena_venku_plati_jen_spravnym_smerem():
    """Chlazení zachrání jen chladnější vzduch, ohřev jen teplejší.
    Opačný posun situaci nezlepší, jen ji otočí."""
    from core import Nastaveni as N_
    nast = N_(zmena_podminek=2.0, nejdriv_znovu_s=3600)

    def zkus(smer, t_out):
        p = Pamet(otevreno=False, cas_povelu_s=0, marne_od_s=100000,
                  marne_t_out=20.0, marne_proc=smer)
        return rozhodni(Vstup(co2=500, t_in=25.0, t_in_max=25.5,
                              t_out=t_out, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=100000 + 1200), p, nast)

    # po marném chlazení pomůže jen ochlazení
    assert zkus("chlazeni", 15.0).akce is Akce.OTEVRIT
    assert zkus("chlazeni", 22.0).akce is not Akce.OTEVRIT








def test_pri_rucnim_zasahu_se_neslibuje_nic_dalsiho():
    """Automatika do okna nemluví, takže řádky o zavírání by slibovaly
    něco, co se nestane."""
    from core import ocekavani
    p = Pamet(otevreno=True, cas_povelu_s=99000, rucni_do_s=100000 + 29 * 60,
              rezim="pulz", vetra_se=True)
    v = Vstup(co2=542, t_in=19.7, t_in_max=19.9, t_out=12.0, cil=21.0,
              hodina=14.0, cas_s=100000)
    radky = ocekavani(v, p, N)

    assert len(radky) == 2
    assert "sáhl jsi na okno" in radky[0]
    assert "nouzovém větrání" in radky[1]
    assert not any("zavřu při poklesu" in x for x in radky)
    assert not any("držím stav" in x for x in radky)


# ============ pásmo kolem cíle a absolutní pojistky ============

def test_pasmo_otevira_na_odchylce_a_zavira_za_cilem():
    """Otevře se při odchylce od cíle, dojede na protější stranu —
    a obojí má vlastní číslo, takže pásmo může být nesouměrné."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0)
    # cíl 22 → chladit od 24,5, dojet na 21,0

    p = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=24.0, t_in_max=24.2, t_out=18.0,
                   rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert p.chladi is False          # ještě pod horní hranou

    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=500, t_in=24.4, t_in_max=24.6, t_out=18.0,
                        rh_out=50.0, cil=22.0, hodina=14.0), p2, nast)
    assert r2.akce is Akce.OTEVRIT and p2.chladi is True

    # dojede pod cíl, až na 21,0
    p3 = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
               komfort_start=24.6)
    r3 = rozhodni(stary(co2=500, t_in=21.3, t_in_max=21.5, t_out=18.0,
                        rh_out=50.0, cil=22.0, hodina=14.0), p3, nast)
    assert r3.akce is not Akce.ZAVRIT

    p4 = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
               komfort_start=24.6)
    r4 = rozhodni(stary(co2=500, t_in=20.8, t_in_max=20.9, t_out=18.0,
                        rh_out=50.0, cil=22.0, hodina=14.0), p4, nast)
    assert r4.akce is Akce.ZAVRIT


def test_pasmo_muze_byt_nesoumerne():
    """Zavírací hodnota smí být nula: pak se dojede přesně na cíl."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=3.0, hyst_den_zavrit=0.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
              komfort_start=25.5)
    r = rozhodni(stary(co2=500, t_in=22.1, t_in_max=22.3, t_out=18.0,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert r.akce is not Akce.ZAVRIT      # ještě nad cílem

    p2 = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
               komfort_start=25.5)
    r2 = rozhodni(stary(co2=500, t_in=21.8, t_in_max=21.9, t_out=18.0,
                        rh_out=50.0, cil=22.0, hodina=14.0), p2, nast)
    assert r2.akce is Akce.ZAVRIT


def test_noc_ma_vlastni_pasmo():
    """V noci se obvykle nastavuje širší pásmo, aby okno nejezdilo."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=1.0, hyst_noc_otevrit=4.0)

    # ve dne by se při 23,2 už chladilo
    p = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=23.0, t_in_max=23.2, t_out=18.0,
                   rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert p.chladi is True

    # v noci je hrana na 26,0, takže se nechladí
    p2 = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=23.0, t_in_max=23.2, t_out=18.0,
                   rh_out=50.0, cil=22.0, hodina=2.0), p2, nast)
    assert p2.chladi is False


def test_pojistka_zavre_at_je_duvod_jakykoli():
    """Větrání kvůli CO2 čeká na vyvětrání; o prochladnutí se stará
    pojistka, ne hrana pásma."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=18.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz", vetra_se=True)
    r = rozhodni(stary(co2=1200, t_in=17.8, t_in_max=18.0, t_out=5.0,
                       rh_out=50.0, cil=21.0, hodina=14.0), p, nast)
    assert r.akce is Akce.ZAVRIT and r.kod == "pojistka"
    assert "17.8" in r.duvod


def test_pojistka_proti_prehrati():
    from core import Nastaveni as N_
    nast = N_(mez_horni=27.0)
    p = Pamet(otevreno=True, cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=26.5, t_in_max=27.5, t_out=31.0,
                       rh_out=30.0, cil=25.5, hodina=14.0), p, nast)
    assert r.akce is Akce.ZAVRIT and r.kod == "pojistka"


def test_pojistka_nezavre_okno_ktere_pomaha():
    """Zavřít okno, které zrovna chladí přehřátý pokoj, by bylo proti
    smyslu — pojistka chrání před větráním, ne před teplotou."""
    from core import Nastaveni as N_
    nast = N_(mez_horni=27.0, hyst_den_otevrit=1.5)
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=26.5, t_in_max=27.5, t_out=21.0,
                       rh_out=50.0, cil=25.5, hodina=14.0), p, nast)
    assert r.akce is Akce.OTEVRIT and p.chladi is True


def test_pojistku_obejde_jen_rucni_zadost():
    from core import Nastaveni as N_
    nast = N_(mez_dolni=18.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz", vetra_se=True)
    r = rozhodni(stary(co2=1400, t_in=17.0, t_in_max=17.2, t_out=5.0,
                       rh_out=50.0, cil=21.0, hodina=14.0, vetrat=True),
                 p, nast)
    assert r.akce is not Akce.ZAVRIT


def test_vetrani_kvuli_co2_ceka_na_vyvetrani():
    """Dřív se zavíralo na dolní hraně i s dusnem a hned se otevíralo
    znovu."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=15.0, hyst_den_zavrit=1.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz", vetra_se=True)
    r = rozhodni(stary(co2=1200, t_in=19.5, t_in_max=19.7, t_out=5.0,
                       rh_out=50.0, cil=21.0, hodina=14.0), p, nast)
    assert r.akce is not Akce.ZAVRIT
    assert "větrá se" in r.duvod


def test_pro_pohodu_se_da_vypnout():
    """Vypnutím se okno bude otevírat jen z důvodu."""
    from core import Nastaveni as N_
    nast = N_(pro_pohodu=False)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="komfort",
              komfort_start=21.8)
    r = rozhodni(stary(co2=500, t_in=21.8, t_in_max=22.0, t_out=20.5,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert r.akce is Akce.ZAVRIT
    assert "pro pohodu se neotvírá" in r.duvod

    # zapnuté to otevře
    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=500, t_in=21.8, t_in_max=22.0, t_out=20.5,
                        rh_out=50.0, cil=22.0, hodina=14.0), p2, N_())
    assert r2.akce is Akce.OTEVRIT


def test_stupnice_ukaze_jen_to_co_plati():
    """Sedm čísel, z nichž šest nic neznamená, je k ničemu: dojezdy
    jen v odpovídajícím režimu, pojistky jen když jsou nejblíž."""
    from core import pasmo_text
    t = "\n".join(pasmo_text(22.0, 23.0, 2.5, 1.0, 18.0, 27.0,
                             otevreno=False, t_max=23.2))
    assert "začnu chladit" in t and "cíl" in t
    assert "pojistka" not in t          # daleko, nepatří do obrázku
    assert "dojede" not in t            # nechladí se ani neohřívá

    # při chlazení přibude jeho dojezd
    t2 = "\n".join(pasmo_text(22.0, 23.0, 2.5, 1.0, 18.0, 27.0,
                              otevreno=True, t_max=25.0, chladi=True))
    assert "chlazení dojede" in t2
    assert "ohřev dojede" not in t2

    # a pojistka, když je hned za teplotou
    t3 = "\n".join(pasmo_text(22.0, 18.4, 2.5, 1.0, 18.0, 27.0,
                              otevreno=True, t_max=18.6))
    assert "pojistka: tady zavřu" in t3


def test_stupnice_v_noci_mluvi_o_nocnim_pasmu():
    from core import pasmo_text
    t = "\n".join(pasmo_text(22.0, 21.0, 4.0, 1.5, 18.0, 27.0,
                             otevreno=True, noc=True, t_max=21.2,
                             ohrivam=True))
    assert "začnu ohřívat" in t and "ohřev dojede" in t


# ============ doplněné pokrytí nového modelu ============

def test_ohrev_dojede_nad_cil():
    """Zrcadlově k chlazení: ohřev končí nad cílem, ne na něm."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0)
    # cíl 22 → ohřívat od 19,5, dojet na 23,0, venku aspoň 25,0 + rezerva

    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=19.2, t_in_max=19.4, t_out=25.5,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert r.akce is Akce.OTEVRIT and p.ohrivam is True

    p2 = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True,
               rezim="komfort", komfort_start=19.4)
    r2 = rozhodni(stary(co2=500, t_in=22.5, t_in_max=22.7, t_out=25.5,
                        rh_out=50.0, cil=22.0, hodina=14.0), p2, nast)
    assert r2.akce is not Akce.ZAVRIT      # ještě pod horní hranou

    p3 = Pamet(otevreno=True, cas_povelu_s=0, ohrivam=True,
               rezim="komfort", komfort_start=19.4)
    r3 = rozhodni(stary(co2=500, t_in=23.2, t_in_max=23.4, t_out=25.5,
                        rh_out=50.0, cil=22.0, hodina=14.0), p3, nast)
    assert r3.akce is Akce.ZAVRIT


def test_ve_spanku_rozhoduje_jen_co2():
    """Teplota okno ve spánku neotvírá ani nezavírá; drží ji pojistky."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=16.0, co2_noc_krize=1250.0, co2_zavrit=700.0)

    # běžné dusno neotevře
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=10.0,
                       cil=21.0, hodina=3.0, spanek=True), p, nast)
    assert r.akce is not Akce.OTEVRIT

    # krize ano
    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=1400, t_in=21.0, t_in_max=21.2, t_out=10.0,
                        cil=21.0, hodina=3.0, spanek=True), p2, nast)
    assert r2.akce is Akce.OTEVRIT

    # a zavře se po vyvětrání, ne na nočním prahu
    p3 = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc", vetra_se=True)
    r3 = rozhodni(stary(co2=900, t_in=20.0, t_in_max=20.2, t_out=10.0,
                        cil=21.0, hodina=3.0, spanek=True), p3, nast)
    assert r3.akce is not Akce.ZAVRIT

    p4 = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc", vetra_se=True)
    r4 = rozhodni(stary(co2=650, t_in=20.0, t_in_max=20.2, t_out=10.0,
                        cil=21.0, hodina=3.0, spanek=True), p4, nast)
    assert r4.akce is Akce.ZAVRIT and "vyvětráno" in r4.duvod


def test_v_noci_bez_spanku_otevira_nocni_prah():
    from core import Nastaveni as N_
    nast = N_(co2_noc=1000.0, mez_dolni=16.0)
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=1100, t_in=21.0, t_in_max=21.2, t_out=10.0,
                       cil=21.0, hodina=3.0), p, nast)
    assert r.akce is Akce.OTEVRIT

    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=900, t_in=21.0, t_in_max=21.2, t_out=10.0,
                        cil=21.0, hodina=3.0), p2, nast)
    assert r2.akce is not Akce.OTEVRIT


def test_pojistka_plati_i_ve_spanku():
    """Jedna hodnota bez výjimky — dřív se ve spánku zavíralo jinde."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=18.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="noc", vetra_se=True)
    r = rozhodni(stary(co2=1400, t_in=17.5, t_in_max=17.7, t_out=2.0,
                       cil=21.0, hodina=3.0, spanek=True), p, nast)
    assert r.akce is Akce.ZAVRIT and r.kod == "pojistka"


def test_pojistka_nebrani_ohrevu_zdola():
    """Pod spodní mezí při teplejším venku je otevření to, co pomůže."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=18.0)
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=17.0, t_in_max=17.2, t_out=25.0,
                       rh_out=40.0, cil=21.0, hodina=14.0), p, nast)
    assert r.akce is Akce.OTEVRIT and p.ohrivam is True


def test_stupnice_jmenuje_soupatka():
    """Bez toho se v pěti číslech kolem cíle nikdo nevyzná."""
    from core import pasmo_jen_stupnice, pasmo_text
    radky = pasmo_jen_stupnice(pasmo_text(
        22.0, 18.4, 2.5, 1.0, 18.0, 27.0, otevreno=True, t_max=25.0,
        chladi=True))
    t = "\n".join(radky)
    assert "začnu chladit" in t and "chlazení dojede" in t
    assert "pojistka" in t
    # a pořád se to vejde do řádku
    for radek in radky:
        assert len(radek) <= 45, radek


def test_narazovy_rezim_nebrani_teplotnimu_vetrani():
    """Zakazuje jen otevírání pro pohodu, takže mezi překážky
    teplotního větrání nepatří."""
    from core import Nastaveni as N_, proc_neotevira
    nast = N_(narazove_odstup=6.0)
    v = Vstup(co2=641, t_in=23.2, t_in_max=23.4, t_out=12.0, rh_out=50.0,
              cil=22.2, cas_s=1)
    assert proc_neotevira(v, nast, 23.2, 23.4) == ""


def test_vzduch_musi_byt_za_dojezdem():
    """Bez rezervy se cyklus doplazí k hraně a nikdy ji nepřejde,
    takže větrání dojezd nedokončí a jen vystydne."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0,
              rezerva_venku=2.0)
    # cíl 22 → dojezd 21,0 → venku musí být pod 19,0

    def chladi(t_out):
        p = Pamet(cas_povelu_s=0)
        rozhodni(stary(co2=500, t_in=24.4, t_in_max=24.8, t_out=t_out,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
        return p.chladi

    assert chladi(20.0) is False      # pod dojezdem, ale bez rezervy
    assert chladi(19.5) is False
    assert chladi(18.5) is True

    # bez rezervy stačí být pod dojezdem
    bez = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0, rezerva_venku=0.0)
    p = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=24.4, t_in_max=24.8, t_out=20.5,
                   rh_out=50.0, cil=22.0, hodina=14.0), p, bez)
    assert p.chladi is True


def test_rezerva_plati_i_pro_ohrev():
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0,
              rezerva_venku=2.0)
    # cíl 22 → dojezd 23,0 → venku musí být nad 25,0

    def ohriva(t_out):
        p = Pamet(cas_povelu_s=0)
        rozhodni(stary(co2=500, t_in=19.2, t_in_max=19.4, t_out=t_out,
                       rh_out=40.0, cil=22.0, hodina=14.0), p, nast)
        return p.ohrivam

    assert ohriva(24.0) is False
    assert ohriva(25.5) is True


def test_stupnice_ukaze_kam_se_teplota_hybe():
    from core import pasmo_jen_stupnice, pasmo_text

    def znacka(trend):
        radky = pasmo_jen_stupnice(pasmo_text(
            22.0, 23.0, 2.5, 1.0, 18.0, 27.0, otevreno=False,
            t_max=23.2, trend=trend))
        return next(r for r in radky if "teď" in r)

    assert "↑" in znacka(1)
    assert "↓" in znacka(-1)
    assert "↑" not in znacka(0) and "↓" not in znacka(0)


def test_couvani_neni_drzeni_stavu():
    """Couvání posouvalo čas posledního povelu do budoucnosti, takže se
    tvářilo jako držení stavu a drželo i den po zavření kvůli větru."""
    from core import Nastaveni as N_, ocekavani
    nast = N_(min_drzeni_s=21 * 60)

    # den po povelu, couvání dávno vypršelo
    p = Pamet(otevreno=False, cas_povelu_s=100000 - 1127 * 60,
              pauza_do_s=100000 - 900 * 60)
    t = ocekavani(Vstup(co2=576, t_in=23.3, cil=22.2, t_out=18.0,
                        cas_s=100000), p, nast)
    assert not any("držím stav" in x for x in t)
    assert not any("couvám" in x for x in t)

    # s běžícím couváním se to pojmenuje pravdivě
    p2 = Pamet(otevreno=False, cas_povelu_s=100000 - 1127 * 60,
               pauza_do_s=100000 + 2400)
    t2 = ocekavani(Vstup(co2=576, t_in=23.3, cil=22.2, t_out=18.0,
                         cas_s=100000), p2, nast)
    assert any("couvám po marném větrání, zkusím za 40 min" in x
               for x in t2)


def test_couvani_brzdi_jen_otevirani():
    """Zavřít se smí vždycky, jinak by okno zůstalo otevřené kvůli
    pauze."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=0)

    p = Pamet(otevreno=False, cas_povelu_s=0, pauza_do_s=100000 + 1800)
    r = rozhodni(stary(co2=950, t_in=23.3, t_in_max=23.5, t_out=18.0,
                       rh_out=50.0, cil=22.2, hodina=14.0), p, nast)
    assert r.akce is not Akce.OTEVRIT and r.kod == "pauza"

    # krize to obejde
    p2 = Pamet(otevreno=False, cas_povelu_s=0, pauza_do_s=100000 + 1800)
    r2 = rozhodni(stary(co2=1400, t_in=23.3, t_in_max=23.5, t_out=18.0,
                        rh_out=50.0, cil=22.2, hodina=14.0), p2, nast)
    assert r2.akce is Akce.OTEVRIT


def test_stupnice_skryje_nemozny_smer():
    """V zimě netopíme oknem a v létě jím nechladíme — ten stav
    nenastane, tak nemá co svítit ve stupnici."""
    from core import pasmo_jen_stupnice, pasmo_text

    zima = "\n".join(pasmo_jen_stupnice(pasmo_text(
        22.2, 23.3, 2.5, 1.5, 16.0, 30.0, otevreno=False, t_max=23.5,
        t_out=5.0)))
    assert "začnu chladit" in zima
    assert "začnu ohřívat" not in zima

    leto = "\n".join(pasmo_jen_stupnice(pasmo_text(
        25.5, 26.0, 2.5, 1.5, 16.0, 30.0, otevreno=False, t_max=26.2,
        t_out=29.0)))
    assert "začnu ohřívat" in leto
    assert "začnu chladit" not in leto

    # bez venkovní teploty se neskrývá nic
    bez = "\n".join(pasmo_jen_stupnice(pasmo_text(
        22.2, 22.0, 2.5, 1.5, 16.0, 30.0, otevreno=False, t_max=22.2)))
    assert "začnu chladit" in bez and "začnu ohřívat" in bez


def test_nocni_posun_umi_obe_strany():
    """Záporné číslo topí míň, kladné víc — nula nechává cíl být."""
    from core import nocni_utlum

    assert nocni_utlum(2.0, 22.0, 6.5, 1.5) == 1.5     # topit míň
    assert nocni_utlum(2.0, 22.0, 6.5, -1.0) == -1.0   # topit víc
    assert nocni_utlum(2.0, 22.0, 6.5, 0.0) == 0.0
    # náběh platí oběma směry
    assert nocni_utlum(21.5, 22.0, 6.5, -1.0) == -0.5
    assert nocni_utlum(14.0, 22.0, 6.5, -1.0) == 0.0


def test_obnova_povelu_nerestartuje_drzeni():
    """Obnova není pohyb okna. Dřív restartovala dobu držení, takže se
    při delším držení na jeho konec nikdy nedošlo."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60, obnova_s=30 * 60)
    p = Pamet(otevreno=True, cas_povelu_s=0, chladi=True, rezim="komfort",
              komfort_start=24.0, vetra_se=True)

    def krok_v(minuty):
        return rozhodni(Vstup(co2=470, t_in=20.6, t_in_max=20.8,
                              t_out=14.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=minuty * 60), p, nast)

    krok_v(10)
    krok_v(31)
    krok_v(35)
    assert p.cas_povelu_s == 0      # čas povelu se nepřepisuje
    assert krok_v(61).akce is Akce.ZAVRIT    # hodina doběhla


def test_obnova_ma_vlastni_zaznam():
    """Při dusnu se povel opakuje, ať se stav nerozejde se skutečností
    — ale doby držení se to netýká."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60, obnova_s=30 * 60)
    p = Pamet(otevreno=True, cas_povelu_s=0, rezim="pulz", vetra_se=True)

    def krok_v(minuty):
        return rozhodni(Vstup(co2=1200, t_in=21.0, t_in_max=21.2,
                              t_out=14.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=minuty * 60), p, nast)

    assert krok_v(10).kod != "obnova"
    assert krok_v(31).kod == "obnova"
    assert p.cas_povelu_s == 0      # čas povelu zůstává
    assert p.obnova_kdy_s > 0       # obnova si vede svůj


# ============ zóna sdílí i teplo ============

def test_soused_bez_okna_si_rekne_o_chlazeni():
    """Zóna sdílí vzduch, a tím i teplo — jedno okno má obsloužit obě
    místnosti. U CO2 to platilo odjakživa, u teploty to chybělo."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0)

    # kuchyně je na cíli, sama by nechladila
    p = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=22.0, t_in_max=22.2, t_out=17.0,
                   rh_out=50.0, cil=22.0, hodina=14.0), p, nast)
    assert p.chladi is False

    # se žádostí od obýváku otevře
    p2 = Pamet(cas_povelu_s=0)
    r2 = rozhodni(stary(co2=500, t_in=22.0, t_in_max=22.2, t_out=17.0,
                        rh_out=50.0, cil=22.0, hodina=14.0,
                        cizi_chlazeni=True), p2, nast)
    assert r2.akce is Akce.OTEVRIT and p2.chladi is True


def test_zadost_plati_i_na_ohrev():
    from core import Nastaveni as N_
    nast = N_(hyst_den_otevrit=2.5, hyst_den_zavrit=1.0)
    p = Pamet(cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=22.0, t_in_max=22.2, t_out=26.0,
                       rh_out=40.0, cil=22.0, hodina=14.0,
                       cizi_ohrev=True), p, nast)
    assert r.akce is Akce.OTEVRIT and p.ohrivam is True


def test_cizi_zadost_nepremuze_pojistku():
    """Soused si může říct o chlazení, ale vymrazit kuchyni ne."""
    from core import Nastaveni as N_
    nast = N_(mez_dolni=18.0)
    p = Pamet(otevreno=True, cas_povelu_s=0, chladi=True)
    r = rozhodni(stary(co2=500, t_in=17.5, t_in_max=17.7, t_out=5.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cizi_chlazeni=True), p, nast)
    assert r.akce is Akce.ZAVRIT and r.kod == "pojistka"


def test_cizi_zadost_potrebuje_pouzitelny_vzduch():
    """Venku musí být za dojezdem, jinak se otevře zbytečně."""
    from core import Nastaveni as N_
    nast = N_(hyst_den_zavrit=1.0, rezerva_venku=2.0)
    p = Pamet(cas_povelu_s=0)
    rozhodni(stary(co2=500, t_in=22.0, t_in_max=22.2, t_out=20.0,
                   rh_out=50.0, cil=22.0, hodina=14.0,
                   cizi_chlazeni=True), p, nast)
    assert p.chladi is False


# ============ sledování účinku po úsecích ============

def test_ucinek_se_posuzuje_po_usecich():
    """Dřív se porovnávalo proti okamžiku otevření, takže větrání,
    které zabralo na začátku a pak se zastavilo, prošlo navždycky."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, chladi=True, rezim="komfort",
              komfort_start=26.0, ucinek_od_s=Z, ucinek_co2=600,
              ucinek_t_in=26.0)

    def krok_v(minuty, t):
        return rozhodni(Vstup(co2=600, t_in=t, t_in_max=t + 0.2,
                              t_out=16.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    krok_v(30, 24.5)
    krok_v(61, 23.0)                 # úsek dopadl dobře
    assert p.ucinek_t_in == 23.0     # porovnávací bod se posunul
    assert p.ucinek_kolikaty == 1

    # a obrat se pozná proti novému bodu, ne proti dávným 26 °C
    r = krok_v(82, 23.6)
    assert r.akce is Akce.ZAVRIT and "nevyplácí se to" in r.duvod


def test_zhorseni_neceka_na_konec_useku():
    """Čekat na konec úseku znamená nechat okno dál tahat dovnitř,
    co nechceme."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
    # po čtvrt hodině CO2 stouplo: pozná se to hned, i když úsek běží
    # hodinu — zavře se, jakmile to doba držení polohy dovolí
    nast_bez = N_(min_drzeni_s=10 * 60)
    r = rozhodni(Vstup(co2=1200, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=Z + 15 * 60), p, nast_bez)
    assert r.akce is Akce.ZAVRIT and "nevyplácí se to" in r.duvod


def test_zastaveni_ceka_na_konec_useku():
    """Pomalé větrání potřebuje čas, tak se zastavení pozná až na konci
    úseku."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000

    def zkus(minuty):
        p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz",
                  vetra_se=True, ucinek_od_s=Z, ucinek_co2=1100,
                  ucinek_t_in=21.0, ucinek_bez_zlepseni=1)
        return rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2,
                              t_out=12.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    assert zkus(30).akce is not Akce.ZAVRIT

    # první úsek bez zlepšení dostane ještě jednu šanci
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz",
              vetra_se=True, ucinek_od_s=Z, ucinek_co2=1100,
              ucinek_t_in=21.0)

    def dal(minuty):
        return rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2,
                              t_out=12.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    r1 = dal(61)
    assert r1.akce is not Akce.ZAVRIT and "ještě jeden úsek" in r1.duvod
    r2 = dal(82)
    assert r2.akce is Akce.ZAVRIT and "nehýbe se to" in r2.duvod


def test_dalsi_useky_jsou_kratsi():
    """První ověření čeká, až se vůbec smí zavřít; další na nic čekat
    nemusí."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0, ucinek_bez_zlepseni=1)

    # první úsek: v 61. minutě CO2 kleslo, úsek dopadl dobře
    rozhodni(Vstup(co2=900, t_in=21.0, t_in_max=21.2, t_out=12.0,
                   rh_out=50.0, cil=22.0, hodina=14.0,
                   cas_s=Z + 61 * 60), p, nast)
    assert p.ucinek_kolikaty == 1

    # druhý úsek trvá dvacet minut; po něm dostane ještě šanci
    r = rozhodni(Vstup(co2=900, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=Z + 82 * 60), p, nast)
    assert "ještě jeden úsek" in r.duvod
    # a po třetím se zavírá
    r2 = rozhodni(Vstup(co2=900, t_in=21.0, t_in_max=21.2, t_out=12.0,
                        rh_out=50.0, cil=22.0, hodina=14.0,
                        cas_s=Z + 103 * 60), p, nast)
    assert r2.akce is Akce.ZAVRIT and "nehýbe se to" in r2.duvod


def test_nezlepsovani_dostane_jeste_sanci():
    """Větrání se může rozjet pomalu, tak se po prvním úseku bez
    zlepšení ještě nezavírá."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=20 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0)

    def krok_v(minuty):
        return rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2,
                              t_out=12.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    r1 = krok_v(21)
    assert r1.akce is not Akce.ZAVRIT
    assert "ještě jeden úsek" in r1.duvod
    assert p.ucinek_bez_zlepseni == 1

    r2 = krok_v(42)
    assert r2.akce is Akce.ZAVRIT and "nehýbe se to" in r2.duvod


def test_zlepseni_sance_zase_vrati():
    """Jedna slabá chvilka neznamená, že větrání nefunguje."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=20 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0)

    rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2, t_out=12.0,
                   rh_out=50.0, cil=22.0, hodina=14.0,
                   cas_s=Z + 21 * 60), p, nast)
    assert p.ucinek_bez_zlepseni == 1

    rozhodni(Vstup(co2=950, t_in=21.0, t_in_max=21.2, t_out=12.0,
                   rh_out=50.0, cil=22.0, hodina=14.0,
                   cas_s=Z + 42 * 60), p, nast)
    assert p.ucinek_bez_zlepseni == 0


def test_zhorseni_respektuje_drzeni_polohy():
    """Nejkratší doba držení je od toho, aby okno nelítalo — obcházet
    ji by znamenalo ji zrušit."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0)
    r = rozhodni(Vstup(co2=1300, t_in=21.0, t_in_max=21.2, t_out=12.0,
                       rh_out=50.0, cil=22.0, hodina=14.0,
                       cas_s=Z + 15 * 60), p, nast)
    # zavřít se nesmí, dokud doba držení neuplyne
    assert r.akce is not Akce.ZAVRIT


def test_dalsi_usek_nikdy_neni_delsi_nez_drzeni():
    """U krátkého držení by třetina s dolní hranicí dvaceti minut
    vyšla delší než první úsek — druhé posouzení by přišlo později než
    to první a kratší nastavení by sledování účinku zpomalilo."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=10 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0)

    def krok_v(minuty):
        return rozhodni(Vstup(co2=1100, t_in=21.0, t_in_max=21.2,
                              t_out=12.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    r1 = krok_v(11)
    assert "ještě jeden úsek" in r1.duvod

    # druhý úsek je zkrácený na deset minut, ne nafouknutý na dvacet
    assert krok_v(18).akce is not Akce.ZAVRIT
    r2 = krok_v(22)
    assert r2.akce is Akce.ZAVRIT and "nehýbe se to" in r2.duvod


def test_dalsi_usek_je_aspon_dvacet_minut():
    """Za kratší dobu se CO2 ani teplota nestihnou posunout tak, aby
    se dalo poznat, jestli se něco hýbe, nebo jen šumí čidlo."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)       # třetina by byla dvacet minut
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              ucinek_od_s=Z, ucinek_co2=1100, ucinek_t_in=21.0,
              ucinek_bez_zlepseni=1)

    def krok_v(minuty):
        return rozhodni(Vstup(co2=1200, t_in=21.0, t_in_max=21.2,
                              t_out=12.0, rh_out=50.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    # Zhoršení se pozná hned, ale ne dřív než po dvaceti minutách.
    # Zavřít se stejně nesmí, dokud neuplyne doba držení — vidět je
    # proto to rozhodnutí, ne pohyb okna.
    r1 = krok_v(18)
    assert r1.akce is Akce.NIC and r1.kod != "drzeni"
    r2 = krok_v(21)
    assert r2.kod == "drzeni" and "zavřít" in r2.duvod




def test_novy_zasah_nastavi_odpocet_znovu():
    """Každý pohyb rukou je nový podnět, ne pokračování starého."""
    from core import Nastaveni as N_, rucni_zasah
    nast = N_(rucni_klid_s=120 * 60)
    p = Pamet(otevreno=False, cas_povelu_s=0)

    rucni_zasah(p, nast, 100000, True)
    assert p.rucni_do_s == 100000 + 120 * 60

    # o dvacet minut později druhé sáhnutí
    rucni_zasah(p, nast, 100000 + 1200, False)
    assert p.rucni_do_s == 100000 + 1200 + 120 * 60




def test_prach_zvenci_zavira_pod_vlastnim_jmenem():
    """Dřív se na to přišlo, okno se zavřelo, ale v kartě stálo
    „vyvětráno" — podle toho se nedalo poznat, co se vlastně stalo."""
    from core import Nastaveni as N_
    nast = N_(min_drzeni_s=60 * 60)
    Z = 100000
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              pm_pri_otevreni=39.0, pm_otevreno_od_s=Z)

    def krok_v(minuty, pm):
        return rozhodni(Vstup(co2=600, pm25=pm, t_in=21.5, t_in_max=21.7,
                              t_out=12.0, rh_out=60.0, cil=22.0,
                              hodina=14.0, cas_s=Z + minuty * 60), p, nast)

    assert krok_v(5, 44).akce is not Akce.ZAVRIT     # krátce, ještě se učí
    assert krok_v(12, 48).akce is not Akce.ZAVRIT    # drží se poloha
    assert p.pm_venku_horsi_do_s > Z                 # ale poznatek je

    # zavře se, jakmile to nejkratší doba držení dovolí
    r = krok_v(61, 48)
    assert r.akce is Akce.ZAVRIT and r.kod == "prach_zvenci"
    assert "tahá zvenčí" in r.duvod and "39 → 48" in r.duvod


def test_nocni_otevreni_se_ucastni_narazoveho_rezimu():
    """V mrazu je každá minuta navíc drahá i v noci. Bez příznaku se
    noční větrání zavíralo až po nejkratší době držení, přestože bylo
    dávno vyvětráno — a čtyřhodinový strop v tom okno držel dál."""
    # noc, vysoké CO2, běžící nárazové větrání
    v = stary(co2=1500, hodina=3.0, narazove=True, t_out=-5.0)
    r, p = krok(v)
    assert r.akce is Akce.OTEVRIT and p.narazove_pulz
    assert "nárazově" in r.duvod

    # vyvětráno: nárazové větrání už neběží (vzduch je čistý), ale
    # příznak z otevření drží — zavírá se hned, bez čekání na držení
    v2 = Vstup(cas_s=v.cas_s + 600, t_out=-5.0, co2=500, hodina=3.0)
    r2, _ = krok(v2, p, otevreno=True, cas_povelu_s=v.cas_s)
    assert r2.akce is Akce.ZAVRIT, r2.duvod


def test_nocni_otevreni_bez_narazoveho_rezimu_priznak_nenese():
    v = stary(co2=1500, hodina=3.0, t_out=12.0)
    r, p = krok(v)
    assert r.akce is Akce.OTEVRIT and not p.narazove_pulz


def test_chlazeni_se_v_narazovem_pocasi_zavira_hned():
    """Nárazové větrání spouští jen vzduch, takže chlazení ho nikdy
    nezapne. Jakmile ale důvod doběhne na druhou stranu, je v mrazu
    každá minuta navíc stejně drahá — ať se větralo kvůli čemukoli."""
    # chladili jsme, venku se oteplilo nad cíl: důvod zmizel
    v = Vstup(cas_s=100000, t_in=22.6, t_in_max=22.6, cil=22.0,
              t_out=27.0, co2=500, narazove_mozne=True)
    p = Pamet(otevreno=True, chladi=True, cas_povelu_s=100000 - 300)
    r = rozhodni(v, p, N)
    assert r.akce is Akce.ZAVRIT and "nechladí" in r.duvod

    # bez nárazového počasí se čeká na nejkratší dobu držení
    v2 = Vstup(cas_s=100000, t_in=22.6, t_in_max=22.6, cil=22.0,
               t_out=27.0, co2=500)
    p2 = Pamet(otevreno=True, chladi=True, cas_povelu_s=100000 - 300)
    r2 = rozhodni(v2, p2, N)
    assert r2.akce is Akce.NIC and r2.kod == "drzeni"


def test_hlaska_o_prachu_nerika_ze_se_neotevre_vubec():
    """Poznatek zastaví jen větrání kvůli prachu. Když to hláška
    neříká, vypadá to, že okno nepůjde otevřít vůbec."""
    from core import duvody

    v = Vstup(cas_s=100000, t_in=22.0, t_in_max=22.0, cil=22.0,
              t_out=15.0, co2=500, rh_out=50.0)
    p = Pamet(pm_venku_horsi_do_s=100000 + 44 * 60)
    text = " | ".join(duvody(v, p, N))
    assert "44 min" in text
    assert "CO2 ani teplotu" in text


def test_komfortni_okno_s_duvodem_doveltra_nez_zavre():
    """Okno otevřené pro pohodu, do kterého mezitím přišel důvod kvůli
    CO2, se zavíralo, jakmile CO2 kleslo pod práh **otevření** — tedy
    o sto ppm dřív, než bylo vyvětráno. Při nárazovém větrání tím
    utnulo pulz, který běžel za celý byt."""
    # venku se ochladilo, takže pro pohodu už by se neotevřelo
    spolecne = dict(t_in=21.4, t_in_max=21.4, cil=22.5, t_out=11.2,
                    rh_out=50.0, hodina=20.0)

    # CO2 mezi prahem zavření (700) a otevření (800): pořád se větrá
    p = Pamet(otevreno=True, rezim="komfort", komfort_start=21.4,
              cas_povelu_s=0)
    r = rozhodni(stary(co2=793, **spolecne), p, N)
    assert r.akce is not Akce.ZAVRIT, r.duvod

    # pod prahem zavření je vyvětráno a zavřít se smí
    p2 = Pamet(otevreno=True, rezim="komfort", komfort_start=21.4,
               cas_povelu_s=0)
    r2 = rozhodni(stary(co2=650, **spolecne), p2, N)
    assert r2.akce is Akce.ZAVRIT, r2.duvod


def test_konec_chlazeni_se_nehlasi_jako_nepovedeny_ohrev():
    """Po povedeném vychlazení přicházela stížnost, že to nejde
    vyhřát: zavření se vysvětlovalo větví pro ohřev, protože pokoj byl
    po dojezdu pod cílem. Úspěch a selhání nejsou totéž."""
    # chladilo se, pokoj dojel pod cíl, venku je zima
    p = Pamet(otevreno=True, chladi=True, rezim="komfort",
              komfort_start=23.0, cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=20.0, t_in_max=20.2, t_out=5.8,
                       rh_out=50.0, cil=22.0, hodina=7.0), p, N)
    assert r.akce is Akce.ZAVRIT
    assert "vychlazeno" in r.duvod and "ohřev" not in r.duvod

    # a dokud se ještě chladí, zavření to nespustí (venku 12 °C je
    # nad spodní mezí pro chlazení a dost pod cílem)
    p2 = Pamet(otevreno=True, chladi=True, rezim="komfort",
               komfort_start=23.0, cas_povelu_s=0)
    r2 = rozhodni(stary(co2=500, t_in=23.0, t_in_max=23.2, t_out=12.0,
                        rh_out=50.0, cil=22.0, hodina=7.0), p2, N)
    assert r2.akce is not Akce.ZAVRIT, r2.duvod


def test_konec_chlazeni_neutne_vetrani_kvuli_co2():
    """Zavření po dojezdu teploty nesmí zavřít okno, které zároveň
    větrá kvůli vzduchu."""
    p = Pamet(otevreno=True, chladi=True, rezim="komfort",
              komfort_start=23.0, cas_povelu_s=0)
    r = rozhodni(stary(co2=1200, t_in=20.0, t_in_max=20.2, t_out=5.8,
                       rh_out=50.0, cil=22.0, hodina=7.0), p, N)
    assert r.akce is not Akce.ZAVRIT, r.duvod


def test_duvod_zavreni_nezacina_slovem_zavirám():
    """Slovo přidává zpráva i karta, takže se jinak píše dvakrát."""
    p = Pamet(otevreno=True, rezim="komfort", komfort_start=21.0,
              cas_povelu_s=0)
    r = rozhodni(stary(co2=500, t_in=21.0, t_in_max=21.0, t_out=5.0,
                       rh_out=50.0, cil=22.0, hodina=14.0), p, N)
    assert r.akce is Akce.ZAVRIT and not r.duvod.startswith("zavírám")


def test_drzeni_rika_ktery_pohyb_hlida():
    """Doba držení hlídá vždycky jen ten jeden pohyb, který přichází
    v úvahu. Bez pojmenování to byla věta bez podmětu — „nejdřív za
    patnáct minut co?" — a v nárazovém počasí navíc slibovala čekání,
    ke kterému u zavření nedojde."""
    from core import ocekavani

    def drzeni(v, p):
        return [r for r in ocekavani(v, p, Nastaveni())
                if "držím stav" in r]

    # otevřeno v nárazovém počasí: zavírá se hned, tak se nehlídá nic
    v = Vstup(co2=500, t_in=20.7, t_in_max=20.7, t_out=5.5, rh_out=50.0,
              cil=22.0, hodina=9.0, cas_s=100000, narazove_mozne=True)
    p = Pamet(otevreno=True, chladi=True, cas_povelu_s=100000 - 300)
    assert drzeni(v, p) == []

    # otevřeno jindy: čeká se na zavření
    v2 = Vstup(co2=500, t_in=20.7, t_in_max=20.7, t_out=15.0, rh_out=50.0,
               cil=22.0, hodina=9.0, cas_s=100000)
    p2 = Pamet(otevreno=True, chladi=True, cas_povelu_s=100000 - 300)
    assert drzeni(v2, p2) and drzeni(v2, p2)[0].startswith("zavřu nejdřív")

    # zavřeno: čeká se na otevření
    v3 = Vstup(co2=900, t_in=22.0, t_in_max=22.0, t_out=15.0, rh_out=50.0,
               cil=22.0, hodina=9.0, cas_s=100000)
    p3 = Pamet(otevreno=False, cas_povelu_s=100000 - 300)
    assert drzeni(v3, p3)[0].startswith("otevřu nejdřív")


# ------------------------- kontrola účinku měří k tomu, kam se míří

def _bezi_vetrani(t_in, co2, t_start, co2_start, uplynulo_min, **kw):
    """Běžící větrání a jeho posouzení po zadané době."""
    nast = Nastaveni(hyst_den_otevrit=2.0, hyst_den_zavrit=2.0,
                     min_drzeni_s=20 * 60)
    v = Vstup(cas_s=100000.0, co2=co2, t_in=t_in, t_in_max=t_in,
              t_out=8.7, rh_out=70.0, cil=kw.pop("cil", 21.8), hodina=14.0)
    p = Pamet(cas_povelu_s=kw.pop("cas_povelu_s", 0.0))
    p.otevreno = True
    p.chladi = kw.pop("chladi", True)
    p.ohrivam = kw.pop("ohrivam", False)
    p.rezim = "komfort" if (p.chladi or p.ohrivam) else "pulz"
    p.komfort_start = t_start
    p.ucinek_od_s = v.cas_s - uplynulo_min * 60
    p.ucinek_co2, p.ucinek_t_in = co2_start, t_start
    p.pulzy_za_sebou = kw.pop("pulzy", 0)
    return rozhodni(v, p, nast), p


def test_uspesne_chlazeni_neni_zhorseni():
    """Chlazení dojíždí na dolní hranu pásma, ne na cíl.

    Dokud se pokrok měřil ke cíli, vypadalo úspěšné chlazení jako
    zhoršení přesně ve chvíli, kdy pokoj cíl přešel a mířil na hranu
    pásma — okno se zavřelo s hláškou o marném větrání, přestože se
    vychladilo o dva stupně.
    """
    r, _ = _bezi_vetrani(20.0, 564, 22.0, 564, 62)      # cíl 21,8
    assert "zhoršuje" not in r.duvod, r.duvod
    assert r.akce is not Akce.ZAVRIT, r.duvod

    # a na hraně pásma se zavře, jak má
    r, _ = _bezi_vetrani(19.7, 564, 22.0, 564, 62)
    assert r.akce is Akce.ZAVRIT
    assert "vychlazeno" in r.duvod, r.duvod


def test_uspesny_ohrev_neni_zhorseni():
    r, _ = _bezi_vetrani(21.3, 564, 19.0, 564, 62, cil=21.0,
                         chladi=False, ohrivam=True)
    assert "zhoršuje" not in r.duvod, r.duvod


def test_skutecne_zhorseni_se_pozna_dal():
    """Chladím a otepluje se — to je zhoršení i nadále."""
    r, _ = _bezi_vetrani(23.5, 564, 22.0, 564, 30)
    assert r.akce is Akce.ZAVRIT
    assert "nevyplácí se to" in r.duvod, r.duvod

    # a zrcadlově u ohřevu
    r, _ = _bezi_vetrani(17.0, 564, 19.0, 564, 30, cil=21.0,
                         chladi=False, ohrivam=True)
    assert "nevyplácí se to" in r.duvod, r.duvod


def test_marny_pulz_se_pocita_az_kdyz_povel_projde():
    """Počítadlo marných pulzů nesmí růst každou minutu držení.

    Zavření kvůli marnosti čeká na nejkratší dobu držení polohy.
    Dokud se počítadlo zvyšovalo rovnou, přičetlo se za tři minuty
    čekání třikrát a pauzy před dalším pokusem se tím natahovaly.
    """
    # zhoršení, ale povel drží nejkratší doba držení polohy
    r, p = _bezi_vetrani(23.5, 564, 22.0, 564, 30, pulzy=4,
                         cas_povelu_s=100000.0 - 60)
    assert r.kod == "drzeni", r.duvod
    assert p.pulzy_za_sebou == 4, "drženo, tak se nic nepřičítá"

    # jakmile držení doběhne, přičte se jednou
    r, p = _bezi_vetrani(23.5, 564, 22.0, 564, 30, pulzy=4)
    assert r.akce is Akce.ZAVRIT
    assert p.pulzy_za_sebou == 5
    assert p.marne_proc == "chlazeni"


# ----------------------- smyčky, které vzniknou až během provozu

def test_predvetrani_ma_pasmo_ne_caru():
    """Před návštěvou se otevírá na prahu zavření — zavírat se na něm
    nesmí, jinak má pásmo nulovou šířku a okno kmitá.
    """
    from core import prah_otevreni, prah_zavreni

    n = Nastaveni()
    v = stary(co2=705, t_in=21.0, cil=21.0, predvetrat=True)
    p = Pamet(cas_povelu_s=0.0)
    assert prah_otevreni(v, p, n) == n.co2_zavrit
    assert prah_zavreni(v, n) < prah_otevreni(v, p, n)
    # šířku pásma si určuje člověk svými dvěma prahy
    assert (prah_otevreni(v, p, n) - prah_zavreni(v, n)
            == n.co2_otevrit - n.co2_zavrit)

    # a bez předvětrání se nic nemění
    bez = stary(co2=705, t_in=21.0, cil=21.0)
    assert prah_zavreni(bez, n) == n.co2_zavrit


def test_vetrani_kvuli_prachu_dojede_a_nekmita():
    """Začít se vyplatí s odstupem, dojet i bez něj.

    Dokud se odstup používal na obojí, zavřelo se přesně tam, kde se
    přestalo vyplácet — prach o ten odstup zase narostl a jelo se
    znovu. Okno kmitalo a nepřinášelo nic.
    """
    n = Nastaveni()

    def kolo(pm, bezi):
        v = stary(co2=680, t_in=21.3, cil=21.0, pm25=pm, pm10=pm * 1.4,
                  pm25_venku=60.0, pm_platny=True)
        p = Pamet(cas_povelu_s=0.0, otevreno=True, prach_se_resi=bezi)
        return rozhodni(v, p, n), p

    # rozjeté větrání dojede až k venkovní hodnotě
    for pm in (65.0, 63.0, 61.0):
        r, p = kolo(pm, True)
        assert r.akce is not Akce.ZAVRIT, (pm, r.duvod)
        assert p.prach_se_resi
    # pod venkovní hodnotou už nemá co přinést
    r, _ = kolo(58.0, True)
    assert r.akce is Akce.ZAVRIT, r.duvod

    # začít se ale s tak malým rozdílem nezačne
    r, p = kolo(62.0, False)
    assert not p.prach_se_resi


def test_pojistka_utne_nicneukazavsi_pulz_jako_marny():
    """Pulz, který pojistka utne, než mu dopadl jediný úsek, byl marný.

    Kontrola účinku se k takhle krátkému větrání nedostane. Bez
    tohohle se pokoj kolem meze otevíral pořád dokola: otevřelo se
    kvůli vzduchu, do dvou minut spadla teplota pod mez, zavřelo se,
    pokoj se ohřál zpátky na mez a šlo to znovu — a nikdo si nevšiml,
    že to nikam nevede.
    """
    n = Nastaveni(mez_dolni=18.0)
    v = Vstup(cas_s=100000.0, co2=900.0, t_in=17.8, t_in_max=17.8,
              t_out=-8.0, rh_out=50.0, cil=21.0, hodina=12.0)

    def pamet(useku):
        p = Pamet(cas_povelu_s=v.cas_s - 22 * 60)   # držení je za námi
        p.otevreno = True
        p.ucinek_kolikaty = useku
        p.ucinek_od_s = v.cas_s - 2 * 60            # úsek běží dvě minuty
        p.ucinek_co2, p.ucinek_t_in = 900.0, 18.3
        return p

    p = pamet(0)                                    # nic ještě nedopadlo
    r = rozhodni(v, p, n)
    assert r.akce is Akce.ZAVRIT and r.kod == "pojistka", r.duvod
    assert "moc chladno" in r.duvod
    assert p.pulzy_za_sebou == 1, "pulz bez jediného úseku je marný"
    assert p.marne_od_s == v.cas_s

    # pulz, kterému úsek dopadl dobře, marný není — něco přinesl
    p2 = pamet(1)
    r2 = rozhodni(v, p2, n)
    assert r2.akce is Akce.ZAVRIT and r2.kod == "pojistka"
    assert p2.pulzy_za_sebou == 0


def test_marny_pulz_necita_behem_drzeni_polohy():
    """Dokud zavření drží minimální doba, nemá se co počítat.

    Jinak během tří minut držení narostl počet marných pulzů ze čtyř
    na sedm, protože se přičítalo při každém kole koordinátoru.
    """
    n = Nastaveni(mez_dolni=18.0)
    v = Vstup(cas_s=100000.0, co2=900.0, t_in=17.8, t_in_max=17.8,
              t_out=-8.0, rh_out=50.0, cil=21.0, hodina=12.0)
    p = Pamet(cas_povelu_s=v.cas_s - 60)            # držení ještě běží
    p.otevreno = True
    p.ucinek_od_s = v.cas_s - 2 * 60
    p.ucinek_co2, p.ucinek_t_in = 900.0, 18.3
    for _ in range(3):
        r = rozhodni(v, p, n)
        assert r.akce is Akce.NIC and r.kod == "drzeni", r.duvod
    assert p.pulzy_za_sebou == 0


def test_prachove_vetrani_se_posuzuje_na_prachu():
    """Větrá-li se kvůli prachu, rozhoduje prach.

    CO2 při prachovém větrání klesat nemusí (nemusí být vysoké) a
    teplota se při otevřeném okně vždycky vzdaluje, takže z nich
    vycházelo, že to nezabírá, i když prach pěkně klesal. Okno se
    zavřelo jako marné, prach zůstal a za čtvrt hodiny se otevřelo
    znovu — klidně stokrát za den.
    """
    n = Nastaveni(min_drzeni_s=5 * 60)
    Z = 100000.0

    def kolo(minut, pm, p):
        v = Vstup(cas_s=Z + minut * 60, co2=520.0, t_in=18.4, t_in_max=18.4,
                  t_out=5.0, rh_out=50.0, cil=21.0, hodina=14.0,
                  pm25=pm, pm10=pm * 1.4, pm25_venku=40.0,
                  pm10_venku=56.0, pm_platny=True)
        return rozhodni(v, p, n)

    def pamet():
        p = Pamet(cas_povelu_s=Z, otevreno=True, rezim="pulz",
                  prach_se_resi=True, ucinek_od_s=Z, ucinek_co2=520.0,
                  ucinek_t_in=19.2, ucinek_pm=65.0)
        return p

    # prach klesá: větrání zabírá, i když teplota utíká od cíle
    p = pamet()
    r = kolo(6, 58.0, p)
    assert r.akce is not Akce.ZAVRIT, r.duvod
    assert p.pulzy_za_sebou == 0

    # prach už dál neklesá: zavírá se, ale pod svým jménem a ne jako marné
    p2 = pamet()
    r2 = kolo(6, 64.6, p2)
    assert r2.akce is Akce.ZAVRIT and r2.kod == "cisto", r2.duvod
    assert "prach už dál neklesá" in r2.duvod
    assert "venku 40" in r2.duvod
    assert p2.pulzy_za_sebou == 0, "povedlo se, na couvání není důvod"


def test_zhorseni_prachu_si_necha_vlastni_hlasku():
    """Rostoucí prach při otevřeném okně se jmenuje „tahá se zvenčí".

    Kontrola účinku ho nesmí předběhnout obecnou hláškou o marnosti —
    podle toho by se nepoznalo, co se vlastně stalo.
    """
    n = Nastaveni(min_drzeni_s=60 * 60)
    Z = 100000.0
    p = Pamet(otevreno=True, cas_povelu_s=Z, rezim="pulz", vetra_se=True,
              prach_se_resi=True, pm_pri_otevreni=39.0, pm_otevreno_od_s=Z,
              ucinek_od_s=Z, ucinek_co2=600.0, ucinek_t_in=21.5,
              ucinek_pm=44.0)

    def kolo(minut, pm):
        return rozhodni(Vstup(co2=600, pm25=pm, pm10=pm * 1.4, t_in=21.5,
                              t_in_max=21.7, t_out=12.0, rh_out=60.0,
                              cil=22.0, hodina=14.0,
                              cas_s=Z + minut * 60), p, n)

    kolo(12, 48.0)
    assert p.pm_venku_horsi_do_s > Z
    r = kolo(61, 48.0)
    assert r.kod == "prach_zvenci", r.duvod


def test_pomalu_se_lepsici_vzduch_dostane_jeste_usek():
    """Druhý a další úsek je třetina doby držení, u hodinové kolem
    dvaceti minut. Na výměnu vzduchu je to krátká doba: zavřít kvůli
    teplotě větrání, které svou práci dělá, jen pomalu, znamená utnout
    ho v půlce.
    """
    n = Nastaveni(min_drzeni_s=60 * 60)
    Z = 200000.0

    def kolo(cas_min, co2, t_in, p):
        return rozhodni(
            Vstup(cas_s=Z + cas_min * 60, co2=co2, t_in=t_in, t_in_max=t_in,
                  t_out=8.0, rh_out=55.0, cil=23.0, hodina=17.0, doma=True),
            p, n)

    def pamet():
        p = Pamet(cas_povelu_s=Z - 3600, otevreno=True, vetra_se=True)
        p.ucinek_od_s = Z - 21 * 60
        p.ucinek_kolikaty = 1          # první úsek už proběhl
        p.ucinek_co2, p.ucinek_t_in = 846.0, 23.5
        return p

    # CO2 klesá, jen málo: ještě jeden úsek
    p = pamet()
    r = kolo(0, 819.0, 20.2, p)
    assert r.akce is not Akce.ZAVRIT, r.duvod
    assert p.ucinek_bez_zlepseni == 1
    assert p.ucinek_co2 == 819.0, "úsek se měří od těchhle hodnot"

    # ale když CO2 stoupá, čekat není na co
    p2 = pamet()
    r2 = kolo(0, 900.0, 20.2, p2)
    assert r2.akce is Akce.ZAVRIT, r2.duvod
    assert "stoupá" in r2.duvod

    # a druhá šance je jen jedna
    p3 = pamet()
    p3.ucinek_bez_zlepseni = 1
    r3 = kolo(0, 819.0, 20.2, p3)
    assert r3.akce is Akce.ZAVRIT, r3.duvod


def test_narazovy_pulz_se_neposuzuje_na_teplote():
    """Nárazové větrání běží právě proto, že je venku daleko od cíle.

    Teplota se tedy od cíle vzdalovat bude — to je jeho cena, ne
    důkaz, že nefunguje. Zavírat ho kvůli ní znamená trestat ho za to,
    co má v popisu práce. A navíc: nárazový režim obchází nejkratší
    dobu držení, takže si od ní půjčovat měřítko na teplotu nedává
    smysl ani formálně.
    """
    n = Nastaveni(min_drzeni_s=60 * 60)
    Z = 200000.0

    def kolo(p, co2, t_in):
        return rozhodni(
            Vstup(cas_s=Z, co2=co2, t_in=t_in, t_in_max=t_in, t_out=-5.0,
                  rh_out=55.0, cil=22.0, hodina=17.0, doma=True), p, n)

    def pamet(narazove):
        # uprostřed prvního úseku: na posouzení celého úseku je brzo,
        # ale na výrok „zhoršuje se to" už ne
        p = Pamet(cas_povelu_s=Z - 3600, otevreno=True, vetra_se=True)
        p.ucinek_od_s = Z - 25 * 60
        p.ucinek_co2, p.ucinek_t_in = 846.0, 23.5
        p.narazove_pulz = narazove
        p.rezim = "pulz"
        return p

    # běžný pulz: CO2 stojí a teplota utekla od cíle — zavírá se
    bezny = pamet(False)
    r = kolo(bezny, 846.0, 20.2)
    assert r.akce is Akce.ZAVRIT, r.duvod
    assert "od cíle dál" in r.duvod

    # nárazový pulz: tatáž situace, ale teplota o ničem nerozhoduje
    narazovy = pamet(True)
    r2 = kolo(narazovy, 846.0, 20.2)
    assert r2.akce is not Akce.ZAVRIT, r2.duvod

    # na vzduchu se posuzuje dál: když CO2 stoupá, zavírá se i nárazový
    narazovy2 = pamet(True)
    r3 = kolo(narazovy2, 920.0, 20.2)
    assert r3.akce is Akce.ZAVRIT, r3.duvod
    assert "stoupá" in r3.duvod

    # a pojistka platí nad tím beze změny
    narazovy3 = pamet(True)
    r4 = kolo(narazovy3, 846.0, n.mez_dolni - 0.5)
    assert r4.akce is Akce.ZAVRIT and r4.kod == "pojistka", r4.duvod


def test_hlaska_nic_nechce_nelze_pod_prahem_tvrdit_mezi_prahy():
    """„CO2 593 je mezi prahy (otevřít nad 800, zavřeno pod 625)" byla
    nepravda: hodnota je pod oběma.

    Na konec rozhodování se dá dojít i s nízkým CO2 — stačí, že prach
    je mezi „čisto" a „špatně". Pak ale drží prach, ne prahy CO2.
    """
    N2 = Nastaveni(co2_otevrit=800, co2_zavrit=625)
    zaklad = dict(cas_s=100000, t_in=21.0, t_in_max=21.2, t_out=12.0,
                  rh_out=60.0, cil=21.0)
    pamet = lambda: Pamet(cas_povelu_s=100000 - 120,
                          posledni_akce="zavrit")

    # prach mezi čisto (20) a špatně (35), venku lepší
    r = rozhodni(Vstup(co2=593, pm25=28.0, pm10=40.0, pm25_venku=10.0,
                       pm_platny=True, **zaklad), pamet(), N2)
    assert "mezi prahy" not in r.duvod, r.duvod
    assert "prach ještě není čistý" in r.duvod
    assert "PM2.5 28" in r.duvod

    # mezi prahy se to říct smí, tam to platí
    r2 = rozhodni(Vstup(co2=700, **zaklad), pamet(), N2)
    assert "je mezi prahy" in r2.duvod
    assert "otevřít nad 800" in r2.duvod and "zavřeno pod 625" in r2.duvod


def test_hlaska_o_vetru_uvadi_namerene_hodnoty():
    """„Zavírám kvůli větru" se nedalo ověřit pohledem z okna.

    Při pohledu na klid to vypadalo jako porucha a nešlo poznat,
    jestli zavřely nárazy, nebo ustálená rychlost.
    """
    z = dict(cas_s=100000, co2=600, t_in=21.0, t_in_max=21.2, t_out=8.0,
             rh_out=70.0, cil=21.0, vitr_blokuje=True,
             vitr_prah=7.0, naraz_prah=11.0)

    r = rozhodni(Vstup(vitr=8.4, naraz=14.2, **z),
                 Pamet(otevreno=True, cas_povelu_s=0), N)
    assert r.akce is Akce.ZAVRIT
    assert "8.4 m/s" in r.duvod and "nárazy 14.2" in r.duvod
    assert "práh 7 a 11" in r.duvod

    # i když je zavřeno a jen se drží, ať je poznat proč
    r2 = rozhodni(Vstup(vitr=8.4, naraz=14.2, **z),
                  Pamet(cas_povelu_s=100000 - 120,
                        posledni_akce="zavrit"), N)
    assert "8.4 m/s" in r2.duvod

    # Čidlo bez vlastních nárazů: za ně se dosazuje rychlost, takže
    # psát dvakrát totéž nemá smysl.
    r3 = rozhodni(Vstup(vitr=9.0, naraz=9.0, **z),
                  Pamet(otevreno=True, cas_povelu_s=0), N)
    assert "9.0 m/s" in r3.duvod and "nárazy" not in r3.duvod

    # bez čidla se nevymýšlí nic
    r4 = rozhodni(Vstup(**z), Pamet(otevreno=True, cas_povelu_s=0), N)
    assert r4.duvod == "zavírám kvůli větru"


def test_pojistka_nehlasi_marnost_vzduchu():
    """Pulz, který utnula pojistka, o vzduchu nic neřekl.

    V mrazu se otevře kvůli CO2 a za chvíli klesne teplota pod mez.
    Zavření je správně, ale čekání se pak hlásilo jako „minule to se
    vzduchem nepomohlo" — a to je nepravda: vzduch se nestihl posoudit,
    zavíralo se kvůli chladu. Čte se to jako porucha čidla.
    """
    n = Nastaveni(mez_dolni=16.0, zmena_podminek=3.0)
    p = Pamet(otevreno=True, rezim="pulz", vetra_se=True, cas_povelu_s=0,
              ucinek_od_s=3540.0, ucinek_co2=790.0, ucinek_t_in=21.0,
              pulzy_za_sebou=1)
    r = rozhodni(Vstup(co2=788.0, t_in=15.9, t_out=-2.5, cas_s=3600.0,
                       hodina=19.0), p, n)
    assert r.kod == "pojistka"
    assert "moc chladno" in r.duvod
    # Důvod otevření a důvod konce jsou dvě různé věci.
    assert p.marne_proc == "vzduch" and p.marne_konec == "chlad"

    # O čtvrt hodiny později, pokoj natopený zpátky: čeká se dál, ale
    # mluví se o tom, co pokus opravdu utnulo.
    p.otevreno = False
    r2 = rozhodni(Vstup(co2=817.0, t_in=21.6, t_out=-2.5, cas_s=4500.0,
                        hodina=20.0), p, n)
    assert "utnula pojistka" in r2.duvod and "moc chladno" in r2.duvod
    assert "se vzduchem" not in r2.duvod


def test_marnost_bez_pojistky_mluvi_dal_o_vzduchu():
    """Co se opravdu ukázalo marné, se hlásit nepřestává."""
    n = Nastaveni(zmena_podminek=3.0)
    p = Pamet(otevreno=False, marne_od_s=3600.0, marne_t_out=5.0,
              marne_proc="vzduch", marne_konec="bez_ucinku",
              pulzy_za_sebou=2, cas_povelu_s=0)
    r = rozhodni(Vstup(co2=900.0, t_in=21.0, t_out=5.0, cas_s=4200.0,
                       hodina=14.0), p, n)
    assert "se vzduchem nepomohlo" in r.duvod


def _vetra_s_prachem(prach_fn, co2_fn, minut=45, nast=None):
    """Otevřené okno kvůli CO2; vrací (minuta, rozhodnutí) při změně."""
    n = nast or Nastaveni()
    p = Pamet(otevreno=True, rezim="pulz", vetra_se=True, cas_povelu_s=0,
              ucinek_od_s=0.0, ucinek_co2=co2_fn(0), ucinek_t_in=21.5)
    for m in range(minut):
        v = Vstup(co2=co2_fn(m), pm25=prach_fn(m), pm10=prach_fn(m) * 1.4,
                  t_in=20.0, t_out=-2.5, cas_s=(m + 1) * 60.0, hodina=19.0)
        r = rozhodni(v, p, n)
        if r.akce is Akce.ZAVRIT:
            return m, r, p
    return None, r, p


def test_prach_neprodluzuje_vetrani_kvuli_co2():
    """Po vyvětrání CO2 se nečeká, až prach spadne pod mez.

    Prach se při větrání v inverzi tahá dovnitř, takže pod mez
    nespadne nikdy. Dřív kvůli tomu zůstalo okno v mrazu otevřené
    dál — CO2 bylo dávno v pořádku a karta hlásila „drží to prach".
    """
    minuta, r, _ = _vetra_s_prachem(
        prach_fn=lambda m: 33.0 + m * 0.25,      # pomalu nahoru
        co2_fn=lambda m: max(520.0, 1100.0 - m * 30.0))
    assert minuta is not None, "okno zůstalo otevřené"
    assert "vyvětráno" in r.duvod
    assert "prach" not in r.duvod


def test_prach_neukonci_vetrani_kvuli_co2_predcasne():
    """Vydýchaný vzduch je přednější než prach, který už vlétl dovnitř."""
    minuta, r, _ = _vetra_s_prachem(
        prach_fn=lambda m: 33.0 + m * 0.5,       # jasně se tahá zvenčí
        co2_fn=lambda m: max(480.0, 1400.0 - m * 18.0))
    # Zavře se, až když CO2 klesne pod práh zavření, ne dřív.
    assert minuta is not None and minuta > 30, minuta
    assert "prach se tahá zvenčí" in r.duvod


def test_klesajici_prach_okno_drzi():
    """Co větrání opravdu snižuje, se dovětrá — pravidlo to nesmí ubrat."""
    minuta, r, _ = _vetra_s_prachem(
        prach_fn=lambda m: max(18.0, 60.0 - m * 1.5),   # pěkně klesá
        co2_fn=lambda m: 500.0, minut=40)
    assert minuta is not None and minuta >= 25, minuta
    assert "vyvětráno" in r.duvod or "čisto" in r.duvod


def test_prach_ktery_nejde_dolu_nerozkmita_okno():
    """Zavřít a hned zase otevřít kvůli témuž prachu je horší než nic."""
    n = Nastaveni()
    minuta, r, p = _vetra_s_prachem(prach_fn=lambda m: 36.0,
                                    co2_fn=lambda m: 500.0, nast=n)
    assert minuta is not None
    # Poznatek se zapsal, takže prach o otevření znovu neřekne.
    assert p.pm_venku_horsi_do_s > (minuta + 1) * 60.0
    for m in range(minuta + 1, minuta + 40):
        v = Vstup(co2=500.0, pm25=36.0, pm10=50.0, t_in=20.0, t_out=-2.5,
                  cas_s=(m + 1) * 60.0, hodina=19.0)
        assert rozhodni(v, p, n).akce is not Akce.OTEVRIT, m

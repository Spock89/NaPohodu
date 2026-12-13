"""Světelný indikátor CO2: kdy výstraha začne, jak pásek barví a kdy skončí."""

import pytest

from indikator import (CERVENA, NEDOTAZENO_S, ZELENA, Stav, krok, prahy)

AL = (255, 167, 87)     # výchozí barva z Adaptive Lighting
JAS = 255
P = prahy(otevrit=800, zavrit=625, nabeh=55)


def _krok(s, co2, cas=0.0, spanek=False, sviti=True):
    return krok(s, co2, P, spanek, cas, AL, JAS, sviti)


def test_prahy_z_okna():
    assert (P.start, P.plna, P.konec) == (745, 800, 625)


def test_dlouhy_nabeh_nezajede_pod_zavreni():
    """Začátek pod prahem zavření by cestě dolů nenechal žádné místo."""
    p = prahy(otevrit=700, zavrit=650, nabeh=200)
    assert p.start == 650


def test_pod_zacatkem_nic():
    s = Stav()
    povel = _krok(s, 740)
    assert povel.rgb is None and not povel.konec
    assert not s.aktivni


def test_cesta_nahoru_cervena_a_jas():
    s = Stav()
    zacatek = _krok(s, 745)
    assert s.aktivni
    assert zacatek.rgb == AL           # na začátku výchozí barva
    assert zacatek.jas == 26           # a nízký jas
    pul = _krok(s, 772.5)
    assert pul.rgb[0] == 255 and 0 < pul.rgb[1] < AL[1]
    assert zacatek.jas < pul.jas < JAS
    plna = _krok(s, 800)
    assert plna.rgb == CERVENA and plna.jas == JAS
    assert _krok(s, 900).rgb == CERVENA


def test_cesta_dolu_jde_do_zelene_ne_do_bile():
    """Při klesání se barva nevrací k výchozí, ale jede k zelené."""
    s = Stav()
    for co2 in (760, 800, 810):
        _krok(s, co2)
    zeleni = []
    for co2 in (800, 760, 720, 680, 640):
        zeleni.append(_krok(s, co2).rgb[1])
    assert zeleni == sorted(zeleni)          # zelené přibývá
    assert _krok(s, 626).rgb[1] > 240
    # nikde po cestě dolů se neobjevila výchozí bílá
    assert s.vrchol == 810


def test_kratky_vzestup_pri_klesani_nezbeli():
    s = Stav()
    for co2 in (800, 700):
        _krok(s, co2)
    zpet = _krok(s, 720)
    assert zpet.rgb != AL and zpet.rgb[0] > zpet.rgb[2]


def test_vyvetrano_zelena_a_pak_konec():
    s = Stav()
    _krok(s, 800, sviti=False)
    zelena = _krok(s, 620)
    assert zelena.rgb == ZELENA and not zelena.konec
    konec = _krok(s, 620)
    assert konec.konec
    # integrace ho rozsvítila, nikdo jiný ho nezapnul → zhasnout
    assert konec.zhasnout


def test_sviti_li_predem_nezhasne():
    s = Stav()
    _krok(s, 800, sviti=True)
    _krok(s, 600)
    konec = _krok(s, 600)
    assert konec.konec and not konec.zhasnout


def test_cizi_zapnuti_necha_svitit():
    """Mezitím ho zapnula automatizace po západu — po výstraze svítí dál."""
    s = Stav()
    _krok(s, 800, sviti=False)
    s.cizi_zapnuti = True
    _krok(s, 600)
    konec = _krok(s, 600)
    assert konec.konec and not konec.zhasnout


def test_nedotazene_vyvetrani_skonci_potichu():
    s = Stav()
    _krok(s, 800, cas=0)
    assert _krok(s, 700, cas=60).rgb is not None
    assert _krok(s, 700, cas=60 + NEDOTAZENO_S - 1).rgb is not None
    konec = _krok(s, 700, cas=60 + NEDOTAZENO_S)
    assert konec.konec and konec.rgb is None     # bez zelené


def test_navrat_nad_zacatek_odpocet_nuluje():
    s = Stav()
    _krok(s, 800, cas=0)
    _krok(s, 700, cas=0)
    _krok(s, 760, cas=NEDOTAZENO_S - 10)
    povel = _krok(s, 700, cas=NEDOTAZENO_S + 10)
    assert not povel.konec


def test_spanek_ukonci_vystrahu():
    s = Stav()
    _krok(s, 800, sviti=False)
    konec = _krok(s, 800, spanek=True)
    assert konec.konec and konec.zhasnout
    # a dokud se spí, nic
    assert not _krok(Stav(), 900, spanek=True).konec


def test_stav_prezije_ulozeni():
    s = Stav()
    _krok(s, 790, cas=5)
    s.cizi_zapnuti = True
    obnoveny = Stav.nacti(s.uloz())
    assert obnoveny == s
    # neznámé klíče ze starší verze nevadí
    assert Stav.nacti({"aktivni": True, "neco": 1}).aktivni


@pytest.mark.parametrize("co2", [745, 760, 790, 800])
def test_jas_nikdy_nad_vychozi(co2):
    s = Stav()
    assert _krok(s, co2).jas <= JAS

"""Lista manual temporária de preços indisponíveis (fase1.precos_indisponiveis_manual; seção 6, "Preço indisponível manual").

Parser e YAML real; `remover_precos_manuais` (sem linha = indisponivel, o preço não é corrigido); gabarito da RAIZ4
(valores esperados escritos à mão, não recalculados); avisos; e o filtro em `ler_insumos` (banco de teste).
Nenhum teste usa banco real, rede ou pasta real.
"""

import dataclasses
from datetime import date

import pandas as pd
import pytest
import yaml

from fabrica_precos import precos_de
from processamento import calendario
from processamento.fatos.precos import (
    AVISO_PRECOS_MANUAL,
    INDISPONIVEL,
    OK,
    ErroParametrosPrecos,
    avisos_precos_indisponiveis_manual,
    carregar_parametros_precos,
    grade_de_precos,
    remover_precos_manuais,
    retornos_suspeitos,
    variacao,
)
from processamento.fatos.series import indice_base_100
from processamento.saida.insumos import ler_insumos

MOTIVO_REAL = "ajuste de desdobramento de 2,5016 da Yahoo só nesses pregões (degrau de +118% em 09/11)"
ENTRADA = ("RAIZ4", date(2026, 11, 3), date(2026, 11, 6), "teste")
ENTRADAS = (ENTRADA,)


def _yaml_com(tmp_path, mudar) -> str:
    """Copia o parametros.yaml real, aplica `mudar(bloco_fase1)` e grava em tmp_path."""
    dados = yaml.safe_load(calendario.CAMINHO_PARAMETROS.read_text(encoding="utf-8"))
    mudar(dados["fase1"])
    caminho = tmp_path / "parametros.yaml"
    caminho.write_text(yaml.safe_dump(dados, allow_unicode=True), encoding="utf-8")
    return str(caminho)


def _com_lista(lista):
    return lambda bloco: bloco.__setitem__("precos_indisponiveis_manual", lista)


def _item(**mudancas) -> dict:
    item = {"ticker": "RAIZ4", "de": "2026-11-03", "ate": "2026-11-06", "motivo": "teste"}
    item.update(mudancas)
    return item


# ---------------------------------------------------------------- a) parser

def test_entrada_valida_vira_quadrupla(tmp_path):
    params = carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([_item()])))
    assert params.precos_indisponiveis_manual == (("RAIZ4", date(2026, 11, 3), date(2026, 11, 6), "teste"),)


def test_repetir_ticker_com_periodos_diferentes(tmp_path):
    lista = [_item(), _item(de="2026-12-01", ate="2026-12-02", motivo="outro")]
    params = carregar_parametros_precos(_yaml_com(tmp_path, _com_lista(lista)))
    assert params.precos_indisponiveis_manual == (
        ("RAIZ4", date(2026, 11, 3), date(2026, 11, 6), "teste"),
        ("RAIZ4", date(2026, 12, 1), date(2026, 12, 2), "outro"),
    )


def test_chave_ausente_no_bloco_vira_lista_vazia(tmp_path):
    caminho = _yaml_com(tmp_path, lambda bloco: bloco.pop("precos_indisponiveis_manual"))
    assert carregar_parametros_precos(caminho).precos_indisponiveis_manual == ()


def test_faltando_ate_levanta_erro(tmp_path):
    item = _item()
    del item["ate"]
    with pytest.raises(ErroParametrosPrecos, match="faltam chaves"):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([item])))


def test_chave_extra_levanta_erro(tmp_path):
    with pytest.raises(ErroParametrosPrecos, match="chave desconhecida"):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([_item(pregoes=1)])))


def test_de_depois_de_ate_levanta_erro(tmp_path):
    with pytest.raises(ErroParametrosPrecos, match="não pode ser depois"):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([_item(de="2026-11-06", ate="2026-11-03")])))


def test_data_sem_aspas_levanta_erro(tmp_path):
    # sem aspas o YAML lê a data como `date`, e o parser só aceita texto AAAA-MM-DD
    with pytest.raises(ErroParametrosPrecos, match="AAAA-MM-DD"):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([_item(de=date(2026, 11, 3))])))


def test_nao_lista_levanta_erro(tmp_path):
    with pytest.raises(ErroParametrosPrecos, match="deve ser uma lista"):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista("RAIZ4")))


@pytest.mark.parametrize("mudanca, trecho", [
    ({"ticker": "  "}, "ticker deve ser"),
    ({"motivo": ""}, "motivo deve ser"),
])
def test_ticker_e_motivo_vazios_levantam_erro(tmp_path, mudanca, trecho):
    with pytest.raises(ErroParametrosPrecos, match=trecho):
        carregar_parametros_precos(_yaml_com(tmp_path, _com_lista([_item(**mudanca)])))


# ---------------------------------------------------------------- b) YAML real

def test_yaml_real_traz_a_raiz4_de_03_a_06_de_novembro():
    params = carregar_parametros_precos()
    assert params.precos_indisponiveis_manual == (("RAIZ4", date(2026, 11, 3), date(2026, 11, 6), MOTIVO_REAL),)


# ---------------------------------------------------------------- c) remover_precos_manuais

def _precos_duas_acoes() -> pd.DataFrame:
    datas = [ts.date() for ts in pd.bdate_range("2026-10-30", "2026-11-10")]
    return pd.concat([
        precos_de("RAIZ4", datas, [1.0] * len(datas)),
        precos_de("PETR4", datas, [2.0] * len(datas)),
    ], ignore_index=True)


def test_remover_tira_so_o_ticker_nas_bordas_inclusive():
    precos = _precos_duas_acoes()
    res = remover_precos_manuais(precos, ENTRADAS)

    raiz = res[res["ticker"] == "RAIZ4"]
    datas_raiz = set(pd.to_datetime(raiz["data"]).dt.normalize())
    assert datas_raiz == {pd.Timestamp(d) for d in ["2026-10-30", "2026-11-02", "2026-11-09", "2026-11-10"]}
    # PETR4 intacta nas mesmas datas
    assert (res["ticker"] == "PETR4").sum() == (precos["ticker"] == "PETR4").sum()
    assert len(res) == len(precos) - 4
    assert res["data"].dtype == precos["data"].dtype
    assert list(res.index) == list(range(len(res)))


def test_remover_sem_entradas_devolve_igual():
    precos = _precos_duas_acoes()
    assert remover_precos_manuais(precos, ()) is precos
    pd.testing.assert_frame_equal(remover_precos_manuais(precos, []), precos)


# ---------------------------------------------------------------- d) gabarito da RAIZ4

CAL = [
    date(2026, 10, 30), date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6),
    date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13),
]
AJUSTADO = [
    0.30, 0.10833102226257324, 0.11020981788635253, 0.10913050651550293, 0.11192873001098633,
    0.244, 0.214, 0.2143, 0.20, 0.20,
]
DIA_09 = pd.Timestamp("2026-11-09")
DIA_13 = pd.Timestamp("2026-11-13")
DIAS_MANUAIS = [pd.Timestamp(d) for d in ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]]


def _grade(com_remocao: bool):
    precos = precos_de("RAIZ4", CAL, AJUSTADO)
    if com_remocao:
        precos = remover_precos_manuais(precos, ENTRADAS)
    return grade_de_precos(precos, CAL, "fechamento_ajustado", ["RAIZ4"])


def test_sem_remover_o_retorno_de_09_e_suspeito():
    susp = retornos_suspeitos(_grade(False), -0.75, 1.0, 5)
    assert bool(susp.loc[DIA_09, "RAIZ4"]) is True


def test_com_remover_nenhum_retorno_e_suspeito():
    assert not retornos_suspeitos(_grade(True), -0.75, 1.0, 5).to_numpy().any()


def test_com_remover_variacao_de_09_contra_30_10():
    v = variacao(_grade(True), 1, 5)
    assert v.status.loc[DIA_09, "RAIZ4"] == OK
    assert v.valor.loc[DIA_09, "RAIZ4"] == pytest.approx(0.244 / 0.30 - 1, abs=1e-9)   # ≈ −0,186667


def test_com_remover_variacao_de_13_contra_30_10_em_5_pregoes():
    v = variacao(_grade(True), 5, 5)
    assert v.status.loc[DIA_13, "RAIZ4"] == OK
    assert v.valor.loc[DIA_13, "RAIZ4"] == pytest.approx(0.20 / 0.30 - 1, abs=1e-9)   # ≈ −0,333333


def test_com_remover_variacao_nos_dias_manuais_e_indisponivel():
    v = variacao(_grade(True), 1, 5)
    for dia in DIAS_MANUAIS:
        assert v.status.loc[dia, "RAIZ4"] == INDISPONIVEL


def test_com_remover_indice_base_100_nos_dias_manuais_e_indisponivel_e_09_vale_81_33():
    idx = indice_base_100(_grade(True))
    for dia in DIAS_MANUAIS:
        assert idx.status.loc[dia, "RAIZ4"] == INDISPONIVEL
    assert idx.valor.loc[DIA_09, "RAIZ4"] == pytest.approx(0.244 / 0.30 * 100, abs=1e-9)   # ≈ 81,3333


# ---------------------------------------------------------------- e) avisos

def test_aviso_aparece_quando_a_entrada_esta_ativa():
    avisos = avisos_precos_indisponiveis_manual(ENTRADAS, date(2026, 11, 13))
    assert len(avisos) == 1
    assert avisos[0] == AVISO_PRECOS_MANUAL.format(
        ticker="RAIZ4", de="2026-11-03", ate="2026-11-06", motivo="teste")
    assert "RAIZ4" in avisos[0] and "2026-11-03" in avisos[0] and "2026-11-06" in avisos[0]


def test_sem_aviso_antes_da_entrada():
    assert avisos_precos_indisponiveis_manual(ENTRADAS, date(2026, 11, 2)) == []


# ---------------------------------------------------------------- f) ler_insumos aplica o filtro

def test_ler_insumos_tira_so_a_combinacao_ticker_data_da_lista(banco_teste):
    ler = banco_teste()
    base = dataclasses.replace(carregar_parametros_precos(), precos_indisponiveis_manual=())
    sem = ler_insumos(date(2025, 10, 22), ler, existe_composicao=False, params_precos=base)

    linha = sem.precos.iloc[0]
    ticker = linha["ticker"]
    dia = pd.Timestamp(linha["data"]).normalize()
    entrada = ((ticker, dia.date(), dia.date(), "teste"),)
    com = ler_insumos(date(2025, 10, 22), ler, existe_composicao=False,
                      params_precos=dataclasses.replace(base, precos_indisponiveis_manual=entrada))

    sai = (sem.precos["ticker"] == ticker) & (pd.to_datetime(sem.precos["data"]).dt.normalize() == dia)
    assert sai.sum() >= 1
    assert len(com.precos) == len(sem.precos) - sai.sum()
    pd.testing.assert_frame_equal(com.precos, sem.precos[~sai].reset_index(drop=True))
    assert com.cal == sem.cal

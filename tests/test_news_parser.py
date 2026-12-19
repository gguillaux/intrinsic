import pytest

from app.services.news_parser import learn_aliases, parse_headline, reset_aliases


@pytest.fixture(autouse=True)
def _clean():
    reset_aliases()
    yield
    reset_aliases()


@pytest.mark.parametrize("title,asset,segment,company,news_type", [
    ("PAGUE MENOS (PGMN-NM) - Fato Relevante - 17/12/26", "PGMN", "NM", "PAGUE MENOS", "Fato Relevante"),
    ("DIRECIONAL (DIRR-NM) - Fato Relevante - 17/12/26", "DIRR", "NM", "DIRECIONAL", "Fato Relevante"),
    ("RAIZEN (RAIZ-N2) - Fato Relevante - 17/12/26", "RAIZ", "N2", "RAIZEN", "Fato Relevante"),
    ("MERCANTIL (BMEB-N1) - Fato Relevante - 17/12/26", "BMEB", "N1", "MERCANTIL", "Fato Relevante"),
    ("BRAZE INC (B1ZE) - Outros Comunicados ao Mercado - 18/12/26", "B1ZE", None, "BRAZE INC", "Outros Comunicados ao Mercado"),
    ("HAPVIDA (HAPV-NM) - Outros Comunicados ao Mercado - 04/05/26 (C)", "HAPV", "NM", "HAPVIDA", "Outros Comunicados ao Mercado"),
    ("MINERVA (BEEF-NM) - Anuncio Encerramento Distribuicao Publica-04/05/26", "BEEF", "NM", "MINERVA", "Anuncio Encerramento Distribuicao Publica"),
])
def test_regex_extraction(title, asset, segment, company, news_type):
    r = parse_headline(title)
    assert r["asset"] == asset
    assert r["segment"] == segment
    assert r["company"] == company
    assert r["news_type"] == news_type
    assert r["asset_source"] == "regex"


def test_ignores_non_ticker_parentheses():
    r = parse_headline("CANAL SEC (CASC) CRI E:191 S:1(s) Comunicado ao mercado - 18/12/2026")
    assert r["asset"] == "CASC"


def test_no_ticker_without_alias():
    r = parse_headline("INVESTOBANK 66.731.874/0001-27 - Fato Relevante")
    assert r["asset"] is None


def test_alias_resolution_from_history():
    learn_aliases(["DIRECIONAL (DIRR-NM) - Fato Relevante - 01/12/26",
                   "VRGLINHAS (VRGL) - Comunicado - 01/12/26"])
    r = parse_headline("Direcional - Comunicado ao Mercado")
    assert r["asset"] == "DIRR" and r["asset_source"] == "alias"
    assert parse_headline("VRGLINHAS AEREAS - Fato Relevante")["asset"] == "VRGL"

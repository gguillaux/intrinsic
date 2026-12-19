"""
Unit tests for Market News PR 1:
  - Materiality classification (material, proventos, routine, other)
  - Instrument tagging (bdr, etf, cri_cra, fii, stock)
  - Ticker root normalization & watchlist matching (configured + index)
  - Correction marker (C) detection
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.news_classifier import (
    classify_category,
    classify_instrument,
    extract_ticker_root,
)
from app.services.news_parser import parse_headline
from app.services.news_service import get_watchlist_roots


@pytest.mark.parametrize(
    "news_type,title,expected",
    [
        ("Fato Relevante", "DIRECIONAL (DIRR-NM) - Fato Relevante - 17/12/26", "material"),
        ("Alienacao de Participacao Acionaria", "HAPVIDA (HAPV-NM) - Alienacao de Participacao Acionaria", "material"),
        ("Anuncio Encerramento Distribuicao Publica", "MINERVA (BEEF-NM) - Oferta Publica", "material"),
        ("Recompra de Acoes", "ITAU (ITUB) - Programa de Recompra", "material"),
        ("Aviso aos Acionistas", "GER PARANAP (GEPA) - Aviso aos Acionistas - 11/12/26", "proventos"),
        ("Aviso aos Cotistas", "FII HGLG11 - Aviso aos Cotistas - Rendimentos", "proventos"),
        ("Dividendos e JCP", "PETROBRAS (PETR) - Pagamento de JCP", "proventos"),
        ("Ata Reuniao do Conselho de Administracao", "MERCANTIL (BMEB-N1) - Ata Reuniao do Conselho", "routine"),
        ("Dados diarios", "CAIXAETFXBOV (XBOV) - Dados diarios", "routine"),
        ("Outros Comunicados ao Mercado", "BRAZE INC (B1ZE) - Outros Comunicados ao Mercado", "routine"),
        ("VM Posicao Individual (Cia,Controladas e Coligadas)", "MATER DEI (MATD-NM) - VM Posicao Individual", "routine"),
        ("Informe Mensal", "HGLG11 - Informe Mensal", "routine"),
        ("Estatuto Social", "JSL (JSLG-NM) - Estatuto Social", "routine"),
        ("Nota Esclarecimento", "EMPRESA X - Nota Esclarecimento", "other"),
    ],
)
def test_classify_category(news_type, title, expected):
    assert classify_category(news_type, title) == expected


@pytest.mark.parametrize(
    "asset,title,expected",
    [
        ("B1ZE", "BRAZE INC (B1ZE) - Outros Comunicados ao Mercado", "bdr"),
        ("K1YS", "KRYSTAL INC (K1YS) - Outros Comunicados ao Mercado", "bdr"),
        ("CASC", "CANAL SEC (CASC) CRI E:191 S:1(s) Comunicado ao mercado", "cri_cra"),
        ("XBOV", "CAIXAETFXBOV (XBOV) - Dados diarios", "etf"),
        ("HCTB", "FII HCTB (HCTB) - Fato Relevante", "fii"),
        ("DIRR", "DIRECIONAL (DIRR-NM) - Fato Relevante", "stock"),
    ],
)
def test_classify_instrument(asset, title, expected):
    assert classify_instrument(asset, title) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("PETR4.SA", "PETR"),
        ("HGLG11.SA", "HGLG"),
        ("wege3", "WEGE"),
        ("DIRR", "DIRR"),
        ("b1ze34.sa", "B1ZE"),
        ("", ""),
    ],
)
def test_extract_ticker_root(raw, expected):
    assert extract_ticker_root(raw) == expected


def test_is_correction_flag():
    corrected = parse_headline("HAPVIDA (HAPV-NM) - Outros Comunicados ao Mercado - 04/05/26 (C)")
    normal = parse_headline("HAPVIDA (HAPV-NM) - Outros Comunicados ao Mercado - 04/05/26")
    assert corrected["is_correction"] is True
    assert normal["is_correction"] is False


def test_watchlist_roots_from_watch_param():
    roots = get_watchlist_roots(watch="PETR4.SA, hglg11.sa, DIRR", index=None)
    assert roots == {"PETR", "HGLG", "DIRR"}


@patch("app.api.routes.fetch_and_store_news")
def test_news_route_forwards_watch_and_index(mock_fetch):
    mock_fetch.return_value = [
        {
            "id": 1,
            "title": "DIRECIONAL (DIRR-NM) - Fato Relevante - 17/12/26",
            "asset": "DIRR",
            "category": "material",
            "instrument": "stock",
            "in_watchlist": True,
        }
    ]
    client = TestClient(app)
    resp = client.get("/api/news?date=2026-12-17&watch=DIRR3.SA&index=IBOV")
    assert resp.status_code == 200
    mock_fetch.assert_called_once_with(
        target_date_str="2026-12-17",
        watch="DIRR3.SA",
        index="IBOV",
        include_reaction=True,
        from_date_str=None,
        to_date_str=None,
        categories=None,
        types=None,
        tickers=None,
        limit=200,
    )
    assert resp.json()[0]["in_watchlist"] is True

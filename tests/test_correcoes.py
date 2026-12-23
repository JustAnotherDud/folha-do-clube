# -*- coding: utf-8 -*-
"""Testes das correcções, com o Strava falso do harness. Correr: python -m pytest tests/test_correcoes.py"""
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import requests

import harness


class Sessao:
    def __init__(self, resposta):
        self.resposta = resposta

    def get(self, url, headers=None, timeout=None):
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


@pytest.mark.parametrize("falha", [
    requests.Timeout("lento"),
    harness.Resposta(harness.BASE + "/activities/1", "Too Many Requests", 429),
    harness.Resposta(harness.BASE + "/login", "<form>"),
])
def test_flagged_falha_nao_fica_em_cache(falha):
    with harness.sandbox() as tmp:
        prs = importlib.import_module("scrape_prs")
        assert not prs.actividades_flagged(Sessao(falha), {"1"}).get("1")
        assert "1" not in json.loads((tmp / "flagged.json").read_text(encoding="utf-8"))


def test_localizacao_com_erro_de_rede_nao_fica_em_cache():
    with harness.sandbox() as tmp:
        comum = importlib.import_module("comum")
        comum.localizar_segmentos(["1005"])   # o Strava falso dá ConnectionError
        assert "1005" not in json.loads((tmp / "localizacoes.json").read_text(encoding="utf-8"))


def test_elevacao_com_separador_de_milhar():
    with harness.sandbox():
        scrape = importlib.import_module("scrape")
        html = harness.tabela_leader([harness.linha("1", elev="1,234 m")])
        assert scrape.parse_rows(html)[0]["elev_m"] == 1234


def test_mesmo_segmento_em_kom_e_top10_da_uma_linha():
    with harness.sandbox():
        scrape = importlib.import_module("scrape")
        rows = scrape.parse_rows(harness.tabela_leader(
            [harness.linha("1", 2), harness.linha("2", 5), harness.linha("1", 1)]))
        assert [(r["url"][-1], r["posicao"]) for r in scrape.sem_repetidos(rows)] == [("1", 1), ("2", 5)]


def test_index_escapa_tipo_desconhecido():
    if not shutil.which("node"):
        pytest.skip("sem node")
    html = (harness.RAIZ / "index.html").read_text(encoding="utf-8")
    ini = html.index("function escHtml")
    esc = html[ini:html.index("\n}\n", ini) + 3]
    tipos = next(l for l in html.splitlines() if l.startswith("const TIPOS"))
    fn = next(l for l in html.splitlines() if l.startswith("function emojiTipo"))
    js = f"{esc}\n{tipos}\n{fn}\nprocess.stdout.write(emojiTipo('<img>'))"
    saida = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert saida == "&lt;img&gt;"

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


# ---------------------------------------------------------------- quedas

def correr_com_anterior(monkeypatch, modulo, nome, chave, anterior, aceitar=None):
    """Corre main() na sandbox com um JSON anterior; devolve (mensagem de saída, ficheiros iguais?)."""
    monkeypatch.delenv("ACEITAR_QUEDAS", raising=False)
    if aceitar:
        monkeypatch.setenv("ACEITAR_QUEDAS", aceitar)
    with harness.sandbox() as tmp:
        (tmp / nome).write_text(json.dumps({"gerado": "x", chave: anterior}), encoding="utf-8")
        antes = {p.name: p.read_bytes() for p in tmp.glob("*.json")}
        saida = None
        try:
            importlib.import_module(modulo).main()
        except SystemExit as e:
            saida = str(e.code)
        return saida, antes == {p.name: p.read_bytes() for p in tmp.glob("*.json")}


def linhas_de(nome, n):
    return [{"atleta": nome, "url": f"{harness.BASE}/segments/{5000 + i}"} for i in range(n)]


def test_data_queda_para_sem_escrever(monkeypatch):
    # Bruno é membro e o Strava falso não lhe dá linhas
    saida, igual = correr_com_anterior(monkeypatch, "scrape", "data.json", "linhas", linhas_de("Bruno", 3))
    assert "Bruno: 3 -> 0" in saida and "aceitar_quedas" in saida
    assert igual


@pytest.mark.parametrize("anterior,aceitar", [
    (linhas_de("Saiu", 50), None),                                   # já não é membro
    (linhas_de("Bruno", 3), "true"),                                 # override
    (linhas_de("Bruno", 2), None),                                   # abaixo de 3
    ([{"atleta": "Bruno", "url": "/segments/30832045"}] * 3, None),  # ignorados
])
def test_data_deixa_passar(monkeypatch, anterior, aceitar):
    saida, _ = correr_com_anterior(monkeypatch, "scrape", "data.json", "linhas", anterior, aceitar)
    assert saida is None


def test_override_so_com_true(monkeypatch):
    saida, igual = correr_com_anterior(monkeypatch, "scrape", "data.json", "linhas",
                                       linhas_de("Bruno", 3), "false")
    assert saida and igual


@pytest.mark.parametrize("antes,depois,dispara", [
    (2, 0, False), (3, 0, True), (9, 1, False), (10, 8, False), (10, 7, True),
    (15, 12, False), (15, 11, True),
])
def test_limites_data(antes, depois, dispara):
    with harness.sandbox():
        assert importlib.import_module("scrape").queda_linhas(antes, depois) is dispara


@pytest.mark.parametrize("antes,depois,dispara", [
    (1, 0, True), (8, 4, False), (8, 3, True), (5, 3, False), (5, 2, True), (0, 0, False),
])
def test_limites_prs(antes, depois, dispara):
    with harness.sandbox():
        assert importlib.import_module("scrape_prs").queda_prs(antes, depois) is dispara


def distancias(n):
    return {f"d{i}": {"tempo": "1:00", "url": ""} for i in range(n)}


@pytest.mark.parametrize("anterior,aceitar,dispara", [
    ({"Ana": distancias(1)}, None, True),     # membro que vem sem nada
    ({"Ana": distancias(1)}, "true", False),
    ({"Saiu": distancias(9)}, None, False),
    ({"Bruno": distancias(2)}, None, False),  # único effort é flagged: 1 bruto de 2 chega
])
def test_prs(monkeypatch, anterior, aceitar, dispara):
    saida, igual = correr_com_anterior(monkeypatch, "scrape_prs", "prs.json", "atletas", anterior, aceitar)
    if dispara:
        assert "prs.json: queda suspeita (Ana: 1 -> 0)" in saida and igual
    else:
        assert saida is None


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

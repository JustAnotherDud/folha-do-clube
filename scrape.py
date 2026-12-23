# -*- coding: utf-8 -*-
"""Lê os KOMs/Top10s dos membros do clube e escreve data.json.

    STRAVA_SESSION=<cookie _strava4_session> python scrape.py

A posição vem no ícone (icon-segment-effort-NN.svg, KOM=01).
Sai com erro se a sessão expirou.
"""
import re
import sys
import time
from collections import Counter

from bs4 import BeautifulSoup

from comum import (extrair_seg_id, get, gravar_saida, iso_date, ler_cache, localizar_segmentos,
                   normalizar_tempo, sessao, travar_quedas)

CLUBE = "nozes"
# alcunhas; quem não estiver aqui usa o primeiro nome do perfil
ALCUNHAS = {"100300630": "Zé", "135219743": "Xeira"}
# segmentos com bug no Strava a excluir (id numérico do URL /segments/<id>)
IGNORAR = {
    "30832045",  # bugado
    "38123078",  # bugado
    "8843490",  # bugado
}
BASE = "https://www.strava.com"
PAGE_DELAY = 1.5


def parse_rows(html):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.my-segments")
    if not table:
        return []
    rows = []
    for tr in table.select("tbody tr"):
        seg = tr.select_one("a[href^='/segments/']")
        if not seg:
            continue
        if extrair_seg_id(seg["href"]) in IGNORAR:
            continue
        effort = tr.select_one("a[href^='/segment_efforts/']")
        icon = tr.select_one("td.icon img")
        m = re.search(r"icon-segment-effort-(\d+)", icon["src"]) if icon else None
        nowrap = [td.get_text(" ", strip=True) for td in tr.select("td.no-wrap")]
        tds = tr.find_all("td")
        rows.append({
            "posicao": int(m.group(1)) if m else 0,
            "tipo": tds[1].get_text(" ", strip=True) if len(tds) > 1 else "",
            "segmento": seg.get_text(strip=True),
            "url": BASE + seg["href"],
            "effort_url": (BASE + effort["href"]) if effort else "",
            "dist_km": float(nowrap[0].replace(" km", "")) if nowrap else 0,
            "elev_m": int((nowrap[1] if len(nowrap) > 1 else "0").replace(" m", "").replace(",", "") or 0),
            "tempo": normalizar_tempo(effort.get_text(strip=True)) if effort else "",
            "data": iso_date(tr.find("time").get_text(strip=True)) if tr.find("time") else "",
        })
    return rows


def sem_repetidos(rows):
    """Uma linha por segmento de um atleta (pode vir na lista KOM e na Top10): fica a melhor posição."""
    por_seg = {}
    for r in rows:
        sid = extrair_seg_id(r["url"])
        if sid not in por_seg or (r["posicao"] or 99) < (por_seg[sid]["posicao"] or 99):
            por_seg[sid] = r
    return list(por_seg.values())


def queda_linhas(antes, depois):
    """>= 3 linhas passam a 0, ou >= 10 perdem mais de 20 %. Perder um KOM é normal."""
    return (antes >= 3 and depois == 0) or (antes >= 10 and (antes - depois) * 5 > antes)


def membros_clube(s):
    """Lista (id, nome) dos membros do clube, com paginação."""
    atletas, n = {}, 1
    while True:
        r = get(s, f"{BASE}/clubs/{CLUBE}/members?page={n}")
        soup = BeautifulSoup(r.text, "html.parser")
        antes = len(atletas)
        for a in soup.select("a[href^='/athletes/']"):
            m = re.fullmatch(r"/athletes/(\d+)", a["href"])
            nome = a.get_text(strip=True)
            if m and nome:
                aid = m.group(1)
                atletas.setdefault(aid, ALCUNHAS.get(aid, nome.split()[0]))
        if n == 1 and not atletas:   # diz porquê, em vez de só "0 linhas"
            get(s, f"{BASE}/dashboard")   # sai com "Sessão expirada" se mandar para o login
            titulo = soup.title.get_text(strip=True) if soup.title else "?"
            sys.exit(f"0 membros com sessão válida: a página do clube mudou. "
                     f"HTTP {r.status_code}, URL {r.url}, título {titulo!r}")
        if len(atletas) == antes:    # página sem membros novos = fim
            break
        n += 1
        time.sleep(PAGE_DELAY)
    return sorted(atletas.items(), key=lambda kv: kv[1].lower())


def main():
    s = sessao()
    atletas = membros_clube(s)
    print(f"{len(atletas)} membros: " + ", ".join(n for _, n in atletas))

    linhas = []
    for athlete_id, nome in atletas:
        do_atleta = []
        for top_tens in (False, True):
            n = 1
            while True:
                url = (f"{BASE}/athletes/{athlete_id}/segments/leader"
                       f"?page={n}" + ("&top_tens=true" if top_tens else ""))
                rows = parse_rows(get(s, url).text)
                if not rows:
                    break
                for row in rows:
                    row["atleta"] = nome
                do_atleta.extend(rows)
                print(f"  {nome} {'Top10' if top_tens else 'KOM'} pág {n}: {len(rows)}")
                n += 1
                time.sleep(PAGE_DELAY)
        linhas.extend(sem_repetidos(do_atleta))

    if not linhas:
        sys.exit("0 linhas — estrutura da página mudou ou bloqueio anti-bot.")

    # sem os segmentos entretanto ignorados: saem de propósito
    anteriores = [l for l in ler_cache("data.json").get("linhas", [])
                  if extrair_seg_id(l["url"]) not in IGNORAR]
    travar_quedas("data.json", Counter(a for a, _ in {(l["atleta"], l["url"]) for l in anteriores}),
                  Counter(l["atleta"] for l in linhas), {n for _, n in atletas}, queda_linhas)

    ids = {extrair_seg_id(l["url"]) for l in linhas} - {None}

    locais = localizar_segmentos(ids)
    for l in linhas:
        info = locais.get(extrair_seg_id(l["url"]), {})
        l["cidade"] = info.get("cidade", "")
        l["pais"] = info.get("pais", "")

    gravar_saida("data.json", "linhas", linhas)
    print(f"{len(linhas)} linhas -> data.json")


if __name__ == "__main__":
    main()

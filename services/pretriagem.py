"""
Pré-triagem automática em fontes OFICIAIS (APIs públicas), para empresas com prazo encerrado.

Fontes:
  * BrasilAPI (dados abertos da Receita Federal): situação cadastral, nome fantasia,
    município/UF, CNAEs e quadro societário. Fallback: publica.cnpj.ws.
  * PNCP (Portal Nacional de Contratações Públicas): contratos em que o CNPJ aparece.
  * Portal da Transparência (CGU): contratos federais — só se houver TRANSPARENCIA_API_KEY.

O resultado é uma PRÉ-TRIAGEM: não é constatação. Fica guardado à parte e só entra no
registro da diligência se o agente decidir inseri-lo após conferir.

Não faz buscas no Google nem em redes sociais (resultado ruidoso e risco de bloqueio do IP).
"""
from __future__ import annotations

import os
import time
from datetime import datetime

import requests

from services.utils import agora_local, formatar_cnpj, limpar_cnpj

TIMEOUT = 20
CABECALHOS = {"User-Agent": "CREA-MS-DFI-fiscalizacao-art59/1.0 (dfi@creams.org.br)",
              "Accept": "application/json"}
PAUSA_ENTRE_EMPRESAS = 2.0      # segundos, no modo em lote (respeita limites das APIs)


# --------------------------------------------------------------------------- #
# Fontes
# --------------------------------------------------------------------------- #
def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers={**CABECALHOS, **kw.pop("headers", {})}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


def consultar_cadastro(cnpj: str) -> dict:
    """Dados cadastrais normalizados. Tenta BrasilAPI e, se falhar, publica.cnpj.ws."""
    num = limpar_cnpj(cnpj)
    try:
        d = _get(f"https://brasilapi.com.br/api/cnpj/v1/{num}").json()
        return {
            "fonte": "BrasilAPI (dados abertos da Receita Federal)",
            "razao_social": d.get("razao_social"),
            "nome_fantasia": d.get("nome_fantasia") or None,
            "situacao": d.get("descricao_situacao_cadastral"),
            "municipio": (d.get("municipio") or "").title() or None,
            "uf": d.get("uf"),
            "inicio_atividade": d.get("data_inicio_atividade"),
            "cnae_principal": f"{d.get('cnae_fiscal') or ''} – {d.get('cnae_fiscal_descricao') or ''}".strip(" –"),
            "cnaes_secundarios": [f"{c.get('codigo')} – {c.get('descricao')}"
                                  for c in (d.get("cnaes_secundarios") or []) if c.get("codigo")],
            "socios": [f"{s.get('nome_socio')} ({s.get('qualificacao_socio') or '—'})"
                       for s in (d.get("qsa") or []) if s.get("nome_socio")],
            "telefone": d.get("ddd_telefone_1") or None,
            "email": d.get("email") or None,
        }
    except Exception as exc_brasilapi:  # noqa: BLE001
        try:
            d = _get(f"https://publica.cnpj.ws/cnpj/{num}").json()
            est = d.get("estabelecimento") or {}
            ativ = est.get("atividade_principal") or {}
            return {
                "fonte": "CNPJ.ws (dados abertos da Receita Federal)",
                "razao_social": d.get("razao_social"),
                "nome_fantasia": est.get("nome_fantasia") or None,
                "situacao": est.get("situacao_cadastral"),
                "municipio": ((est.get("cidade") or {}).get("nome") or "").title() or None,
                "uf": (est.get("estado") or {}).get("sigla"),
                "inicio_atividade": est.get("data_inicio_atividade"),
                "cnae_principal": f"{ativ.get('subclasse') or ''} – {ativ.get('descricao') or ''}".strip(" –"),
                "cnaes_secundarios": [f"{a.get('subclasse')} – {a.get('descricao')}"
                                      for a in (est.get("atividades_secundarias") or [])],
                "socios": [f"{s.get('nome')} ({(s.get('qualificacao_socio') or {}).get('descricao') or '—'})"
                           for s in (d.get("socios") or []) if s.get("nome")],
                "telefone": f"{est.get('ddd1') or ''} {est.get('telefone1') or ''}".strip() or None,
                "email": est.get("email") or None,
            }
        except Exception as exc_cnpjws:  # noqa: BLE001
            raise RuntimeError(f"BrasilAPI: {exc_brasilapi} | CNPJ.ws: {exc_cnpjws}") from exc_cnpjws


def consultar_pncp(cnpj: str, limite: int = 20) -> list[dict]:
    """Contratos no PNCP em que o CNPJ aparece (busca do próprio portal)."""
    num = limpar_cnpj(cnpj)
    r = _get("https://pncp.gov.br/api/search/", params={
        "q": num, "tipos_documento": "contrato", "ordenacao": "-data",
        "pagina": 1, "tam_pagina": limite, "status": "todos"})
    itens = (r.json() or {}).get("items") or []
    contratos = []
    for it in itens:
        url = it.get("item_url") or ""
        contratos.append({
            "data": (it.get("data_assinatura") or it.get("data_publicacao_pncp") or "")[:10],
            "orgao": it.get("orgao_nome"),
            "municipio_uf": " / ".join(x for x in (it.get("municipio_nome"), it.get("uf")) if x),
            "objeto": (it.get("description") or it.get("title") or "").strip()[:300],
            "valor": it.get("valor_global"),
            "link": f"https://pncp.gov.br/app{url}" if url.startswith("/") else url or None,
        })
    return contratos


def consultar_transparencia(cnpj: str, chave: str) -> list[dict]:
    """Contratos federais vinculados ao CNPJ (Portal da Transparência / CGU)."""
    num = limpar_cnpj(cnpj)
    r = _get("https://api.portaldatransparencia.gov.br/api-de-dados/contratos/cpf-cnpj",
             params={"cpfCnpj": num, "pagina": 1}, headers={"chave-api-dados": chave})
    contratos = []
    for c in r.json() or []:
        ug = c.get("unidadeGestora") or {}
        orgao = (ug.get("orgaoVinculado") or {}).get("nome") or ug.get("nome")
        contratos.append({
            "data": c.get("dataAssinatura"),
            "orgao": orgao,
            "numero": c.get("numero"),
            "objeto": (c.get("objeto") or "").strip()[:300],
            "valor": c.get("valorFinalCompra") or c.get("valorInicialCompra"),
            "link": f"https://portaldatransparencia.gov.br/contratos/{c['id']}" if c.get("id") else None,
        })
    return contratos


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
def executar(cnpj: str) -> dict:
    """Consulta todas as fontes. Falha de uma fonte não impede as demais."""
    resultado: dict = {"cnpj": formatar_cnpj(cnpj),
                       "consultado_em": agora_local().strftime("%Y-%m-%d %H:%M"),
                       "cadastro": None, "pncp": None, "transparencia": None, "erros": {}}
    try:
        resultado["cadastro"] = consultar_cadastro(cnpj)
    except Exception as exc:  # noqa: BLE001
        resultado["erros"]["cadastro"] = str(exc)[:300]
    try:
        resultado["pncp"] = consultar_pncp(cnpj)
    except Exception as exc:  # noqa: BLE001
        resultado["erros"]["pncp"] = str(exc)[:300]
    chave = os.getenv("TRANSPARENCIA_API_KEY", "").strip()
    if chave:
        try:
            resultado["transparencia"] = consultar_transparencia(cnpj, chave)
        except Exception as exc:  # noqa: BLE001
            resultado["erros"]["transparencia"] = str(exc)[:300]
    return resultado


def executar_lote(cnpjs: list[str], ao_concluir=None) -> dict[str, dict]:
    """Consulta várias empresas com pausa entre elas. `ao_concluir(i, cnpj, resultado)` opcional."""
    saida = {}
    for i, cnpj in enumerate(cnpjs):
        if i:
            time.sleep(PAUSA_ENTRE_EMPRESAS)
        saida[cnpj] = executar(cnpj)
        if ao_concluir:
            ao_concluir(i, cnpj, saida[cnpj])
    return saida


def alertas(resultado: dict) -> list[str]:
    """Pontos que merecem atenção do agente (não são conclusões)."""
    out = []
    cad = resultado.get("cadastro") or {}
    if cad.get("situacao") and str(cad["situacao"]).upper() != "ATIVA":
        out.append(f"Situação cadastral: {cad['situacao']} (verificar antes de prosseguir).")
    if cad.get("uf") and cad["uf"] != "MS":
        out.append(f"Sede fora de MS ({cad.get('municipio') or '?'}/{cad['uf']}).")
    n_pncp = len(resultado.get("pncp") or [])
    n_cgu = len(resultado.get("transparencia") or [])
    if n_pncp:
        out.append(f"{n_pncp} contrato(s) público(s) no PNCP com este CNPJ — conferir objeto e período.")
    if n_cgu:
        out.append(f"{n_cgu} contrato(s) federal(is) no Portal da Transparência — conferir objeto.")
    return out


def _moeda(v) -> str:
    try:
        return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def texto_para_registro(resultado: dict) -> str:
    """Resumo em texto para o agente inserir no registro da diligência, citando fonte e data."""
    quando = resultado.get("consultado_em", "")
    try:
        quando = datetime.strptime(quando, "%Y-%m-%d %H:%M").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        pass
    linhas = [f"[Pré-triagem automática em fontes oficiais – consulta em {quando}; conferida pelo agente]"]
    cad = resultado.get("cadastro")
    if cad:
        linhas.append(f"Cadastro ({cad['fonte']}): situação {cad.get('situacao') or '—'}; "
                      f"{cad.get('municipio') or '—'}/{cad.get('uf') or '—'}; "
                      f"nome fantasia: {cad.get('nome_fantasia') or '—'}; "
                      f"CNAE principal: {cad.get('cnae_principal') or '—'}.")
    for nome, chave in (("PNCP", "pncp"), ("Portal da Transparência", "transparencia")):
        itens = resultado.get(chave)
        if itens is None:
            continue
        if not itens:
            linhas.append(f"{nome}: nenhum contrato localizado.")
            continue
        linhas.append(f"{nome}: {len(itens)} contrato(s):")
        for c in itens[:10]:
            linhas.append(f"  - {c.get('data') or '—'} | {c.get('orgao') or '—'} | "
                          f"{c.get('objeto') or '—'} | {_moeda(c.get('valor'))} | {c.get('link') or ''}")
    return "\n".join(linhas)

"""
Assistente de investigação em fontes abertas (OSINT).

Gera links de busca pré-formatados (dorks) com a Razão Social, o nome fantasia e o CNPJ,
agrupados pelas categorias usadas na diligência de constatação de atuação. Quando o
município/UF da sede é conhecido (pré-triagem), as buscas são restritas à região.
Nenhuma busca é feita automaticamente: o agente abre cada link e registra o que encontrar.
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from services.utils import formatar_cnpj, limpar_cnpj

_SUFIXOS = r"\b(LTDA|ME|EPP|EIRELI|S/?A|SLU|MEI|LIMITADA)\b\.?"

# Sites que só replicam dados cadastrais do CNPJ e poluem os resultados
AGREGADORES = ["cnpj.biz", "econodata.com.br", "casadosdados.com.br", "cnpja.com", "cnpj.info"]

ESTADOS = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão",
    "MT": "Mato Grosso", "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Pará",
    "PB": "Paraíba", "PR": "Paraná", "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte", "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima",
    "SC": "Santa Catarina", "SP": "São Paulo", "SE": "Sergipe", "TO": "Tocantins",
}


def nome_busca(razao_social: str) -> str:
    """Remove sufixos societários para ampliar a busca ('ACME OBRAS LTDA ME' -> 'ACME OBRAS')."""
    nome = re.sub(_SUFIXOS, "", (razao_social or "").upper())
    nome = re.sub(r"[-–.,]+\s*$", "", re.sub(r"\s+", " ", nome)).strip()
    return nome or razao_social


def _google(q: str) -> str:
    return f"https://www.google.com/search?q={quote_plus(q)}"


def _sem_agregadores() -> str:
    return " ".join(f"-site:{s}" for s in AGREGADORES)


def gerar_links(razao_social: str, cnpj: str, municipio: str | None = None, uf: str | None = "MS",
                nome_fantasia: str | None = None) -> dict[str, list[dict]]:
    """Retorna {categoria: [{rotulo, url, descricao}]}, na ordem recomendada de diligência."""
    nome = nome_busca(razao_social)
    fantasia = nome_busca(nome_fantasia) if nome_fantasia else ""
    if fantasia and fantasia.upper() == nome.upper():
        fantasia = ""
    cnpj_fmt = formatar_cnpj(cnpj)
    cnpj_num = limpar_cnpj(cnpj)
    uf = (uf or "MS").upper()
    estado = ESTADOS.get(uf, uf)

    nomes = f'("{nome}" OR "{fantasia}")' if fantasia else f'"{nome}"'
    ident = f'("{nome}" OR "{cnpj_fmt}" OR "{cnpj_num}"' + (f' OR "{fantasia}"' if fantasia else "") + ")"
    # Região: cidade da sede (se conhecida) OU o estado
    regiao = (f'("{municipio}" OR "{estado}" OR "{uf}")' if municipio else f'("{estado}" OR "{uf}")')
    local_txt = f"{municipio}/{uf}" if municipio else estado

    return {
        "1. Redes sociais e presença comercial": [
            {"rotulo": "Instagram",
             "url": _google(f"site:instagram.com {nomes} {regiao}"),
             "descricao": f"Postagens de obras, serviços e portfólio ({local_txt})."},
            {"rotulo": "Facebook",
             "url": _google(f"site:facebook.com {nomes} {regiao}"),
             "descricao": f"Página comercial, avaliações e publicações ({local_txt})."},
            {"rotulo": "LinkedIn",
             "url": _google(f"site:linkedin.com {nomes} {regiao}"),
             "descricao": "Página da empresa e profissionais vinculados."},
            {"rotulo": "Google Maps",
             "url": f"https://www.google.com/maps/search/{quote_plus(f'{fantasia or nome} {municipio or estado}')}",
             "descricao": "Endereço, fotos e avaliações de clientes."},
        ],
        "2. Obras, serviços e documentos": [
            {"rotulo": "Obras e serviços técnicos",
             "url": _google(f"{ident} (obra OR reforma OR construção OR instalação OR manutenção "
                            f"OR projeto) {regiao} {_sem_agregadores()}"),
             "descricao": f"Indícios de execução de obras/serviços de engenharia ({local_txt})."},
            {"rotulo": "Contratos / empenhos / NF",
             "url": _google(f'{ident} (contrato OR empenho OR "nota fiscal" OR "ordem de serviço") '
                            f"{_sem_agregadores()}"),
             "descricao": "Busca geral por contratos, empenhos e notas fiscais."},
            {"rotulo": "Documentos PDF/planilhas",
             "url": _google(f"{ident} (filetype:pdf OR filetype:xlsx OR filetype:xls)"),
             "descricao": "Atas, planilhas orçamentárias e relatórios publicados."},
        ],
        "3. Diários Oficiais e licitações": [
            {"rotulo": "Diários Oficiais",
             "url": _google(f'{ident} (site:ms.gov.br OR site:diariooficialms.com.br OR '
                            f'site:diariomunicipal.com.br OR site:gov.br) (extrato OR homologação OR contrato)'),
             "descricao": "Extratos de contrato, homologações e publicações oficiais."},
            {"rotulo": "Licitações em geral",
             "url": _google(f'{ident} (licitação OR pregão OR "tomada de preços" OR dispensa '
                            f'OR "ata de registro de preços") {_sem_agregadores()}'),
             "descricao": "Participação em certames públicos."},
            {"rotulo": "PNCP (portal)",
             "url": f"https://pncp.gov.br/app/editais?q={quote_plus(cnpj_num)}",
             "descricao": "Abre o PNCP no navegador (a pré-triagem já consulta os contratos)."},
            {"rotulo": "Portal da Transparência (CGU)",
             "url": f"https://portaldatransparencia.gov.br/busca?termo={cnpj_num}",
             "descricao": "Pagamentos e contratos federais vinculados ao CNPJ."},
        ],
        "4. Cadastro do CNPJ": [
            {"rotulo": "Receita Federal (Comprovante CNPJ)",
             "url": "https://solucoes.receita.fazenda.gov.br/Servicos/cnpjreva/Cnpjreva_Solicitacao.aspx",
             "descricao": f"Informe o CNPJ {cnpj_fmt} (exige captcha). Comprovante oficial para o dossiê."},
            {"rotulo": "BrasilAPI (JSON)",
             "url": f"https://brasilapi.com.br/api/cnpj/v1/{cnpj_num}",
             "descricao": "Dados abertos: situação, CNAEs, sócios e endereço."},
        ],
    }

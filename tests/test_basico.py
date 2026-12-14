"""Testes básicos (pytest). Usam um banco SQLite temporário."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/teste.db"

from database import db_manager as db  # noqa: E402
from services import mailer  # noqa: E402
from services.utils import (formatar_cnpj, limpar_cnpj, numero_por_extenso,  # noqa: E402
                            validar_cnpj, validar_email)


def test_cnpj():
    assert validar_cnpj("11.222.333/0001-81")
    assert not validar_cnpj("11.222.333/0001-82")
    assert validar_cnpj("12ABC34501DE35")             # CNPJ alfanumérico
    assert limpar_cnpj("1222333000181.0") == "01222333000181"
    assert formatar_cnpj("11222333000181") == "11.222.333/0001-81"


def test_email_e_extenso():
    assert validar_email("dfi@creams.org.br")
    assert not validar_email("a@@b")
    assert numero_por_extenso(30) == "trinta"
    assert numero_por_extenso(45) == "quarenta e cinco"


def test_fluxo_cota_e_status():
    db.init_db()
    reg = dict(razao_social="ACME LTDA", cnpj="11.222.333/0001-81", cnpj_limpo="11222333000181",
               cnae="7112-0/00", descricao_cnae="Serviços de engenharia", email="a@b.com", email_valido=True)
    assert db.importar_empresas([reg], "Oficial", False)["inseridos"] == 1
    assert db.importar_empresas([reg], "Oficial", False)["ignorados"] == 1
    cota = db.calcular_cota_hoje()
    assert cota["meta"] == 20 and cota["restantes"] == 20
    emp = db.fila_envio()[0]
    em = mailer.preparar_email(emp, "", "", 30, False, False)
    assert "ACME LTDA" in em["assunto"] and "trinta" in em["texto"]
    db.registrar_envio_sucesso(emp["id"], em["assunto"], em["texto"], 30)
    assert db.calcular_cota_hoje()["enviados"] == 1
    assert db.registrar_investigacao(emp["id"], False, "", "teste") == db.ST_VISITA_IN_LOCO
    lote_id = db.listar_lotes()[0]["id"]
    assert db.excluir_lote(lote_id) == {"empresas": 1, "envios": 1}
    assert db.calcular_cota_hoje()["enviados"] == 0


def test_mensagem_mime():
    cfg = mailer.SMTPConfig("smtp.exemplo", 587, "dfi@creams.org.br", "x")
    em = mailer.preparar_email({"razao_social": "X", "cnpj": "1"}, "", "", 10, True, False)
    msg = mailer.construir_mensagem(cfg, "a@b.com", em["assunto"], em["html"], True)
    tipos = [p.get_content_type() for p in msg.walk()]
    assert tipos[0] == "multipart/alternative" and "text/plain" in tipos and "text/html" in tipos


def test_storage_local_e_url(tmp_path):
    from services.storage import ErroArmazenamento, LocalStorage
    st = LocalStorage(tmp_path)
    st.salvar("11222333000181/a.png", b"x")
    assert st.ler("11222333000181/a.png") == b"x"
    assert st.ler("evidencias/11222333000181/a.png") == b"x"   # registros antigos
    st.excluir_prefixo("11222333000181")
    assert st.ler("11222333000181/a.png") is None
    try:
        st.ler("../../etc/passwd")
        raise AssertionError("deveria bloquear path traversal")
    except ErroArmazenamento:
        pass
    assert db._normalizar_url("postgres://u:p@h:5432/d") == "postgresql+psycopg2://u:p@h:5432/d"
    assert db._normalizar_url("postgresql://u:p@h/d").startswith("postgresql+psycopg2://")
    assert db._normalizar_url(" postgresql+psycopg://u:p@h/d ").startswith("postgresql+psycopg2://")
    from sqlalchemy.engine import make_url
    assert make_url(db._normalizar_url("postgresql://u:p@h/d")).get_dialect().driver == "psycopg2"


def test_osint_links_regiao_e_fantasia():
    from services.osint_helper import gerar_links
    links = gerar_links("ACME OBRAS LTDA", "11222333000181", municipio="Dourados", uf="MS",
                        nome_fantasia="Acme Construções")
    insta = links["1. Redes sociais e presença comercial"][0]["url"]
    assert "Dourados" in insta and "ACME+CONSTRU" in insta
    obras = links["2. Obras, serviços e documentos"][0]["url"]
    assert "-site%3Acnpj.biz" in obras


def test_pretriagem_com_apis_simuladas(monkeypatch):
    from services import pretriagem

    class R:
        def __init__(self, dados): self.dados = dados
        def raise_for_status(self): pass
        def json(self): return self.dados

    def falso_get(url, **kw):
        if "brasilapi" in url:
            return R({"razao_social": "ACME OBRAS LTDA", "nome_fantasia": "ACME", "municipio": "DOURADOS",
                      "uf": "MS", "descricao_situacao_cadastral": "ATIVA", "cnae_fiscal": 4120400,
                      "cnae_fiscal_descricao": "Construção de edifícios",
                      "cnaes_secundarios": [{"codigo": 4321500, "descricao": "Instalação elétrica"}],
                      "qsa": [{"nome_socio": "FULANO", "qualificacao_socio": "Sócio-Administrador"}]})
        if "pncp" in url:
            return R({"items": [{"data_assinatura": "2026-03-01T00:00:00", "orgao_nome": "PREFEITURA X",
                                 "municipio_nome": "Dourados", "uf": "MS", "description": "Reforma de escola",
                                 "valor_global": 150000.5, "item_url": "/contratos/123/2026/4"}]})
        raise AssertionError(url)

    monkeypatch.setattr(pretriagem.requests, "get", falso_get)
    monkeypatch.delenv("TRANSPARENCIA_API_KEY", raising=False)
    res = pretriagem.executar("11222333000181")
    assert res["cadastro"]["municipio"] == "Dourados" and not res["erros"]
    assert res["pncp"][0]["link"] == "https://pncp.gov.br/app/contratos/123/2026/4"
    assert res["transparencia"] is None
    texto = pretriagem.texto_para_registro(res)
    assert "Reforma de escola" in texto and "R$ 150.000,50" in texto

    db.init_db()
    db.salvar_pretriagem("11222333000181", res)
    assert db.obter_pretriagem("11222333000181")["cadastro"]["uf"] == "MS"
    assert "11222333000181" in db.cnpjs_com_pretriagem()
    assert not any(k.startswith("pretriagem:") for k in db.obter_todas_config())


def test_login_usuarios():
    from services import auth
    db.init_db()
    auth.criar_usuario("Admin.Teste", "Admin Teste", "admin", "senhaForte1", provisoria=False)
    assert db.obter_usuario("admin.teste")["perfil"] == "admin"
    assert "hash" in db.obter_usuario("admin.teste") and "senhaForte1" not in str(db.obter_usuario("admin.teste"))
    u, erro = auth.autenticar("ADMIN.teste", "senhaForte1")
    assert u and not erro
    for _ in range(auth.MAX_FALHAS):
        assert auth.autenticar("admin.teste", "errada")[0] is None
    u, erro = auth.autenticar("admin.teste", "senhaForte1")
    assert u is None and "tentativas" in erro          # bloqueado após 5 erros
    assert auth.autenticar("ninguem", "x")[1] == "Usuário ou senha incorretos."
    import pytest
    with pytest.raises(ValueError):
        auth.criar_usuario("admin.teste", "Outro", "operador", "abcdef12")
    with pytest.raises(ValueError):
        auth.criar_usuario("novo", "Novo", "operador", "curta")
    assert not any(k.startswith("usuario:") for k in db.obter_todas_config())

"""Módulo 4 — Investigação de Atuação (OSINT) e encaminhamento para fiscalização in-loco."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from database import db_manager as db
from services import pretriagem
from services.osint_helper import gerar_links
from services.utils import fmt_data, fmt_data_hora
from ui import components as ui

@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def _ler_evidencia(chave: str) -> bytes | None:
    """Evita baixar a mesma evidência do Storage a cada interação."""
    return db.ler_evidencia(chave)


STATUS_INVESTIGACAO = [db.ST_PRAZO_ENCERRADO, db.ST_ATUACAO_CONFIRMADA, db.ST_VISITA_IN_LOCO]


def _moeda(v) -> str:
    return pretriagem._moeda(v)


def _pretriagem_lote(pendentes: list[dict]) -> None:
    """Consulta as fontes oficiais para as empresas com prazo encerrado que ainda não têm pré-triagem."""
    feitos = db.cnpjs_com_pretriagem()
    faltam = [e for e in pendentes if e["cnpj_limpo"] not in feitos]
    with st.expander(f"🤖 Pré-triagem em lote · {len(faltam)} empresa(s) com prazo encerrado sem consulta"):
        st.caption("Consulta apenas fontes oficiais (Receita/BrasilAPI, PNCP e, se configurado, Portal da "
                   "Transparência) e só para empresas com prazo encerrado. Não busca no Google nem em redes "
                   "sociais. O resultado fica como **pré-triagem pendente de validação** — não altera status "
                   "nem entra no dossiê até o agente conferir e inserir no registro.")
        if not faltam:
            st.success("Todas as empresas pendentes já têm pré-triagem.")
            return
        maximo = st.number_input("Quantidade por execução", 1, 100, min(20, len(faltam)), step=5)
        if st.button(f"Consultar {min(int(maximo), len(faltam))} empresa(s)", type="primary"):
            alvo = faltam[:int(maximo)]
            barra = st.progress(0.0, text="Consultando fontes oficiais...")

            def _salvar(i, cnpj, res):
                emp = alvo[i]
                db.salvar_pretriagem(emp["cnpj_limpo"], res)
                barra.progress((i + 1) / len(alvo), text=f"{i + 1}/{len(alvo)} · {emp['razao_social']}")

            pretriagem.executar_lote([e["cnpj"] for e in alvo], ao_concluir=_salvar)
            st.toast("Pré-triagem concluída.", icon="🤖")
            st.rerun()


def _bloco_pretriagem(emp: dict, chave_texto: str) -> dict | None:
    """Mostra a pré-triagem da empresa (se houver) e permite atualizar ou inserir no registro."""
    res = db.obter_pretriagem(emp["cnpj_limpo"])
    titulo = "🤖 Pré-triagem automática (fontes oficiais) · PENDENTE DE VALIDAÇÃO"
    with st.expander(titulo, expanded=True):
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        if res:
            c1.caption(f"Consultado em {fmt_data_hora(res.get('consultado_em'))}. Confira as informações "
                       "antes de usá-las: não é constatação.")
        else:
            c1.caption("Ainda não consultado. A consulta usa só APIs oficiais (Receita/BrasilAPI, PNCP"
                       " e Portal da Transparência, se configurado).")
        if c2.button("Atualizar" if res else "Consultar agora", key=f"pt_{emp['id']}", width="stretch"):
            with st.spinner("Consultando fontes oficiais..."):
                res = pretriagem.executar(emp["cnpj"])
            db.salvar_pretriagem(emp["cnpj_limpo"], res)
            st.rerun()
        if not res:
            return None

        for fonte, erro in (res.get("erros") or {}).items():
            st.warning(f"Fonte **{fonte}** indisponível nesta consulta: {erro}", icon="⚠️")
        for a in pretriagem.alertas(res):
            st.markdown(f"- 🔸 {a}")

        cad = res.get("cadastro")
        if cad:
            st.markdown(
                f"**Cadastro** ({cad['fonte']}): situação **{cad.get('situacao') or '—'}** · "
                f"**{cad.get('municipio') or '—'}/{cad.get('uf') or '—'}** · nome fantasia: "
                f"**{cad.get('nome_fantasia') or '—'}** · início: {fmt_data(cad.get('inicio_atividade'))}  \n"
                f"CNAE principal: {cad.get('cnae_principal') or '—'}")
            if cad.get("cnaes_secundarios"):
                with st.popover(f"CNAEs secundários ({len(cad['cnaes_secundarios'])})"):
                    st.markdown("\n".join(f"- {c}" for c in cad["cnaes_secundarios"]))
            if cad.get("socios"):
                st.caption("Sócios: " + "; ".join(cad["socios"]))

        for nome, chave in (("PNCP", "pncp"), ("Portal da Transparência", "transparencia")):
            itens = res.get(chave)
            if itens is None:
                if chave == "transparencia" and "transparencia" not in (res.get("erros") or {}):
                    st.caption("Portal da Transparência não consultado: configure TRANSPARENCIA_API_KEY no .env.")
                continue
            if not itens:
                st.caption(f"{nome}: nenhum contrato localizado.")
                continue
            st.markdown(f"**{nome}: {len(itens)} contrato(s)**")
            st.dataframe(
                [{"Data": fmt_data(c.get("data")), "Órgão": c.get("orgao"),
                  "Local": c.get("municipio_uf") or "", "Objeto": c.get("objeto"),
                  "Valor": _moeda(c.get("valor")), "Link": c.get("link")} for c in itens],
                hide_index=True, column_config={"Link": st.column_config.LinkColumn("Link", display_text="abrir")})

        if st.button("📋 Inserir resumo no registro de evidências", key=f"ins_{emp['id']}",
                     help="Use depois de conferir. O texto cita a fonte e a data da consulta."):
            atual = st.session_state.get(chave_texto, "")
            st.session_state[chave_texto] = (atual.rstrip() + "\n\n" if atual.strip() else "") + \
                pretriagem.texto_para_registro(res)
            st.rerun()
    return res


def render() -> None:
    ui.cabecalho("Investigação de Atuação (OSINT) e Encaminhamento In-Loco",
                 "Diligência em fontes abertas para empresas com prazo encerrado sem regularização")

    incluir_teste = st.toggle("Incluir lotes de teste", value=False)
    empresas = [e for e in db.listar_empresas(incluir_teste) if e["status"] in STATUS_INVESTIGACAO]
    pendentes = [e for e in empresas if e["status"] == db.ST_PRAZO_ENCERRADO]
    ui.linha_kpis([
        (len(pendentes), "Aguardando diligência", "alerta"),
        (sum(e["status"] == db.ST_ATUACAO_CONFIRMADA for e in empresas), "Atuação confirmada", "aviso"),
        (sum(e["status"] == db.ST_VISITA_IN_LOCO for e in empresas), "Aguardando visita in-loco", "neutro"),
    ])
    st.write("")
    if pendentes:
        _pretriagem_lote(pendentes)
    if not empresas:
        st.success("Nenhuma empresa com prazo encerrado no momento. 🎉")
        return

    mostrar = st.radio("Exibir", ["Pendentes de diligência", "Todas as investigações"], horizontal=True)
    lista = pendentes if mostrar.startswith("Pendentes") else empresas
    if not lista:
        st.info("Nenhuma empresa pendente de diligência.")
        return

    rotulos = {e["id"]: f"{e['razao_social']} · {e['cnpj']} · limite {fmt_data(e['data_limite'])} · {e['status']}"
               for e in lista}
    ids = list(rotulos)
    preferida = st.session_state.pop("empresa_investigar", None)
    indice = ids.index(preferida) if preferida in ids else 0
    empresa_id = st.selectbox("Empresa", ids, index=indice, format_func=rotulos.get)
    emp = db.obter_empresa(empresa_id)
    usuario = ui.usuario_atual()

    st.markdown(
        f"""<div class="cartao"><h3 style="margin:0">{emp['razao_social']}</h3>
        <div style="margin:6px 0 8px 0">{ui.badge_status(emp['status'])}</div>
        <b>CNPJ:</b> {emp['cnpj']} · <b>CNAE:</b> {emp['cnae'] or '—'} – {emp['descricao_cnae'] or '—'} ·
        <b>E-mail:</b> {emp['email'] or '—'}<br><b>Notificada em:</b> {fmt_data_hora(emp['data_envio'])} ·
        <b>Prazo encerrado em:</b> {fmt_data(emp['data_limite'])}</div>""",
        unsafe_allow_html=True,
    )
    if emp["status"] == db.ST_VISITA_IN_LOCO:
        st.markdown('<div class="alerta-inloco">NECESSÁRIA VISITA IN-LOCO PARA CONSTATAÇÃO DE ATUAÇÃO</div>',
                    unsafe_allow_html=True)

    chave_texto = f"evid_txt_{empresa_id}"
    if chave_texto not in st.session_state:
        st.session_state[chave_texto] = emp.get("evidencias_texto") or ""
    res = _bloco_pretriagem(emp, chave_texto)
    cad = (res or {}).get("cadastro") or {}

    col_busca, col_reg = st.columns([1, 1], gap="large")
    with col_busca:
        st.markdown("#### 🔎 Assistente de busca na internet")
        regiao = f"{cad['municipio']}/{cad.get('uf') or ''}" if cad.get("municipio") else None
        st.caption("Links pré-formatados com Razão Social, nome fantasia e CNPJ, sem sites que só repetem "
                   "dados do CNPJ. " + (f"Buscas restritas à região da sede: **{regiao}**. " if regiao else
                   "Faça a pré-triagem para restringir as buscas à cidade da sede. ") +
                   "Abra uma categoria por vez, na ordem, e registre ao lado o que for relevante.")
        links = gerar_links(emp["razao_social"], emp["cnpj"], municipio=cad.get("municipio"),
                            uf=cad.get("uf") or "MS", nome_fantasia=cad.get("nome_fantasia"))
        for categoria, links in links.items():
            with st.expander(categoria, expanded=False):
                for i in range(0, len(links), 2):
                    cols = st.columns(2)
                    for col, link in zip(cols, links[i:i + 2]):
                        col.link_button(link["rotulo"], link["url"], help=link["descricao"], width="stretch")

    with col_reg:
        st.markdown("#### 🗂️ Registro de evidências")
        with st.form(f"inv_{empresa_id}"):
            indicios = st.checkbox("Indícios de atuação localizados na internet?",
                                   value=bool(emp.get("indicios_internet")))
            texto = st.text_area("Links, nº de empenho/contrato, descrições e observações",
                                 key=chave_texto, height=220,
                                 placeholder="Ex.: Extrato de contrato nº 12/2026 – Prefeitura de ... – "
                                             "https://...\nInstagram com fotos de obras em andamento: https://...")
            arquivos = st.file_uploader("Prints / comprovantes (.png, .jpg, .pdf)",
                                        type=["png", "jpg", "jpeg", "pdf"], accept_multiple_files=True)
            enviar = st.form_submit_button("Concluir diligência e aplicar regra de decisão", type="primary")
        if enviar:
            if indicios and not (texto.strip() or arquivos or emp["arquivos"]):
                st.error("Descreva ou anexe as evidências dos indícios localizados.")
            else:
                try:
                    for arq in arquivos or []:
                        db.adicionar_evidencia(empresa_id, arq.name, arq.getvalue())
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Falha ao gravar a evidência: {exc}. A diligência não foi concluída.")
                    st.stop()
                novo = db.registrar_investigacao(empresa_id, indicios, texto.strip(), usuario)
                if novo == db.ST_VISITA_IN_LOCO:
                    st.toast("Sem indícios: encaminhada para visita in-loco.", icon="📍")
                else:
                    st.toast("Atuação confirmada registrada.", icon="⚠️")
                st.rerun()

        st.caption("Regra: com indícios → **Atuação Confirmada (Investigação / Fiscalização)**; "
                   "sem indícios → **Aguardando Visita In-Loco**.")
        if emp["arquivos"]:
            st.markdown(f"**Evidências anexadas ({len(emp['arquivos'])})**")
            for a in emp["arquivos"]:
                c1, c2 = st.columns([4, 1], vertical_alignment="center")
                c1.caption(f"📎 {a['nome_original']} · {fmt_data_hora(a['enviado_em'])}")
                try:
                    conteudo = _ler_evidencia(a["caminho"])
                except Exception as exc:  # noqa: BLE001
                    c1.error(f"Não foi possível carregar o arquivo: {exc}")
                    continue
                if conteudo is None:
                    c1.warning("Arquivo não encontrado no armazenamento.")
                    continue
                c2.download_button("Baixar", conteudo, file_name=a["nome_original"],
                                   key=f"dl_{a['id']}", width="stretch")
                if Path(a["caminho"]).suffix.lower() in (".png", ".jpg", ".jpeg"):
                    st.image(conteudo, width=320)

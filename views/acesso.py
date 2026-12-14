"""Telas de acesso: login, primeiro acesso (criar administrador), troca de senha e gestão de usuários."""
from __future__ import annotations

import streamlit as st

from database import db_manager as db
from services import auth
from services.utils import fmt_data_hora
from ui import components as ui


def usuario_logado() -> dict | None:
    return st.session_state.get("usuario")


def _acesso_local() -> bool:
    """True quando a página foi aberta no próprio servidor (http://localhost:8501).

    O Streamlit devolve ip_address = None para acessos via localhost; por isso também
    conferimos o endereço digitado no navegador (cabeçalho Host).
    """
    try:
        ip = st.context.ip_address
        host = (st.context.headers.get("Host") or "").split(":")[0].strip("[]").lower()
    except Exception:  # noqa: BLE001
        return False
    ip_local = ip in (None, "", "127.0.0.1", "::1", "::ffff:127.0.0.1")
    return ip_local and host in ("localhost", "127.0.0.1", "::1")


def _entrar(u: dict) -> None:
    st.session_state["usuario"] = u
    st.session_state["operador"] = u["nome"]
    st.rerun()


def _centro():
    _, meio, _ = st.columns([1, 1.3, 1])
    return meio


def tela_primeiro_acesso() -> None:
    ui.cabecalho("Primeiro acesso", "Crie o usuário administrador do sistema")
    with _centro():
        if not _acesso_local():
            st.warning("Ainda não há usuários cadastrados. Por segurança, o administrador só pode ser criado "
                       "**no próprio computador servidor**: abra `http://localhost:8501` no notebook do DFI.",
                       icon="🔒")
            return
        st.info("Nenhum usuário cadastrado. Crie agora o **administrador**; depois ele cadastra a equipe "
                "em **Usuários**.", icon="🛡️")
        with st.form("primeiro_admin"):
            nome = st.text_input("Nome completo")
            login = st.text_input("Login", placeholder="ex.: anderson.silva")
            s1 = st.text_input("Senha", type="password", help=f"Mínimo {auth.SENHA_MIN} caracteres, "
                               "com letras e números.")
            s2 = st.text_input("Repita a senha", type="password")
            if st.form_submit_button("Criar administrador", type="primary", width="stretch"):
                if s1 != s2:
                    st.error("As senhas não conferem.")
                else:
                    try:
                        u = auth.criar_usuario(login, nome, "admin", s1, provisoria=False)
                        _entrar(db.obter_usuario(u["login"]))
                    except ValueError as exc:
                        st.error(str(exc))


def tela_login() -> None:
    ui.cabecalho("Acesso ao sistema", "Notificações orientativas – Art. 59 · DFI/Crea-MS")
    with _centro():
        with st.form("login"):
            login = st.text_input("Login")
            senha = st.text_input("Senha", type="password")
            if st.form_submit_button("Entrar", type="primary", width="stretch"):
                u, erro = auth.autenticar(login, senha)
                if u:
                    _entrar(u)
                st.error(erro)
        st.caption("Esqueceu a senha? Peça ao administrador para redefini-la.")


def tela_trocar_senha(obrigatoria: bool = True) -> None:
    u = usuario_logado()
    if obrigatoria:
        ui.cabecalho("Troca de senha", f"Olá, {u['nome']}. Defina sua senha pessoal para continuar.")
    with (_centro() if obrigatoria else st.container()):
        with st.form("trocar_senha"):
            atual = st.text_input("Senha atual (ou provisória)", type="password")
            s1 = st.text_input("Nova senha", type="password",
                               help=f"Mínimo {auth.SENHA_MIN} caracteres, com letras e números.")
            s2 = st.text_input("Repita a nova senha", type="password")
            if st.form_submit_button("Salvar nova senha", type="primary"):
                ok, erro = auth.autenticar(u["login"], atual)
                if not ok:
                    st.error("Senha atual incorreta.")
                elif s1 != s2:
                    st.error("As novas senhas não conferem.")
                elif s1 == atual:
                    st.error("A nova senha precisa ser diferente da atual.")
                elif (msg := auth.validar_senha_nova(s1)):
                    st.error(msg)
                else:
                    db.salvar_usuario(auth.definir_senha(ok, s1, provisoria=False))
                    st.session_state["usuario"] = db.obter_usuario(u["login"])
                    st.success("Senha alterada.")
                    st.rerun()


def sair() -> None:
    for k in ("usuario", "operador"):
        st.session_state.pop(k, None)
    st.rerun()


def pagina_minha_conta() -> None:
    u = usuario_logado()
    ui.cabecalho("Minha conta", f"{u['nome']} · login {u['login']} · perfil {u['perfil']}")
    st.markdown("#### Trocar senha")
    tela_trocar_senha(obrigatoria=False)


def pagina_usuarios() -> None:
    eu = usuario_logado()
    ui.cabecalho("Usuários", "Cadastro de quem pode acessar o sistema")
    if eu.get("perfil") != "admin":
        st.error("Apenas administradores.")
        return

    senha_nova = st.session_state.pop("_senha_gerada", None)
    if senha_nova:
        st.success(f"Senha provisória de **{senha_nova[0]}**: `{senha_nova[1]}` — informe à pessoa "
                   "pessoalmente. Ela terá de trocá-la no primeiro acesso. Esta senha não será mostrada de novo.",
                   icon="🔑")

    with st.expander("➕ Novo usuário", expanded=not senha_nova):
        with st.form("novo_usuario", clear_on_submit=True):
            c1, c2, c3 = st.columns([2, 1.3, 1])
            nome = c1.text_input("Nome completo")
            login = c2.text_input("Login", placeholder="ex.: maria.souza")
            perfil = c3.selectbox("Perfil", ["operador", "admin"],
                                  help="Administrador também cadastra e gerencia usuários.")
            if st.form_submit_button("Cadastrar com senha provisória", type="primary"):
                provisoria = auth.gerar_senha_provisoria()
                try:
                    u = auth.criar_usuario(login, nome, perfil, provisoria, provisoria=True)
                    st.session_state["_senha_gerada"] = (u["login"], provisoria)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    st.markdown("#### Usuários cadastrados")
    for u in db.listar_usuarios():
        situacao = "🟢 ativo" if u.get("ativo", True) else "⚪ desativado"
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3, 1.6, 1.6, 1.4], vertical_alignment="center")
            c1.markdown(f"**{u['nome']}**  \n`{u['login']}` · {u['perfil']} · {situacao}"
                        + (" · 🔑 senha provisória" if u.get("trocar_senha") else ""))
            c1.caption(f"Último acesso: {fmt_data_hora(u.get('ultimo_acesso'))}")
            eu_mesmo = u["login"] == eu["login"]
            if c2.button("Redefinir senha", key=f"rs_{u['login']}", width="stretch"):
                provisoria = auth.gerar_senha_provisoria()
                db.salvar_usuario(auth.definir_senha(u, provisoria, provisoria=True))
                st.session_state["_senha_gerada"] = (u["login"], provisoria)
                st.rerun()
            if c3.button("Desativar" if u.get("ativo", True) else "Reativar", key=f"at_{u['login']}",
                         width="stretch", disabled=eu_mesmo):
                u["ativo"] = not u.get("ativo", True)
                db.salvar_usuario(u)
                st.rerun()
            with c4.popover("Excluir", disabled=eu_mesmo, width="stretch"):
                st.write(f"Excluir **{u['nome']}**? O histórico de ações continua registrado com o nome.")
                if st.button("Confirmar exclusão", key=f"ex_{u['login']}", type="primary"):
                    db.excluir_usuario(u["login"])
                    st.rerun()
    st.caption("Desativar bloqueia o acesso sem apagar o cadastro. Você não pode desativar nem excluir a si mesmo.")

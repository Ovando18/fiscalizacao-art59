"""
Login de usuários do sistema (sem alterar a estrutura do banco: os usuários ficam na
tabela de configurações, com chave "usuario:<login>").

- Senhas guardadas só como hash PBKDF2-SHA256 (200 mil iterações, sal individual).
- 5 tentativas erradas bloqueiam o usuário por 15 minutos.
- Senha provisória (criada ou redefinida pelo administrador) obriga a troca no 1º acesso.
- Perfis: "admin" (gerencia usuários) e "operador".
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from database import db_manager as db
from services.utils import agora_local

ITERACOES = 200_000
MAX_FALHAS = 5
BLOQUEIO_MIN = 15
SENHA_MIN = 8
LOGIN_RE = re.compile(r"^[a-z0-9._-]{3,40}$")


def _hash(senha: str, sal_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal_hex), ITERACOES).hex()


def validar_senha_nova(senha: str) -> str | None:
    """Retorna a mensagem de erro, ou None se a senha é aceitável."""
    if len(senha) < SENHA_MIN:
        return f"A senha precisa ter pelo menos {SENHA_MIN} caracteres."
    if senha.isdigit() or senha.isalpha():
        return "Use letras e números na senha."
    return None


def definir_senha(usuario: dict, senha: str, provisoria: bool) -> dict:
    sal = secrets.token_hex(16)
    usuario.update(sal=sal, hash=_hash(senha, sal), trocar_senha=provisoria, falhas=0, bloqueado_ate=None)
    return usuario


def criar_usuario(login: str, nome: str, perfil: str, senha: str, provisoria: bool = True) -> dict:
    login = login.strip().lower()
    if not LOGIN_RE.match(login):
        raise ValueError("Login inválido: use 3 a 40 letras minúsculas, números, ponto, hífen ou sublinhado.")
    if db.obter_usuario(login):
        raise ValueError(f"Já existe um usuário com o login '{login}'.")
    if not nome.strip():
        raise ValueError("Informe o nome completo.")
    erro = validar_senha_nova(senha)
    if erro:
        raise ValueError(erro)
    usuario = {"login": login, "nome": nome.strip(), "perfil": perfil if perfil in ("admin", "operador")
               else "operador", "ativo": True, "criado_em": agora_local().isoformat(timespec="seconds"),
               "ultimo_acesso": None}
    db.salvar_usuario(definir_senha(usuario, senha, provisoria))
    return usuario


def autenticar(login: str, senha: str) -> tuple[dict | None, str]:
    """Retorna (usuário, "") se OK, ou (None, mensagem de erro)."""
    login = (login or "").strip().lower()
    u = db.obter_usuario(login) if login else None
    generico = "Usuário ou senha incorretos."
    if not u:
        _hash(senha or "x", "00" * 16)   # tempo parecido com o de um usuário existente
        return None, generico
    if not u.get("ativo", True):
        return None, "Usuário desativado. Procure o administrador."
    agora = agora_local()
    if u.get("bloqueado_ate"):
        ate = datetime.fromisoformat(u["bloqueado_ate"])
        if agora < ate:
            return None, f"Muitas tentativas erradas. Tente novamente após {ate:%H:%M}."
    if not hmac.compare_digest(_hash(senha or "", u["sal"]), u["hash"]):
        u["falhas"] = int(u.get("falhas") or 0) + 1
        if u["falhas"] >= MAX_FALHAS:
            u["bloqueado_ate"] = (agora + timedelta(minutes=BLOQUEIO_MIN)).isoformat(timespec="seconds")
            u["falhas"] = 0
        db.salvar_usuario(u)
        return None, generico
    u.update(falhas=0, bloqueado_ate=None, ultimo_acesso=agora.isoformat(timespec="seconds"))
    db.salvar_usuario(u)
    return u, ""


def existe_algum_usuario() -> bool:
    return bool(db.listar_usuarios())


def gerar_senha_provisoria() -> str:
    alfabeto = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alfabeto) for _ in range(6)) + str(secrets.randbelow(90) + 10)

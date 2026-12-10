"""
Diagnóstico de SMTP (Zimbra) do sistema fiscalizacao-art59.

Uso (no terminal, dentro da pasta do sistema):
    py diagnostico_smtp.py

Testa, em ordem:  DNS -> portas 587/465/25 -> TLS/certificado -> login -> envio de teste
e aponta a causa provável da falha. Lê SMTP_HOST, SMTP_PORT, SMTP_USER e SMTP_PASSWORD
do arquivo .env (se existir); o que faltar é perguntado na hora.

Usa só a biblioteca padrão do Python: funciona mesmo sem a pasta .venv.
O resultado também é salvo em "diagnostico_smtp_resultado.txt" (sem a senha).
"""
from __future__ import annotations

import getpass
import smtplib
import socket
import ssl
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

PASTA = Path(__file__).resolve().parent
ARQ_ENV = PASTA / ".env"
ARQ_SAIDA = PASTA / "diagnostico_smtp_resultado.txt"
PORTAS = [587, 465, 25]
TIMEOUT = 10

try:  # console do Windows
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

_linhas: list[str] = []
_problemas: list[str] = []


def log(texto: str = "") -> None:
    print(texto)
    _linhas.append(texto)


def ok(texto: str) -> None:
    log(f"   [OK]     {texto}")


def falha(texto: str, causa: str | None = None) -> None:
    log(f"   [FALHA]  {texto}")
    if causa:
        log(f"            -> {causa}")
        _problemas.append(causa)


def aviso(texto: str) -> None:
    log(f"   [AVISO]  {texto}")


def titulo(texto: str) -> None:
    log()
    log(f"== {texto} " + "=" * max(0, 60 - len(texto)))


def ler_env() -> dict:
    dados: dict[str, str] = {}
    if not ARQ_ENV.exists():
        return dados
    for linha in ARQ_ENV.read_text(encoding="utf-8", errors="replace").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        dados[chave.strip()] = valor.strip().strip('"').strip("'")
    return dados


def perguntar(rotulo: str, padrao: str = "") -> str:
    sufixo = f" [{padrao}]" if padrao else ""
    resp = input(f"{rotulo}{sufixo}: ").strip()
    return resp or padrao


# --------------------------------------------------------------------------- #
# Etapas
# --------------------------------------------------------------------------- #
def etapa_dns(host: str) -> list[str]:
    titulo("1. DNS (o nome do servidor existe?)")
    try:
        ips = sorted({i[4][0] for i in socket.getaddrinfo(host, None)})
        ok(f"{host} -> {', '.join(ips)}")
        privados = [ip for ip in ips if ip.startswith(("10.", "192.168.", "172."))]
        if privados:
            aviso("IP de rede interna: o servidor só é alcançável de dentro do Crea "
                  "(explica não funcionar no Streamlit Cloud).")
        return ips
    except socket.gaierror as exc:
        falha(f"Não foi possível resolver '{host}' ({exc})",
              "Nome do servidor SMTP errado ou inexistente. Confirme o host com a TI.")
        dominio = host.split(".", 1)[-1] if host.count(".") >= 2 else host
        mx = consultar_mx(dominio)
        if mx:
            log(f"            Servidores de e-mail (MX) de {dominio}: {mx}")
        return []


def consultar_mx(dominio: str) -> str:
    try:
        saida = subprocess.run(["nslookup", "-type=mx", dominio], capture_output=True,
                               text=True, timeout=15).stdout
        nomes = [l.split("=")[-1].strip() for l in saida.splitlines()
                 if "mail exchanger" in l.lower()]
        return ", ".join(nomes)
    except Exception:  # noqa: BLE001
        return ""


def etapa_portas(host: str) -> dict[int, bool]:
    titulo("2. Portas (o firewall deixa conectar?)")
    abertas: dict[int, bool] = {}
    for porta in PORTAS:
        try:
            with socket.create_connection((host, porta), timeout=TIMEOUT):
                ok(f"Porta {porta} aberta")
                abertas[porta] = True
        except socket.timeout:
            falha(f"Porta {porta}: sem resposta em {TIMEOUT}s (bloqueada por firewall)")
            abertas[porta] = False
        except ConnectionRefusedError:
            falha(f"Porta {porta}: conexão recusada (serviço não escuta nessa porta)")
            abertas[porta] = False
        except OSError as exc:
            falha(f"Porta {porta}: {exc}")
            abertas[porta] = False
    if not any(abertas.get(p) for p in (587, 465)):
        _problemas.append("Nenhuma porta de envio (587/465) acessível desta rede. "
                          "Peça à TI para liberar, ou rode o sistema de dentro da rede do Crea.")
    return abertas


def _resumo_cert(cert: dict) -> str:
    sujeito = dict(x[0] for x in cert.get("subject", ()))
    emissor = dict(x[0] for x in cert.get("issuer", ()))
    nomes = [v for t, v in cert.get("subjectAltName", ()) if t == "DNS"]
    return (f"emitido para {sujeito.get('commonName', '?')} | por "
            f"{emissor.get('organizationName') or emissor.get('commonName', '?')} | "
            f"válido até {cert.get('notAfter', '?')} | nomes: {', '.join(nomes) or '-'}")


def _abrir(host: str, porta: int, contexto: ssl.SSLContext) -> smtplib.SMTP:
    if porta == 465:
        return smtplib.SMTP_SSL(host, porta, timeout=TIMEOUT, context=contexto)
    srv = smtplib.SMTP(host, porta, timeout=TIMEOUT)
    srv.ehlo()
    if not srv.has_extn("starttls"):
        srv.quit()
        raise smtplib.SMTPNotSupportedError("servidor não oferece STARTTLS nesta porta")
    srv.starttls(context=contexto)
    srv.ehlo()
    return srv


def etapa_tls(host: str, porta: int) -> bool:
    titulo(f"3. TLS na porta {porta} ({'SSL direto' if porta == 465 else 'STARTTLS'})")
    try:
        srv = _abrir(host, porta, ssl.create_default_context())
        try:
            ok(f"Criptografia OK ({srv.sock.version()})")
            ok("Certificado " + _resumo_cert(srv.sock.getpeercert()))
            auth = srv.esmtp_features.get("auth", "").strip()
            if auth:
                ok(f"Métodos de login aceitos: {auth}")
            else:
                aviso("Servidor não anunciou AUTH: o login pode ser recusado nesta porta.")
        finally:
            srv.quit()
        return True
    except ssl.SSLCertVerificationError as exc:
        falha(f"Certificado não confiável: {exc.verify_message}")
        # Repete sem verificar só para mostrar qual certificado o servidor apresenta
        try:
            inseguro = ssl.create_default_context()
            inseguro.check_hostname = False
            inseguro.verify_mode = ssl.CERT_NONE
            srv = _abrir(host, porta, inseguro)
            der = srv.sock.getpeercert(binary_form=True)
            srv.quit()
            log(f"            Certificado apresentado: {len(der)} bytes (detalhes abaixo, se houver)")
            cert = _decodificar_der(der)
            if cert:
                log("            " + _resumo_cert(cert))
        except Exception:  # noqa: BLE001
            pass
        if "hostname" in str(exc).lower() or "mismatch" in str(exc).lower():
            _problemas.append("O nome do certificado não confere com o host digitado. "
                              "Use no SMTP_HOST um dos 'nomes' listados no certificado.")
        else:
            _problemas.append("Certificado do Zimbra é autoassinado/interno. Peça à TI o "
                              "nome correto do servidor, ou o sistema precisa aceitar esse "
                              "certificado (ajuste no mailer.py).")
        return False
    except smtplib.SMTPNotSupportedError as exc:
        falha(str(exc), "Use a porta 465 (SSL) ou confirme com a TI a porta de envio autenticado.")
    except (socket.timeout, TimeoutError):
        falha("Tempo esgotado durante o TLS", "Firewall ou proxy interferindo na conexão.")
    except Exception as exc:  # noqa: BLE001
        falha(f"{type(exc).__name__}: {exc}", "Erro inesperado no TLS. Envie este resultado para análise.")
    return False


def _decodificar_der(der: bytes) -> dict | None:
    try:  # usa função interna do Python para ler o certificado sem bibliotecas extras
        import tempfile, os  # noqa: E401
        pem = ssl.DER_cert_to_PEM_cert(der)
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
            f.write(pem)
            nome = f.name
        try:
            return ssl._ssl._test_decode_cert(nome)  # type: ignore[attr-defined]
        finally:
            os.unlink(nome)
    except Exception:  # noqa: BLE001
        return None


def etapa_login(host: str, porta: int, usuario: str, senha: str,
                verificar_cert: bool) -> smtplib.SMTP | None:
    titulo(f"4. Login como {usuario}")
    contexto = ssl.create_default_context()
    if not verificar_cert:
        contexto.check_hostname = False
        contexto.verify_mode = ssl.CERT_NONE
        aviso("Testando SEM verificar o certificado (apenas para diagnóstico).")
    try:
        srv = _abrir(host, porta, contexto)
        srv.login(usuario, senha)
        ok("Usuário e senha aceitos")
        return srv
    except smtplib.SMTPAuthenticationError as exc:
        msg = exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else exc.smtp_error
        falha(f"Login recusado ({exc.smtp_code} {msg})",
              "Usuário ou senha incorretos, ou a conta não tem permissão de envio SMTP. "
              "No Zimbra o login é o e-mail completo (ex.: dfi@creams.org.br). "
              "Se for conta compartilhada, confirme com a TI se ela permite login direto.")
    except smtplib.SMTPNotSupportedError:
        falha("O servidor não aceita login nesta porta",
              "Tente a outra porta (587/465) ou peça à TI a porta de envio autenticado.")
    except Exception as exc:  # noqa: BLE001
        falha(f"{type(exc).__name__}: {exc}")
    return None


def etapa_envio(srv: smtplib.SMTP, usuario: str, destino: str) -> None:
    titulo(f"5. Envio de teste para {destino}")
    msg = EmailMessage()
    msg["From"] = usuario
    msg["To"] = destino
    msg["Subject"] = "Teste do diagnóstico SMTP – fiscalizacao-art59"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=usuario.split("@")[-1])
    msg.set_content("Mensagem de teste enviada pelo diagnostico_smtp.py.\n"
                    f"Data/hora: {datetime.now():%d/%m/%Y %H:%M:%S}\n")
    try:
        recusados = srv.send_message(msg)
        if recusados:
            falha(f"Destinatários recusados: {recusados}")
        else:
            ok("Servidor aceitou a mensagem. Confira a caixa de entrada (e o spam).")
    except smtplib.SMTPSenderRefused as exc:
        falha(f"Remetente recusado ({exc.smtp_code})",
              "O servidor não deixa esta conta enviar como esse endereço.")
    except smtplib.SMTPRecipientsRefused as exc:
        falha(f"Destinatário recusado: {exc.recipients}",
              "Servidor bloqueia envio para fora (relay) ou o endereço é inválido.")
    except Exception as exc:  # noqa: BLE001
        falha(f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- #
def main() -> None:
    log("DIAGNÓSTICO SMTP – fiscalizacao-art59")
    log(f"Data/hora: {datetime.now():%d/%m/%Y %H:%M:%S} | Máquina: {socket.gethostname()} | "
        f"Python {sys.version.split()[0]}")

    env = ler_env()
    log(f"Arquivo .env: {'encontrado' if env else 'não encontrado (vou perguntar os dados)'}")
    print()
    host = perguntar("Servidor SMTP", env.get("SMTP_HOST", "mail.creams.org.br"))
    usuario = perguntar("Usuário (e-mail completo)", env.get("SMTP_USER", "dfi@creams.org.br"))
    senha = env.get("SMTP_PASSWORD", "")
    if not senha:
        senha = getpass.getpass("Senha (não aparece ao digitar; Enter para pular o login): ")
    log(f"Servidor: {host} | Usuário: {usuario} | Senha: {'informada' if senha else 'não informada'}")

    ips = etapa_dns(host)
    if not ips:
        return finalizar()
    abertas = etapa_portas(host)

    # Porta preferida: a do .env, se estiver aberta; senão 587, depois 465
    preferida = int(env.get("SMTP_PORT", "587") or 587)
    ordem = [preferida] + [p for p in (587, 465) if p != preferida]
    porta = next((p for p in ordem if abertas.get(p)), None)
    if porta is None:
        return finalizar()

    cert_ok = etapa_tls(host, porta)
    if not cert_ok:
        outra = 465 if porta == 587 else 587
        if abertas.get(outra):
            log(f"   Tentando também a porta {outra}...")
            if etapa_tls(host, outra):
                porta, cert_ok = outra, True

    if not senha:
        aviso("Senha não informada: login e envio não foram testados.")
        return finalizar()

    srv = etapa_login(host, porta, usuario, senha, verificar_cert=cert_ok)
    if srv is None:
        return finalizar()

    print()
    destino = input("E-mail para receber um teste (Enter para pular): ").strip()
    try:
        if destino:
            etapa_envio(srv, usuario, destino)
        else:
            log("   Envio de teste pulado.")
    finally:
        try:
            srv.quit()
        except Exception:  # noqa: BLE001
            pass

    if not cert_ok:
        _problemas.append("Login funcionou só sem verificar o certificado: o mailer.py precisa "
                          "de ajuste para aceitar o certificado do Zimbra.")
    finalizar(porta)


def finalizar(porta: int | None = None) -> None:
    titulo("RESULTADO")
    if _problemas:
        log("Causa(s) provável(is):")
        for i, p in enumerate(dict.fromkeys(_problemas), 1):
            log(f"  {i}. {p}")
    else:
        log(f"Tudo certo{f' na porta {porta}' if porta else ''}. "
            "Use estes mesmos dados no .env / aba Servidor SMTP do sistema.")
    try:
        ARQ_SAIDA.write_text("\n".join(_linhas) + "\n", encoding="utf-8")
        print(f"\nResultado salvo em: {ARQ_SAIDA}")
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelado.")
    if sys.platform.startswith("win"):
        input("\nPressione Enter para fechar...")

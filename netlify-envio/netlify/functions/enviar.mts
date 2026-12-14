/**
 * Serviço de envio de e-mails do DFI/Crea-MS (sistema fiscalizacao-art59).
 *
 * O app (Streamlit) monta a mensagem completa (MIME, com logo e anexo) e manda para cá;
 * esta função entrega pelo SMTP do dfi@ (Unodata). A senha do SMTP fica só no Netlify.
 *
 * POST /api/enviar   Authorization: Bearer <ENVIO_TOKEN>
 *      { "to": "destino@empresa.com", "raw_base64": "<mensagem MIME em base64>" }
 * GET  /api/enviar   (mesmo token) -> testa conexão e login no SMTP, sem enviar nada.
 *
 * Proteções: token obrigatório; remetente (From) tem de ser o SMTP_USER; um destinatário
 * por chamada; limite diário (LIMITE_DIARIO, padrão 300) contado no Netlify Blobs (fuso de MS);
 * limite de 30 chamadas por minuto.
 *
 * Variáveis no Netlify (escopo Functions): SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD,
 * ENVIO_TOKEN, LIMITE_DIARIO (opcional).
 */
import type { Config } from "@netlify/functions"
import { getStore } from "@netlify/blobs"
import nodemailer from "nodemailer"

const env = (k: string, padrao = "") => (Netlify.env.get(k) ?? padrao).trim()
const json = (dados: unknown, status = 200) => Response.json(dados, { status })
const EMAIL_RE = /^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$/

function tokenValido(req: Request): boolean {
  const esperado = env("ENVIO_TOKEN")
  const recebido = (req.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim()
  if (esperado.length < 24 || recebido.length !== esperado.length) return false
  let dif = 0
  for (let i = 0; i < esperado.length; i++) dif |= esperado.charCodeAt(i) ^ recebido.charCodeAt(i)
  return dif === 0
}

function transporte() {
  const porta = Number(env("SMTP_PORT", "587"))
  return nodemailer.createTransport({
    host: env("SMTP_HOST", "cloud16.unodata.com.br"),
    port: porta,
    secure: porta === 465,
    requireTLS: porta !== 465,
    auth: { user: env("SMTP_USER"), pass: env("SMTP_PASSWORD") },
    connectionTimeout: 15000,
    greetingTimeout: 15000,
    socketTimeout: 40000,
  })
}

const hojeMS = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "America/Campo_Grande" }).format(new Date())

/** Lê o cabeçalho From da mensagem MIME (só a parte de cabeçalhos). */
function cabecalhoFrom(bruto: Buffer): string {
  const fim = bruto.indexOf("\r\n\r\n") >= 0 ? bruto.indexOf("\r\n\r\n") : bruto.indexOf("\n\n")
  const cab = bruto.subarray(0, fim > 0 ? fim : Math.min(bruto.length, 20000)).toString("utf8")
  const m = cab.replace(/\r?\n[ \t]+/g, " ").match(/^from:\s*(.+)$/im)
  return m ? m[1] : ""
}

export default async (req: Request) => {
  if (!tokenValido(req)) return json({ ok: false, erro: "não autorizado" }, 401)
  const usuario = env("SMTP_USER")
  if (!usuario || !env("SMTP_PASSWORD")) {
    return json({ ok: false, erro: "SMTP_USER/SMTP_PASSWORD não configurados no Netlify" }, 500)
  }

  if (req.method === "GET") {
    try {
      await transporte().verify()
      return json({ ok: true, servidor: env("SMTP_HOST", "cloud16.unodata.com.br"), usuario })
    } catch (e: any) {
      return json({ ok: false, erro: String(e?.message ?? e) }, 502)
    }
  }

  let d: any
  try {
    d = await req.json()
  } catch {
    return json({ ok: false, erro: "JSON inválido" }, 400)
  }
  const to = String(d?.to ?? "").trim()
  if (!EMAIL_RE.test(to)) return json({ ok: false, erro: "destinatário inválido" }, 400)
  const bruto = Buffer.from(String(d?.raw_base64 ?? ""), "base64")
  if (bruto.length < 50) return json({ ok: false, erro: "mensagem vazia" }, 400)
  if (!cabecalhoFrom(bruto).toLowerCase().includes(usuario.toLowerCase())) {
    return json({ ok: false, erro: `o remetente da mensagem precisa ser ${usuario}` }, 400)
  }

  const limite = Number(env("LIMITE_DIARIO", "300"))
  const store = getStore("contagem-envios")
  const chave = hojeMS()
  const usados = Number((await store.get(chave)) ?? 0)
  if (usados >= limite) return json({ ok: false, erro: `limite diário de ${limite} envios atingido` }, 429)

  try {
    const info = await transporte().sendMail({ envelope: { from: usuario, to: [to] }, raw: bruto })
    await store.set(chave, String(usados + 1))
    return json({ ok: true, message_id: info.messageId, aceitos: info.accepted, recusados: info.rejected,
                  enviados_hoje: usados + 1 })
  } catch (e: any) {
    return json({ ok: false, erro: String(e?.message ?? e), codigo: e?.responseCode ?? null }, 502)
  }
}

export const config: Config = {
  path: "/api/enviar",
  method: ["GET", "POST"],
  rateLimit: { windowLimit: 30, windowSize: 60, aggregateBy: ["ip", "domain"] },
}

#!/usr/bin/env python3
"""Manda os cortes do TikTok para o Buffer (API GraphQL), so com biblioteca padrao.

Uso:
  python3 buffer_tiktok.py --listar            organizacao e canais (sem dados sensiveis)
  python3 buffer_tiktok.py --rascunho corte1   cria UM rascunho no canal TikTok (nao agenda, nao publica)
  python3 buffer_tiktok.py --apagar <id>       apaga um post/rascunho do Buffer pelo id
  python3 buffer_tiktok.py --agendar           cria os posts de tiktok.json com horario (DESLIGADO por padrao)

A chave vem da variavel de ambiente BUFFER_API_KEY (no Windows, se nao estiver no
processo, le a variavel do usuario). Nunca e impressa nem gravada.

Agendar so funciona com "agendar_liberado": true no tiktok.json, que so se liga
depois do ok do dono nas datas. Cada post agendado fica em tiktok-agendados.json
e nunca e criado duas vezes.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
API = "https://api.buffer.com"
UPLOAD_URL = "https://uploads.buffer.com/uploads/url"
PAGES = "https://andrejr10-stack.github.io/profitanalyzers-publicar/"
CONFIG = os.path.join(AQUI, "tiktok.json")
REGISTRO = os.path.join(AQUI, "tiktok-agendados.json")
UA = "profitanalyzers-publicar/1.0"


def chave():
    k = os.environ.get("BUFFER_API_KEY", "").strip()
    if not k and os.name == "nt":
        k = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Environment]::GetEnvironmentVariable('BUFFER_API_KEY','User')"],
            capture_output=True, text=True).stdout.strip()
    if not k:
        sys.exit("Falta a variavel BUFFER_API_KEY.")
    return k


def _post(url, corpo, extra=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + chave(), "User-Agent": UA}
    h.update(extra or {})
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        corpo = e.read().decode(errors="replace")[:800]
        sys.exit(f"Erro HTTP {e.code} em {url}: {corpo}")


def gql(query, variaveis=None):
    _, res = _post(API, {"query": query, "variables": variaveis or {}})
    if res.get("errors"):
        sys.exit("Erro da API: " + json.dumps(res["errors"], ensure_ascii=False)[:800])
    return res["data"]


def organizacoes():
    return gql("{ account { organizations { id name channelCount limits { scheduledPosts } } } }")["account"]["organizations"]


def canais(org_id):
    return gql("""query($o: OrganizationId!) { channels(input: {organizationId: $o}) {
        id name displayName service type isDisconnected isLocked isQueuePaused timezone } }""",
               {"o": org_id})["channels"]


def canal_tiktok():
    for o in organizacoes():
        for c in canais(o["id"]):
            if c["service"] == "tiktok" and not c["isDisconnected"] and not c["isLocked"]:
                return o["id"], c
    sys.exit("Nenhum canal TikTok ativo no Buffer.")


def subir_video(org_id, arquivo):
    """Manda o Buffer baixar o video do GitHub Pages e espera ficar pronto."""
    url = PAGES + arquivo
    status, a = _post(UPLOAD_URL, {"url": url, "metadata": {"name": os.path.basename(arquivo), "organizationId": org_id}},
                      {"Prefer": "wait=60"})
    aid = a.get("id")
    if not aid:
        sys.exit(f"Upload sem id (HTTP {status}): {json.dumps(a)[:500]}")
    espera = 5
    while a.get("status") == "processing":
        time.sleep(espera)
        espera = min(espera * 2, 60)
        d = gql("""query($o: OrganizationId!, $i: [AssetId!]!) { assets(input: {organizationId: $o, ids: $i}) {
                    edges { node { id status } } } }""", {"o": org_id, "i": [aid]})
        nos = [e["node"] for e in d["assets"]["edges"]]
        a = nos[0] if nos else {"status": "processing"}
    if a.get("status") != "ready":
        sys.exit(f"Video nao ficou pronto no Buffer: {a.get('status')}")
    return aid


CRIAR = """mutation($i: CreatePostInput!) { createPost(input: $i) {
  ... on PostActionSuccess { post { id status dueAt shareMode } }
  ... on MutationError { message } } }"""


def montar_input(canal_id, post, asset_id):
    i = {
        "channelId": canal_id,
        "text": post["legenda"],
        "schedulingType": "automatic",
        "assets": [{"video": {"id": asset_id}}],
        "metadata": {"tiktok": {"isAiGenerated": bool(post.get("ia", True))}},
    }
    if post.get("capa_ms") is not None:
        i["assets"][0]["video"]["metadata"] = {"thumbnailOffset": int(post["capa_ms"])}
    return i


def ler_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def ler_registro():
    if not os.path.exists(REGISTRO):
        return {}
    with open(REGISTRO, encoding="utf-8") as f:
        return json.load(f)


def gravar_registro(reg):
    with open(REGISTRO, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)
        f.write("\n")


def cmd_listar():
    for o in organizacoes():
        print(f"Organizacao: {o['name']} | id {o['id']} | canais {o['channelCount']} | limite agendados {o['limits']['scheduledPosts']}")
        for c in canais(o["id"]):
            estado = "desconectado" if c["isDisconnected"] else ("bloqueado" if c["isLocked"] else "ok")
            fila = " | fila pausada" if c["isQueuePaused"] else ""
            print(f"  - {c['service']}: {c['displayName'] or c['name']} ({c['type']}) | id {c['id']} | {estado}{fila} | fuso {c['timezone']}")


def achar_post(cfg, nome):
    for p in cfg["posts"]:
        if p["id"] == nome:
            return p
    for p in cfg.get("reserva", []):
        if p["id"] == nome:
            return p
    sys.exit(f"Corte '{nome}' nao esta no tiktok.json.")


def cmd_rascunho(nome):
    cfg = ler_config()
    post = achar_post(cfg, nome)
    org_id, canal = canal_tiktok()
    aid = subir_video(org_id, post["arquivo"])
    i = montar_input(canal["id"], post, aid)
    i.update({"mode": "addToQueue", "saveToDraft": True})
    r = gql(CRIAR, {"i": i})["createPost"]
    if "post" not in r:
        sys.exit("Buffer recusou o rascunho: " + r.get("message", "?"))
    p = r["post"]
    if p["status"] != "draft":
        print(f"ATENCAO: o post voltou com status {p['status']}, nao 'draft'. Apague agora: --apagar {p['id']}")
        sys.exit(2)
    print(f"Rascunho criado no TikTok ({canal['displayName'] or canal['name']}): id {p['id']} | status {p['status']} | horario {p['dueAt']}")


def cmd_apagar(pid):
    r = gql("""mutation($i: DeletePostInput!) { deletePost(input: $i) {
        ... on DeletePostSuccess { id } ... on MutationError { message } } }""", {"i": {"id": pid}})["deletePost"]
    print("Apagado: " + r["id"] if "id" in r else "Nao apagou: " + r.get("message", "?"))


def cmd_agendar():
    cfg = ler_config()
    if cfg.get("agendar_liberado") is not True:
        sys.exit("Agendar esta DESLIGADO. So liga com o ok do dono nas datas (\"agendar_liberado\": true no tiktok.json).")
    agora = dt.datetime.now(dt.timezone.utc)
    reg = ler_registro()
    # confere tudo antes de criar qualquer coisa
    for p in cfg["posts"]:
        quando = dt.datetime.fromisoformat(p["quando"])
        if quando.tzinfo is None:
            sys.exit(f"{p['id']}: horario sem fuso ({p['quando']}).")
        if p["id"] not in reg and quando <= agora + dt.timedelta(minutes=20):
            sys.exit(f"{p['id']}: horario no passado ou perto demais ({p['quando']}). Nada foi agendado.")
    org_id, canal = canal_tiktok()
    for p in cfg["posts"]:
        if p["id"] in reg:
            print(f"{p['id']}: ja agendado antes (id {reg[p['id']]['buffer_id']}), pulando.")
            continue
        quando = dt.datetime.fromisoformat(p["quando"]).astimezone(dt.timezone.utc)
        aid = subir_video(org_id, p["arquivo"])
        i = montar_input(canal["id"], p, aid)
        i.update({"mode": "customScheduled", "dueAt": quando.strftime("%Y-%m-%dT%H:%M:%S.000Z")})
        r = gql(CRIAR, {"i": i})["createPost"]
        if "post" not in r:
            sys.exit(f"{p['id']}: Buffer recusou: {r.get('message', '?')}")
        reg[p["id"]] = {"buffer_id": r["post"]["id"], "quando": p["quando"], "status": r["post"]["status"],
                        "criado": agora.isoformat(timespec="seconds")}
        gravar_registro(reg)  # grava a cada post, para nunca duplicar se cair no meio
        print(f"{p['id']}: agendado para {p['quando']} | id {r['post']['id']} | status {r['post']['status']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--listar", action="store_true")
    g.add_argument("--rascunho", metavar="CORTE")
    g.add_argument("--apagar", metavar="ID")
    g.add_argument("--agendar", action="store_true")
    a = ap.parse_args()
    if a.listar:
        cmd_listar()
    elif a.rascunho:
        cmd_rascunho(a.rascunho)
    elif a.apagar:
        cmd_apagar(a.apagar)
    else:
        cmd_agendar()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Agenda o mesmo video no TikTok e no YouTube Shorts pelo Buffer (API GraphQL).

Usa as funcoes do buffer_tiktok.py (chave, upload, criar post), que continua
funcionando sozinho para o TikTok. So biblioteca padrao.

Uso:
  python buffer_agendar.py --listar                 organizacao, canais e quantos posts estao agendados
  python buffer_agendar.py --simular [ID]           mostra o que mandaria, por rede, SEM chamar a criacao de post
  python buffer_agendar.py --rascunho ID --rede R   cria UM rascunho (R = tiktok ou youtube); nao agenda, nao publica
  python buffer_agendar.py --apagar ID_BUFFER       apaga um post ou rascunho do Buffer
  python buffer_agendar.py --agendar                agenda os posts de agenda.json (so com "agendar_liberado": true)

Config: agenda.json. Cada post:
  id, quando (ISO com fuso), arquivo (caminho na GitHub Pages), redes ["tiktok","youtube"],
  legenda (texto do TikTok e descricao do YouTube), titulo (YouTube, ate 100 caracteres),
  ia (true/false), capa_ms (opcional: quadro da capa em ms),
  youtube (opcional, sobrepoe o padrao): categoria, privacidade, para_criancas.
  legenda_youtube (opcional): descricao propria do YouTube.

Padrao do YouTube: Short, categoria 27 (Education), publico, nao e para criancas,
avisa inscritos, divulga IA conforme "ia".

Antes de agendar, confere o limite de posts agendados da organizacao (plano gratis:
10 no total). Se o que ja esta agendado + o que vai entrar passar do limite, nao
agenda nada e avisa. Rascunho nao conta no limite (documentacao da API).

Registro: agendados.json, chave "<id>|<rede>". Para o TikTok tambem respeita o
tiktok-agendados.json antigo, para nunca duplicar.
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.request

import buffer_tiktok as bt

AQUI = bt.AQUI
CONFIG = os.path.join(AQUI, "agenda.json")
REGISTRO = os.path.join(AQUI, "agendados.json")
REDES = ("tiktok", "youtube")
YT_PADRAO = {"categoria": "27", "privacidade": "public", "para_criancas": False}
YT_CATEGORIAS = {"22": "People & Blogs", "26": "Howto & Style", "27": "Education", "28": "Science & Technology"}
TITULO_MAX = 100
# limites dos campos de texto (YouTube: descricao 5000; TikTok: legenda 2200)
TEXTO_MAX = {"tiktok": 2200, "youtube": 5000}


# ---------- leitura ----------

def ler_json(caminho, padrao):
    if not os.path.exists(caminho):
        return padrao
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def gravar_registro(reg):
    with open(REGISTRO, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ja_agendado(post_id, rede, reg, reg_tiktok):
    if f"{post_id}|{rede}" in reg:
        return reg[f"{post_id}|{rede}"]["buffer_id"]
    if rede == "tiktok" and post_id in reg_tiktok:
        return reg_tiktok[post_id]["buffer_id"]
    return None


# ---------- canais ----------

def canais_por_rede():
    """{rede: (org_id, canal)} so com canais ativos, e o limite da organizacao."""
    achados, limite, org_id = {}, None, None
    for o in bt.organizacoes():
        for c in bt.canais(o["id"]):
            if c["service"] in REDES and not c["isDisconnected"] and not c["isLocked"]:
                achados.setdefault(c["service"], (o["id"], c))
                org_id = o["id"]
                limite = o["limits"]["scheduledPosts"]
    return achados, org_id, limite


AVISO_ESTIMADO = ("  (estimado pelos registros locais: a chave do Buffer nao tem a permissao posts:read; "
                  "post criado a mao no Buffer nao entra na conta. Confira a fila no Buffer antes de agendar.)")


def contar_agendados_local():
    """Posts dos registros locais com horario no futuro (= ainda na fila do Buffer)."""
    agora = dt.datetime.now(dt.timezone.utc)
    total = 0
    for reg in (ler_json(REGISTRO, {}), ler_json(bt.REGISTRO, {})):
        for v in reg.values():
            try:
                if dt.datetime.fromisoformat(v["quando"]) > agora:
                    total += 1
            except (KeyError, ValueError, TypeError):
                pass
    return total


def contar_agendados(org_id):
    """(total, exato). Pela API (status scheduled, todas as redes); sem a permissao, pelos registros locais."""
    total, depois = 0, None
    while True:
        _, res = bt._post(bt.API, {"query": """query($i: PostsInput!, $a: String) { posts(input: $i, first: 100, after: $a) {
            edges { node { id } } pageInfo { hasNextPage endCursor } } }""",
                                   "variables": {"i": {"organizationId": org_id, "filter": {"status": ["scheduled"]}},
                                                 "a": depois}})
        if res.get("errors"):
            if any((e.get("extensions") or {}).get("code") == "INSUFFICIENT_SCOPE" for e in res["errors"]):
                return contar_agendados_local(), False
            sys.exit("Erro da API: " + json.dumps(res["errors"], ensure_ascii=False)[:800])
        d = res["data"]["posts"]
        total += len(d["edges"])
        if not d["pageInfo"]["hasNextPage"]:
            return total, True
        depois = d["pageInfo"]["endCursor"]


# ---------- montar o post ----------

def conferir(post):
    """Lista de problemas do post (vazia = ok)."""
    erros = []
    redes = post.get("redes") or []
    if not redes:
        erros.append("sem 'redes'")
    for r in redes:
        if r not in REDES:
            erros.append(f"rede desconhecida: {r}")
    if not post.get("arquivo"):
        erros.append("sem 'arquivo'")
    if "youtube" in redes:
        t = (post.get("titulo") or "").strip()
        if not t:
            erros.append("YouTube pede 'titulo'")
        elif len(t) > TITULO_MAX:
            erros.append(f"titulo com {len(t)} caracteres (maximo {TITULO_MAX})")
        if "<" in t or ">" in t:
            erros.append("titulo do YouTube nao aceita < ou >")
        yt = {**YT_PADRAO, **(post.get("youtube") or {})}
        if yt["privacidade"] not in ("public", "unlisted", "private"):
            erros.append(f"privacidade invalida: {yt['privacidade']}")
    for r in redes:
        texto = texto_da_rede(post, r)
        if r in TEXTO_MAX and len(texto) > TEXTO_MAX[r]:
            erros.append(f"texto do {r} com {len(texto)} caracteres (maximo {TEXTO_MAX[r]})")
    return erros


def texto_da_rede(post, rede):
    if rede == "youtube" and post.get("legenda_youtube"):
        return post["legenda_youtube"]
    return post.get("legenda", "")


def montar(rede, canal_id, post, asset_id):
    if rede == "tiktok":
        return bt.montar_input(canal_id, post, asset_id)
    yt = {**YT_PADRAO, **(post.get("youtube") or {})}
    i = {
        "channelId": canal_id,
        "text": texto_da_rede(post, "youtube"),
        "schedulingType": "automatic",
        "assets": [{"video": {"id": asset_id}}],
        "metadata": {"youtube": {
            "title": post["titulo"].strip(),
            "type": "short",
            "categoryId": str(yt["categoria"]),
            "privacy": yt["privacidade"],
            "madeForKids": bool(yt["para_criancas"]),
            "notifySubscribers": True,
            "isAiGenerated": bool(post.get("ia", True)),
        }},
    }
    if post.get("capa_ms") is not None:
        i["assets"][0]["video"]["metadata"] = {"thumbnailOffset": int(post["capa_ms"])}
    return i


def url_existe(arquivo):
    req = urllib.request.Request(bt.PAGES + arquivo, method="HEAD", headers={"User-Agent": bt.UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def achar(cfg, pid):
    for p in cfg.get("posts", []) + cfg.get("reserva", []):
        if p["id"] == pid:
            return p
    sys.exit(f"Post '{pid}' nao esta no agenda.json.")


# ---------- comandos ----------

def cmd_listar():
    bt.cmd_listar()
    _, org_id, limite = canais_por_rede()
    if org_id:
        n, exato = contar_agendados(org_id)
        print(f"Agendados agora na organizacao: {n} de {limite}" + ("" if exato else "\n" + AVISO_ESTIMADO))


def cmd_simular(pid):
    cfg = ler_json(CONFIG, {"posts": []})
    posts = [achar(cfg, pid)] if pid else cfg.get("posts", [])
    canais, org_id, limite = canais_por_rede()
    reg, reg_tt = ler_json(REGISTRO, {}), ler_json(bt.REGISTRO, {})
    novos = 0
    print("SIMULACAO: nada e enviado ao Buffer.\n")
    for p in posts:
        print(f"== {p['id']} | quando {p.get('quando') or '(sem horario)'} | arquivo {p.get('arquivo')}")
        erros = conferir(p)
        na_pages = url_existe(p["arquivo"]) if p.get("arquivo") else False
        print(f"   midia na GitHub Pages: {'sim' if na_pages else 'NAO (precisa subir antes de agendar)'}")
        for r in p.get("redes") or []:
            if r not in canais:
                erros.append(f"canal {r} nao esta conectado no Buffer")
                continue
            ant = ja_agendado(p["id"], r, reg, reg_tt)
            if ant:
                print(f"   [{r}] ja agendado antes (id {ant}), seria pulado")
                continue
            novos += 1
            corpo = montar(r, canais[r][1]["id"], p, "<id do video depois do upload>")
            if p.get("quando"):
                q = dt.datetime.fromisoformat(p["quando"]).astimezone(dt.timezone.utc)
                corpo.update({"mode": "customScheduled", "dueAt": q.strftime("%Y-%m-%dT%H:%M:%S.000Z")})
            nome = canais[r][1]["displayName"] or canais[r][1]["name"]
            print(f"   [{r}] canal {nome}:")
            print("   " + json.dumps(corpo, ensure_ascii=False, indent=2).replace("\n", "\n   "))
        for e in erros:
            print(f"   PROBLEMA: {e}")
        print()
    if org_id:
        atuais, exato = contar_agendados(org_id)
        print(f"Limite: {atuais} agendados agora + {novos} novos = {atuais + novos} de {limite}"
              + ("  << PASSA DO LIMITE: o --agendar recusaria" if atuais + novos > limite else "")
              + ("" if exato else "\n" + AVISO_ESTIMADO))


def cmd_rascunho(pid, rede):
    cfg = ler_json(CONFIG, {"posts": []})
    p = achar(cfg, pid)
    if rede not in (p.get("redes") or []):
        sys.exit(f"{pid} nao tem a rede {rede} em 'redes'.")
    erros = conferir(p)
    if erros:
        sys.exit("Nao criei: " + "; ".join(erros))
    canais, _, _ = canais_por_rede()
    if rede not in canais:
        sys.exit(f"Canal {rede} nao esta conectado no Buffer.")
    org_id, canal = canais[rede]
    aid = bt.subir_video(org_id, p["arquivo"])
    i = montar(rede, canal["id"], p, aid)
    i.update({"mode": "addToQueue", "saveToDraft": True})
    r = bt.gql(bt.CRIAR, {"i": i})["createPost"]
    if "post" not in r:
        sys.exit(f"Buffer recusou o rascunho ({rede}): " + r.get("message", "?"))
    post = r["post"]
    if post["status"] != "draft":
        print(f"ATENCAO: voltou com status {post['status']}, nao 'draft'. Apague agora: --apagar {post['id']}")
        sys.exit(2)
    print(f"Rascunho criado no {rede} ({canal['displayName'] or canal['name']}): id {post['id']} | status {post['status']}")


def cmd_agendar():
    cfg = ler_json(CONFIG, {"posts": []})
    if cfg.get("agendar_liberado") is not True:
        sys.exit("Agendar esta DESLIGADO. So liga com o ok do dono no lote (\"agendar_liberado\": true no agenda.json).")
    agora = dt.datetime.now(dt.timezone.utc)
    reg, reg_tt = ler_json(REGISTRO, {}), ler_json(bt.REGISTRO, {})
    canais, org_id, limite = canais_por_rede()
    # 1) confere tudo antes de criar qualquer coisa
    fila = []
    for p in cfg["posts"]:
        erros = conferir(p)
        q = dt.datetime.fromisoformat(p["quando"]) if p.get("quando") else None
        if q is None:
            erros.append("sem horario")
        elif q.tzinfo is None:
            erros.append(f"horario sem fuso ({p['quando']})")
            q = None
        for r in p.get("redes") or []:
            if ja_agendado(p["id"], r, reg, reg_tt):
                continue
            if r not in canais:
                erros.append(f"canal {r} nao conectado")
            elif q is None:
                pass
            elif q <= agora + dt.timedelta(minutes=20):
                erros.append(f"horario no passado ou perto demais ({p['quando']})")
            else:
                fila.append((p, r))
        if erros:
            sys.exit(f"{p['id']}: " + "; ".join(erros) + ". Nada foi agendado.")
    if not fila:
        print("Nada novo para agendar.")
        return
    for p, _ in fila:
        if not url_existe(p["arquivo"]):
            sys.exit(f"{p['id']}: {p['arquivo']} nao esta na GitHub Pages. Nada foi agendado.")
    atuais, exato = contar_agendados(org_id)
    if not exato:
        print(AVISO_ESTIMADO.strip())
    if atuais + len(fila) > limite:
        sys.exit(f"Limite do Buffer: {atuais} agendados + {len(fila)} novos = {atuais + len(fila)}, "
                 f"mas o plano deixa {limite}. Nada foi agendado. Agende menos de uma vez "
                 f"(espere alguns sairem) ou mude o plano.")
    # 2) cria
    videos = {}
    for p, r in fila:
        org, canal = canais[r]
        if p["arquivo"] not in videos:
            videos[p["arquivo"]] = bt.subir_video(org, p["arquivo"])
        i = montar(r, canal["id"], p, videos[p["arquivo"]])
        q = dt.datetime.fromisoformat(p["quando"]).astimezone(dt.timezone.utc)
        i.update({"mode": "customScheduled", "dueAt": q.strftime("%Y-%m-%dT%H:%M:%S.000Z")})
        res = bt.gql(bt.CRIAR, {"i": i})["createPost"]
        if "post" not in res:
            sys.exit(f"{p['id']} [{r}]: Buffer recusou: {res.get('message', '?')}")
        reg[f"{p['id']}|{r}"] = {"buffer_id": res["post"]["id"], "quando": p["quando"], "status": res["post"]["status"],
                                 "criado": agora.isoformat(timespec="seconds")}
        gravar_registro(reg)  # grava a cada post, para nunca duplicar se cair no meio
        print(f"{p['id']} [{r}]: agendado para {p['quando']} | id {res['post']['id']} | status {res['post']['status']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--listar", action="store_true")
    g.add_argument("--simular", nargs="?", const="", metavar="ID")
    g.add_argument("--rascunho", metavar="ID")
    g.add_argument("--apagar", metavar="ID_BUFFER")
    g.add_argument("--agendar", action="store_true")
    ap.add_argument("--rede", choices=REDES)
    a = ap.parse_args()
    if a.listar:
        cmd_listar()
    elif a.simular is not None:
        cmd_simular(a.simular or None)
    elif a.rascunho:
        if not a.rede:
            sys.exit("Diga a rede: --rede tiktok ou --rede youtube")
        cmd_rascunho(a.rascunho, a.rede)
    elif a.apagar:
        bt.cmd_apagar(a.apagar)
    else:
        cmd_agendar()


if __name__ == "__main__":
    main()

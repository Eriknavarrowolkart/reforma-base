"""Vigia da base legal da Reforma Tributária (Código Fonte).

Roda todo dia no GitHub Actions (ver vigia.yml). Não altera a base publicada sozinho:
detecta a mudança, registra o alerta no manifesto e prepara uma proposta para revisão humana.

Comandos:
  python vigia.py verificar   # coleta as fontes, compara com a base e registra alertas
  python vigia.py aprovar --revisor "Nome"   # aplica a proposta revisada à base publicada

Estrutura do repositório da base (publicado no GitHub):
  base/manifest.json   versão, datas, sha256 de cada arquivo, alertas pendentes
  base/lc214.json      artigos da LC 214/2025 (texto compilado do Planalto), um por chave
  proposta/lc214.json  texto novo aguardando revisão (só existe quando há mudança)
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent.parent
BASE = RAIZ / "base"
PROPOSTA = RAIZ / "proposta"
URL_LC214 = "https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp214.htm"
REPO_CALCULADORA = "https://github.com/ReceitaFederal/calculadora-rtc-regime-regular.git"


def agora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9",
}


def baixar(url: str, tentativas: int = 4) -> str:
    import time
    ultimo = None
    for i in range(tentativas):
        try:
            with urlopen(Request(url, headers=CABECALHOS), timeout=120) as r:
                bruto = r.read()
            break
        except Exception as e:  # o Planalto às vezes derruba a conexão; tenta de novo com espera
            ultimo = e
            time.sleep(15 * (i + 1))
    else:
        raise RuntimeError(f"{ultimo} (após {tentativas} tentativas)")
    for cod in ("utf-8", "windows-1252", "latin-1"):
        try:
            return bruto.decode(cod)
        except UnicodeDecodeError:
            continue
    return bruto.decode("latin-1", errors="replace")


def html_para_texto(pagina: str) -> str:
    """Converte a página compilada do Planalto em texto, descartando o texto revogado (riscado)."""
    p = re.sub(r"\s+", " ", pagina)  # quebras de linha do código-fonte não são quebras de parágrafo
    p = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", p)
    p = re.sub(r"(?is)<(strike|s|del)\b[^>]*>.*?</\1>", " ", p)  # redação revogada
    # redação revogada marcada por estilo (text-decoration: line-through), em qualquer tag
    for _ in range(3):
        p = re.sub(r"(?is)<(\w+)\b[^>]*line-through[^>]*>(?:(?!<\1\b).)*?</\1>", " ", p)
    p = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", p)
    p = re.sub(r"(?s)<[^>]+>", " ", p)
    p = html.unescape(p).replace("\xa0", " ")
    linhas = [re.sub(r"[ \t]+", " ", l).strip() for l in p.splitlines()]
    return "\n".join(l for l in linhas if l)


RE_ART = re.compile(r"^Art\s*\.\s*(\d+)\s*(?:º|°|o)?(?:\s*-\s*([A-Z]))?\s*\.?\s", re.M)
RE_CABECALHO = re.compile(r"\n(?:LIVRO|TÍTULO|CAPÍTULO|Seção|Subseção|ANEXO)\b")


def separar_artigos(texto: str) -> dict[str, str]:
    """Quebra o texto da lei em artigos. Chave: "127", "138-A" etc.

    Em caso de chave repetida (artigos de outras leis transcritos no fim da LC, que alteram
    leis esparsas), mantém a primeira ocorrência, que é a da própria LC.
    """
    marcas = list(RE_ART.finditer(texto))
    artigos: dict[str, str] = {}
    for i, m in enumerate(marcas):
        chave = m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        corpo = texto[m.start():fim]
        fim_lei = re.search(r"\nBrasília, \d", corpo)  # assinaturas e nota de rodapé do último artigo
        if fim_lei:
            corpo = corpo[:fim_lei.start()]
        cab = RE_CABECALHO.search(corpo)  # título/capítulo/seção seguinte não faz parte do artigo
        if cab:
            corpo = corpo[:cab.start()]
        corpo = re.sub(r"^Art\s*\.\s*", "Art. ", corpo.strip())
        if chave not in artigos:
            artigos[chave] = corpo
    return artigos


def ler_json(caminho: Path, padrao):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else padrao


def gravar_json(caminho: Path, dados) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def commit_calculadora() -> str | None:
    try:
        saida = subprocess.run(["git", "ls-remote", REPO_CALCULADORA, "HEAD"],
                               capture_output=True, text=True, timeout=60).stdout
        return saida.split()[0] if saida else None
    except Exception:
        return None


def verificar(html_local: str | None = None) -> int:
    manifesto = ler_json(BASE / "manifest.json", {})
    publicada = ler_json(BASE / "lc214.json", {"artigos": {}})["artigos"]
    pendentes = {p["artigo"]: p for p in manifesto.get("pendentes", [])}
    novos_alertas: list[str] = []

    # 1) LC 214 compilada (Planalto)
    try:
        pagina = Path(html_local).read_text(encoding="utf-8") if html_local else baixar(URL_LC214)
        coletados = separar_artigos(html_para_texto(pagina))
        if len(coletados) < 400:
            raise ValueError(f"só {len(coletados)} artigos lidos; página fora do padrão")
        alterados = sorted(
            (k for k in set(coletados) | set(publicada) if coletados.get(k) != publicada.get(k)),
            key=lambda k: (int(re.match(r"\d+", k).group()), k),
        )
        if alterados:
            gravar_json(PROPOSTA / "lc214.json", {"fonte": URL_LC214, "coletado_em": agora(), "artigos": coletados})
            for k in alterados:
                if k not in pendentes:
                    motivo = ("artigo novo" if k not in publicada else
                              "artigo revogado ou não localizado" if k not in coletados else "texto alterado")
                    pendentes[k] = {"artigo": k, "detectado_em": agora(), "motivo": motivo}
                    novos_alertas.append(f"Art. {k}: {motivo}")
        manifesto["lc214_ultima_coleta_ok"] = agora()
    except Exception as e:  # a falha da coleta vira alerta, nunca silêncio
        manifesto["lc214_ultimo_erro"] = f"{agora()} {e}"
        novos_alertas.append(f"Falha ao coletar a LC 214: {e}")

    # 2) Calculadora oficial (repositório da Receita)
    commit = commit_calculadora()
    calc = manifesto.setdefault("calculadora", {})
    if commit and commit != calc.get("commit_revisado"):
        calc["commit_novo_detectado"] = commit
        calc["detectado_em"] = agora()
        novos_alertas.append(f"Calculadora da Receita mudou (commit {commit[:10]})")

    manifesto["pendentes"] = sorted(pendentes.values(),
                                    key=lambda p: (int(re.match(r"\d+", p["artigo"]).group()), p["artigo"]))
    manifesto["ultima_verificacao"] = agora()
    gravar_json(BASE / "manifest.json", manifesto)

    if novos_alertas:
        Path(RAIZ / "alertas.txt").write_text("\n".join(novos_alertas) + "\n", encoding="utf-8")
        print("ALERTAS:\n" + "\n".join(novos_alertas))
    else:
        print("Nenhuma mudança detectada.")
    return 0


def aprovar(revisor: str) -> int:
    proposta = ler_json(PROPOSTA / "lc214.json", None)
    manifesto = ler_json(BASE / "manifest.json", {})
    if proposta:
        gravar_json(BASE / "lc214.json", {"fonte": proposta["fonte"], "coletado_em": proposta["coletado_em"],
                                          "artigos": proposta["artigos"]})
        (PROPOSTA / "lc214.json").unlink()
    calc = manifesto.setdefault("calculadora", {})
    if calc.get("commit_novo_detectado"):
        calc["commit_revisado"] = calc.pop("commit_novo_detectado")
        calc.pop("detectado_em", None)
    manifesto["pendentes"] = []
    manifesto["revisado_em"] = agora()
    manifesto["revisado_por"] = revisor
    manifesto["versao"] = int(manifesto.get("versao", 0)) + 1
    manifesto["arquivos"] = {p.name: sha256(p) for p in sorted(BASE.glob("*.json")) if p.name != "manifest.json"}
    gravar_json(BASE / "manifest.json", manifesto)
    print(f"Base aprovada: versão {manifesto['versao']} por {revisor}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verificar")
    v.add_argument("--html-local", help="usar um HTML salvo em vez de baixar do Planalto (testes)")
    a = sub.add_parser("aprovar")
    a.add_argument("--revisor", required=True)
    args = ap.parse_args()
    sys.exit(verificar(args.html_local) if args.cmd == "verificar" else aprovar(args.revisor))

# Base legal da Reforma Tributária (Código Fonte)

Repositório público lido pelas skills `reforma-*` no computador de cada aluno.

- `base/manifest.json`: versão, data da revisão, quem revisou, sha256 de cada arquivo e alertas pendentes.
- `base/lc214.json`: artigos da LC 214/2025, texto compilado do Planalto, só depois de revisado.
- `vigia/vigia.py`: confere as fontes oficiais todo dia (GitHub Actions) e abre revisão quando algo muda.

## Como publicar (uma vez)

1. Crie um repositório **público** no GitHub (ex.: `reforma-base`) e envie todo o conteúdo desta pasta.
2. Em Settings > Actions > General, marque "Read and write permissions" e
   "Allow GitHub Actions to create and approve pull requests".
3. Na aba Actions, rode "Vigia da base legal" manualmente. Na primeira vez, todos os artigos aparecem
   como novos e o vigia abre um pull request com o texto inteiro.
4. Revise, faça o merge e rode "Aprovar base legal" informando o nome de quem revisou.
5. Ponha o endereço `https://raw.githubusercontent.com/<usuario>/reforma-base/main/base` na variável
   `BASE_URL` dos instaladores (instalar.sh e instalar.ps1) e gere os pacotes de novo.

## Rotina

O vigia roda todo dia às 06h17. Quando a LC 214 ou a calculadora da Receita mudam, chega uma issue e
um pull request. Enquanto ninguém aprova, as skills dos alunos mostram o alerta no topo do parecer e
ao lado de cada artigo afetado.

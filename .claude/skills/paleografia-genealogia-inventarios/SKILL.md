---
name: paleografia-genealogia-inventarios
description: >-
  Guide non-technical users step-by-step to set up Python, API accounts and
  credits (Google AI Studio and OpenRouter), and run the generic paleographic
  OCR and 4-pass genealogical pipeline (pipeline.py) on scanned PDFs.
  Use when the user asks to transcribe old handwritten documents, build a
  family tree from PDFs, or needs beginner setup help to run the pipeline.
---

# Paleografia e Genealogia de Documentos Históricos

Esta skill orienta o agente a conduzir **pessoas não técnicas** (ou com pouca experiência em terminal) desde a instalação inicial até a geração dos PDFs comparativos e da árvore genealógica interativa usando o `pipeline.py` deste repositório.

## Regras de Atendimento para Usuários Não Técnicos

1. **Linguagem simples e passo a passo:** explique um passo por vez, sem jargões técnicos desnecessários (diga *"abra a janela preta de comandos na pasta"* em vez de apenas *"execute no shell"*).
2. **Segurança de credenciais:** **NUNCA** peça ao usuário para colar chaves de API (`GEMINI_API_KEY` ou `OPENROUTERKEY`) no chat. Oriente-o a colar diretamente no arquivo `.env` local (copiando de `.env.example`).
3. **Economia de tokens:** para lotes grandes de páginas, oriente o usuário a executar `python pipeline.py ...` no terminal dele (pode fechar o chat enquanto roda) e só voltar se houver erro ou dúvida.

---

## Fluxo de Execução Guiado

### Passo 1 — Diagnosticar o Ambiente Atual
Execute primeiro o script de verificação (a partir da raiz do repositório):

```powershell
python .agents/skills/paleografia-genealogia-inventarios/scripts/verificar_ambiente.py
```

* Se o comando `python` falhar ou faltarem bibliotecas/`GEMINI_API_KEY`, consulte [guia-iniciante.md](./references/guia-iniciante.md) e guie o usuário exatamente nos itens que acusaram `[FALTA]`.

### Passo 2 — Configuração Inicial (se algo estiver faltando)
Consulte [guia-iniciante.md](./references/guia-iniciante.md) para passar instruções claras sobre:
1. Instalação do **Python** (marcando **"Add python.exe to PATH"** no Windows).
2. Instalação das dependências na raiz do repositório:
   ```powershell
   pip install -r requirements.txt
   ```
3. Criação de conta, ativação de faturamento (*Pay-as-you-go*), geração de chave e limite de gastos no **Google AI Studio** (e opcionalmente no **OpenRouter**).
4. Criação do arquivo `.env` a partir de `.env.example` (cuidando para o Bloco de Notas não salvar como `.env.txt`).

### Passo 3 — Validar e Estimar Custo
* Conte quantos PDFs existem na pasta de entrada (por padrão `./entrada`, ignorando `*-compressed.pdf`).
* Informe uma estimativa realista:
  * **OCR (Batch API, `gemini-4-carbon`):** ~US$ 0,007 a US$ 0,012 por página (~US$ 1 a US$ 3 a cada 200 páginas).
  * **Extração Genealógica (Batch API, `gemini-4-hydrogen`):** ~US$ 0,006 por página.
  * **Passes 1 a 4:** ~US$ 1 a US$ 2 no total do acervo.

### Passo 4 — Executar o Pipeline
Ajude o usuário a colocar os PDFs na pasta `entrada/` e executar na raiz do repositório (se quiser usar outra pasta ou adaptar o `--context`, ajuste os parâmetros):

```powershell
python pipeline.py --context "inventários e documentos históricos em língua portuguesa, séculos XVIII–XX"
```

*(Por padrão, o script lê os PDFs de `./entrada` e salva tudo em `./saida`; você também pode passar `--input-dir` e `--output-dir` explicitamente se preferir outras pastas.)*

* Se o usuário quiser rodar **só OCR primeiro** (para revisar custos antes): use `--steps ocr`.
* Se já tiver OCR e extração prontos e quiser re-gerar apenas a árvore/HTML sem gastar nada: use `--steps passes --passes 1-4 --only-export`.

### Passo 5 — Apresentar e Explicar os Resultados
Após a conclusão, oriente o usuário a abrir:
1. **`saida/<documento>/<documento>_comparativo.pdf`** — PDF lado a lado (original à esquerda, texto transcrito à direita).
2. **`saida/pass_4/arvore_interativa.html`** — Abra no navegador (Chrome/Edge/Brave):
   * Use o modo **Árvore (FamilySearch)** para navegar por pessoa focal, pais, irmãos nas laterais e filhos abaixo;
   * Use **Grafo Completo (Rede)** para enxergar todos os núcleos conectados;
   * Use o filtro **`Ocultar suspeitos (<70%)`** para esconder vínculos incertos.
3. **`saida/pass_4/revisao_humana.md`** — Lista de casos ambíguos, homônimos e trechos rasgados para conferência manual.
4. **`saida/pass_X/diff_*.md`** — Mostra o que mudou entre os Passes 1, 2, 3 e 4 (para conferir se algum filtro posterior ocultou alguma pista útil do Pass 1).

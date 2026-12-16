# Paleografia e Genealogia de Inventários Históricos

Transforme PDFs antigos e difíceis de ler — manuscritos em letra cursiva arcaica, folhas manchadas ou rasgadas de inventários, testamentos e autos históricos — em:

1. **PDFs comparativos lado a lado** (página original à esquerda + transcrição OCR fiel à direita);
2. **Árvore genealógica interativa offline** (em modo **Árvore estilo FamilySearch** e **Grafo Completo em Rede**), com **níveis de confiabilidade (%)**, datas, locais, citação literal da fonte e **4 passes progressivos** de refinamento.

> **Nota de transparência:** Este projeto foi criado em colaboração com Inteligência Artificial (**Antigravity / Gemini 4 Hydrogen**). Veja os detalhes completos de participação humana e da IA na seção [Criação com IA e Autoria](#criação-com-ia-e-autoria).

---

## Capturas de Tela (Exemplos Reais)

### 1. PDF Comparativo Lado a Lado (Original à Esquerda | OCR à Direita)
Cada página original é colocada ao lado da transcrição paleográfica com preservação de trechos `[ilegível]` / `[rasgado]`, facilitando a conferência humana palavra por palavra:

![PDF comparativo lado a lado com página original à esquerda e transcrição OCR à direita](screenshots/ocr.png)

### 2. Árvore Genealógica Interativa — Modo Árvore (estilo FamilySearch)
Navegue escolhendo qualquer pessoa como foco central, vendo pais acima, irmãos nas laterais, cônjuge ao lado, filhos abaixo, além de datas, locais, nível de certeza e o trecho exato do OCR de onde cada dado veio:

![Árvore genealógica interativa no modo Árvore estilo FamilySearch](screenshots/webpage.png)

### 3. Grafo Completo em Rede + Notas Cruzadas Entre Documentos
Alterne para o modo **Grafo Completo (Rede)** para visualizar todos os núcleos familiares conectados entre vários inventários, filtrar vínculos incertos (`Ocultar suspeitos (<70%)`) e consultar a aba **Notas**:

![Grafo completo em rede e painel de notas cruzadas entre inventários](screenshots/webpage2.png)

---

## Resumo Rápido (Como Funciona na Prática)

1. Você coloca os PDFs digitalizados na pasta **`entrada/`**.
2. Configura sua chave de API do **Google AI Studio** no arquivo **`.env`**.
3. Executa **`python pipeline.py`** (sozinho no terminal, ou pedindo ajuda passo a passo a um assistente de IA com a *Skill* incluída).
4. Abre os resultados prontos na pasta **`saida/`** (os PDFs comparativos e o arquivo `saida/pass_4/arvore_interativa.html`).

Não é necessário saber programar nem ter placa de vídeo potente no seu computador: toda a leitura pesada é processada pela nuvem em modo **Batch API** (que dá **50% de desconto** em relação ao uso comum).

---

## Guia Passo a Passo para Iniciantes (Do Zero)

Se você nunca usou Python ou chaves de API antes, siga exatamente esta ordem:

### Passo 1 — Baixar este projeto para o seu computador
* Clique no botão verde **`Code`** aqui no GitHub e escolha **`Download ZIP`**.
* Descompacte a pasta (por exemplo, em `Documentos\paleografia-genealogica`).
* *(Se você já usa `git`, basta rodar `git clone ...`.)*

### Passo 2 — Instalar o Python (apenas na primeira vez)
1. Acesse [python.org/downloads](https://www.python.org/downloads/) e baixe a versão mais recente do **Python 3.11+**.
2. Abra o instalador.
3. **MUITO IMPORTANTE (Windows):** na primeira tela do instalador, antes de clicar em *Install Now*, **marque a caixinha lá embaixo**:
   > **`[x] Add python.exe to PATH`**
4. Clique em **Install Now** e aguarde concluir.

### Passo 3 — Criar sua conta e chave no Google AI Studio
O **Google AI Studio** é o serviço que lê as páginas manuscritas e monta a extração em modo **Batch** (50% mais barato).

1. Acesse [aistudio.google.com](https://aistudio.google.com/) e entre com uma conta Google.
2. Clique em **Get API key** → **Create API key**, crie ou selecione um projeto e copie a chave gerada (começa com `AIza...`).
3. **Ativar faturamento (*Billing*):** para liberar o envio em lote (*Batch API*), clique em **Set up Billing** / **Upgrade to Pay-as-you-go** e vincule uma forma de pagamento no Google Cloud Billing.
   * *Dica de segurança:* dentro do Google Cloud Billing, você pode criar um **orçamento / alerta de gastos** (ex.: US$ 10,00) para ter total controle do quanto gasta.
4. *(Opcional, recomendado)* Crie também uma conta no [openrouter.ai](https://openrouter.ai/), adicione um crédito pequeno (ex.: US$ 5,00) e gere uma chave (`sk-or-...`). Ela funciona como **plano B automático** caso o Google atinja algum limite temporário na etapa de refinamento da árvore.

#### Quanto custa em média?
* **OCR paleográfico (`gemini-4-carbon`, Batch API):** ~US$ 0,007 a US$ 0,012 por página
* **Extração genealógica (`gemini-4-hydrogen`, Batch API):** ~US$ 0,006 por página
* **Passes 1 a 4 (resolução de homônimos e auditoria):** ~US$ 1,00 a US$ 2,00 no acervo todo
* **Estimativa prática:** cerca de **US$ 1,50 a US$ 3,00 a cada 100 páginas antigas**.

### Passo 4 — Colocar suas chaves no arquivo `.env`
As suas chaves são pessoais e **nunca** devem ser coladas em chats nem enviadas ao GitHub.

1. Na pasta do projeto, existe um arquivo de exemplo chamado **`.env.example`**.
2. Crie um arquivo chamado exatamente **`.env`** na mesma pasta com o seguinte conteúdo (substituindo pelos seus códigos reais, sem aspas):
   ```env
   GEMINI_API_KEY=AIzaSuaChaveDoGoogleAqui
   OPENROUTERKEY=sk-or-SuaChaveDoOpenRouterAqui
   ```
   *(Se não for usar OpenRouter, basta colocar apenas a linha `GEMINI_API_KEY=...`.)*

> **Atenção no Bloco de Notas do Windows:** o Bloco de Notas costuma esconder `.txt` e salvar como `.env.txt` sem avisar! Ao clicar em **Arquivo → Salvar como**, mude **Tipo** para **`Todos os arquivos (*.*)`** e digite **`.env`** no nome.

### Passo 5 — Colocar os PDFs na pasta `entrada/`
Copie ou mova todos os seus PDFs históricos para dentro da pasta **`entrada/`** que já existe neste repositório.

### Passo 6 — Instalar as dependências e rodar o programa
Abra a janela de comandos dentro da pasta do projeto:
* **No Windows:** abra a pasta `paleografia-genealogica` no Explorador de Arquivos, clique na barra de endereço no topo, digite **`powershell`** (ou **`cmd`**) e aperte **Enter**.

Na janela que abrir, execute estes 3 comandos um de cada vez:

1. Instalar as bibliotecas necessárias (só na primeira vez):
   ```powershell
   pip install -r requirements.txt
   ```
2. Verificar se Python, bibliotecas, chave `.env` e PDFs em `entrada/` estão tudo certo:
   ```powershell
   python .agents/skills/paleografia-genealogia-inventarios/scripts/verificar_ambiente.py
   ```
3. Rodar o fluxo completo:
   ```powershell
   python pipeline.py
   ```
   *(Por padrão, ele lê os PDFs de `entrada/` e salva todos os resultados em `saida/`.)*

> **Se a internet cair ou você precisar fechar o computador:** não se preocupe! O programa salva *checkpoints* automáticos após cada etapa e página concluída. Quando abrir de novo e rodar `python pipeline.py`, ele retoma exatamente de onde parou sem cobrar novamente pelo que já foi feito.

---

## Duas Formas de Executar

### Opção 1 — Usando Assistentes de IA (Skill pronta para Antigravity, Codex e Claude Code)
Este repositório já inclui uma **Skill** configurada em `.agents/skills/paleografia-genealogia-inventarios/` e `.claude/skills/paleografia-genealogia-inventarios/`.

Se você usa **Antigravity**, **Codex** ou **Claude Code**, basta abrir esta pasta no editor e pedir no chat:
> *"Use a skill paleografia-genealogia-inventarios para verificar meu ambiente e me guiar para processar os PDFs da pasta entrada."*

O assistente irá conferir se falta algo, estimar o custo antes de gastar e ajudar você a rodar ou ajustar o `--context` para a região e época dos seus documentos. Veja também o guia detalhado em [guia-iniciante.md](.agents/skills/paleografia-genealogia-inventarios/references/guia-iniciante.md).

### Opção 2 — Direto pela Linha de Comando (CLI Python)

Comando padrão (usa `entrada/`, `saida/` e contexto de inventários em português):
```powershell
python pipeline.py
```

Exemplos de comandos avançados úteis:
```powershell
# Adaptar o contexto histórico para outro tipo de acervo (ex.: registros paroquiais ou outro estado/país)
python pipeline.py --context "registros paroquiais de batismo e casamento em Minas Gerais, século XIX"

# Usar pastas diferentes das padrões
python pipeline.py --input-dir "./meus_pdfs" --output-dir "./meus_resultados"

# Rodar apenas o OCR primeiro (para ler e conferir custos antes de extrair a genealogia)
python pipeline.py --steps ocr

# Depois do OCR pronto, rodar apenas a extração e os 4 passes
python pipeline.py --steps extract,passes

# Re-gerar apenas os HTMLs e relatórios de revisão sem gastar nenhuma chamada de IA
python pipeline.py --steps passes --passes 1-4 --only-export
```

---

## Entendendo os 4 Passes Progressivos (Por Que Não Só 1?)

Documentos históricos manuscritos têm armadilhas clássicas: avô e neto com o mesmo nome sem sufixo ("Neto"), uma mesma pessoa grafada como *Ana/Anna* ou registrada com nome diferente do batismo, viúvos recasados, meios-irmãos e a diferença jurídica entre *"filho"* e *"herdeiro"* (genros, netos representando pais falecidos, etc.).

Se filtrarmos tudo agressivamente logo na primeira leitura, podemos apagar pistas reais ainda incompletas. Por isso, a pasta `saida/` preserva **4 camadas progressivas**, além de relatórios `diff_*.md` mostrando exatamente o que mudou entre uma camada e outra:

| Pasta na `saida/` | O que contém | Para que serve |
| :--- | :--- | :--- |
| **`pass_1/`** | Dados mais **brutos**, direto da leitura dos documentos | Preserva ligações tênues e hipóteses iniciais que filtros rígidos podem descartar |
| **`pass_2/`** | Desambiguação de **homônimos entre gerações** + auditoria cronológica | Separa avô, pai, filho e neto com mesmo nome usando datas, papel jurídico e cônjuge |
| **`pass_3/`** | Auditoria de **irmãos, cônjuges e coerdeiros** | Corrige distorções de parentesco colateral e unifica duplicatas reais |
| **`pass_4/`** | Consolidação final de **herdeiros, auditoria topológica e árvore limpa** | Versão recomendada para navegação principal no navegador (`arvore_interativa.html`) |

Em todos os passes, cada relacionamento possui um **nível de confiabilidade (0% a 100%)**, evidência literal do OCR e indicação de documento/página. Na interface HTML, você também pode marcar **`Ocultar suspeitos (<70%)`** ou deixar tudo visível para investigar hipóteses.

---

## O Que Você Encontra na Pasta `saida/`

Depois que o pipeline termina, abra a pasta `saida/`:
* **`saida/<nome_do_pdf>/<nome_do_pdf>_comparativo.pdf`** — PDF em A3 paisagem com imagem original à esquerda e OCR à direita;
* **`saida/<nome_do_pdf>/ocr_paginas.json` e `ocr_completo.md`** — Transcrição estruturada página a página para leitura ou novas análises;
* **`saida/pass_4/arvore_interativa.html`** — **Dê dois cliques para abrir no navegador** (funciona totalmente offline);
* **`saida/pass_4/revisao_humana.md`** — Lista de casos duvidosos, homônimos complexos e trechos `[rasgado]` / `[ilegível]` que merecem conferência humana;
* **`saida/comparacao_passes.md`** — Resumo numérico e estrutural do que mudou do Pass 1 até o Pass 4.

---

## Estrutura do Repositório

```text
paleografia-genealogica/
├── entrada/                         # Coloque seus PDFs originais aqui
├── saida/                           # Resultados gerados (comparativos, JSONs, passes 1–4, HTML)
├── screenshots/                     # Capturas de tela usadas neste README
├── pipeline.py                      # Orquestrador principal (CLI)
├── config.py                        # Modelos padrão, prompts genéricos e utilitários
├── llm_client.py                    # Cliente Google AI Studio (Batch API) + fallback OpenRouter
├── step1_ocr.py                     # Etapa 1: PDF -> imagens -> OCR em Batch -> PDF lado a lado
├── step2_extract.py                 # Etapa 2: OCR -> extração de pessoas, eventos, datas e locais
├── step3_graph_and_export.py        # Etapa 3: Construção do grafo + gerador do HTML FamilySearch/Rede
├── step4_passes.py                  # Etapa 4: Passes 1 a 4 + geração de diffs e revisao_humana.md
├── requirements.txt                 # Bibliotecas Python necessárias
├── .env.example                     # Modelo do arquivo de chaves de API
├── .agents/skills/                  # Skill guiada para Antigravity e Codex
│   └── paleografia-genealogia-inventarios/
│       ├── SKILL.md
│       ├── references/guia-iniciante.md
│       └── scripts/verificar_ambiente.py
└── .claude/skills/                  # Espelho da skill para Claude Code
```

---

## Criação com IA e Autoria

Este projeto foi desenvolvido de forma colaborativa entre o autor e a Inteligência Artificial **Antigravity (Gemini 4 Hydrogen)**, a partir da necessidade real de transcrever e cruzar genealogias em inventários brasileiros manuscritos dos séculos XVIII a XX.

### O que foi participação humana
* **Idealização e definição do problema real:** concepção do fluxo completo de paleografia comparada (original à esquerda | OCR à direita) e da reconstrução genealógica com níveis de confiabilidade (%) e citação de evidências;
* **Curadoria do acervo e avaliação paleográfica:** seleção dos inventários históricos reais (com manchas, rasgos e caligrafia cursiva arcaica) e avaliação crítica dos resultados de OCR entre diferentes modelos e resoluções;
* **Descoberta e análise dos problemas genealógicos em campo:** identificação de casos reais que quebravam extrações simples — homônimos entre avós/pais/netos sem sufixo, diferença jurídica entre *"filho"* e *"herdeiro"* (genros e representação), nomes de batismo vs. registro, múltiplos casamentos e inconsistências de irmãos;
* **Design funcional da visualização e dos 4 passes:** definição do layout estilo **FamilySearch** (pessoa focal em destaque, irmãos nas laterais e filhos abaixo), da regra de não perder os dados mais brutos ao longo do refinamento (originando a arquitetura de **4 passes progressivos com diffs**), e da decisão de abrir o projeto no GitHub com instruções acessíveis para grupos de genealogia e pessoas não técnicas.

### O que foi participação da IA (Antigravity / Gemini 4 Hydrogen)
* **Benchmarks e arquitetura técnica:** execução de comparativos técnicos de DPI/modelos/custos e projeto da arquitetura modular em Python (`pipeline.py` e módulos `step1` a `step4`);
* **Implementação do código e resiliência:** escrita dos scripts de processamento assíncrono em **Batch API** com checkpoints automáticos, fallback Google AI Studio → OpenRouter, geração dos PDFs lado a lado em PyMuPDF e remoção de termos específicos para tornar o pipeline genérico;
* **Auditores e interface interativa:** implementação dos auditores cronológico, topológico e de homônimos entre os Passes 1 a 4, além da interface offline em HTML/JS (modos Árvore FamilySearch e Grafo em Rede);
* **Documentação para iniciantes e Skills:** criação deste guia passo a passo, do script de diagnóstico de ambiente (`verificar_ambiente.py`) e das *Skills* para Antigravity, Codex e Claude Code.

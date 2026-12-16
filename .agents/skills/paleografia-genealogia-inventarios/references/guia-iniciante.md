# Guia Completo para Iniciantes (Configuração do Zero)

Este guia foi feito para quem nunca usou Python ou chaves de API. Siga os passos na ordem abaixo.

---

## 1. Instalar o Python no Computador

### No Windows
1. Acesse [python.org/downloads](https://www.python.org/downloads/) e clique em **Download Python** (versão 3.11 ou mais recente).
2. Abra o instalador baixado.
3. **PASSO MAIS IMPORTANTE:** antes de clicar em *Install Now*, marque a caixinha lá embaixo chamada:
   > **`[x] Add python.exe to PATH`**
4. Clique em **Install Now** e aguarde concluir.

### Como abrir o Terminal na pasta do projeto (Windows)
1. Abra a pasta **`paleografia-genealogica`** no Explorador de Arquivos.
2. Clique na barra de endereço da pasta (onde aparece o caminho), digite **`cmd`** (ou **`powershell`**) e aperte **Enter**.
3. Uma janela de texto abrirá já dentro da pasta certa.

Para testar se o Python funcionou, digite e aperte Enter:
```powershell
python --version
```

---

## 2. Instalar as Bibliotecas Necessárias

Na mesma janela aberta dentro da pasta do projeto, copie e cole este comando e aperte **Enter**:
```powershell
pip install -r requirements.txt
```
Aguarde terminar (leva cerca de 30–60 segundos).

---

## 3. Criar Conta, Colocar Créditos e Gerar Chave no Google AI Studio

O **Google AI Studio** é usado para ler as páginas manuscritas (OCR) e extrair os dados em modo **Batch** (que dá **50% de desconto**).

1. Acesse [aistudio.google.com](https://aistudio.google.com/) e faça login com uma conta Google.
2. No menu lateral ou canto inferior esquerdo, clique em **Get API key** (Obter chave de API).
3. Clique em **Create API key** (Criar chave de API), selecione ou crie um projeto e **copie a chave gerada** (ela começa com `AIza...`). Guarde em local seguro.
4. **Ativar faturamento e créditos (necessário para o modo Batch):**
   * Na mesma tela de chaves ou em **Billing** (*Faturamento*), clique em **Set up Billing** / **Upgrade to Pay-as-you-go**.
   * Cadastre um cartão/conta no Google Cloud Billing (contas novas elegíveis costumam receber créditos promocionais iniciais, ou você pode configurar um **orçamento / limite de gastos** mensal, por exemplo US$ 10,00, para nunca gastar além do desejado).
   * *Estimativa média:* 100 páginas antigas costumam custar entre **US$ 1,50 e US$ 2,50** somando OCR + extração + árvore.

---

## 4. (Opcional, Recomendado) Configurar o OpenRouter como Reserva

O **OpenRouter** funciona como um "plano B automático" caso o Google AI Studio atinja algum limite temporário durante a montagem da árvore genealógica.

1. Acesse [openrouter.ai](https://openrouter.ai/) e crie uma conta.
2. Vá em **Credits** no menu e adicione um valor pequeno (ex.: **US$ 5,00**).
3. Vá em **Keys** → **Create Key**, dê um nome (ex.: `inventarios`) e copie a chave (ela começa com `sk-or-...`).

---

## 5. Criar o Arquivo `.env` (Onde Ficam Suas Chaves)

As chaves **não** ficam no código — elas ficam em um arquivo privado chamado **`.env`** na pasta do projeto (já existe um modelo `.env.example` que você pode copiar ou recriar).

### Cuidado no Bloco de Notas do Windows!
O Bloco de Notas costuma salvar arquivos como `.env.txt` escondendo a extensão `.txt`. Para evitar isso:
1. Abra o **Bloco de Notas** (Notepad).
2. Cole as duas linhas abaixo, substituindo pelos seus códigos reais (sem espaços extras):
   ```env
   GEMINI_API_KEY=AIzaSuaChaveDoGoogleAqui
   OPENROUTERKEY=sk-or-SuaChaveDoOpenRouterAqui
   ```
   *(Se não tiver OpenRouter, pode deixar só a linha `GEMINI_API_KEY=...`).*
3. Clique em **Arquivo → Salvar como**.
4. Navegue até a pasta do projeto.
5. Em **"Tipo"**, mude de `Documentos de texto (*.txt)` para **`Todos os arquivos (*.*)`**.
6. Em **"Nome do arquivo"**, digite exatamente `.env` (com o ponto na frente) e clique em **Salvar**.

> **Importante:** nunca envie esse arquivo `.env` para ninguém nem suba no GitHub.

---

## 6. Rodar o Programa e Acompanhar o Progresso

No terminal aberto dentro da pasta do projeto:

1. **Verifique se tudo está pronto:**
   ```powershell
   python .agents/skills/paleografia-genealogia-inventarios/scripts/verificar_ambiente.py
   ```
2. **Coloque seus arquivos PDF dentro da pasta `entrada/`** (que já vem criada dentro do projeto) e execute o fluxo completo (se seus documentos forem de outra época/região, ajuste o texto de `--context`):
   ```powershell
   python pipeline.py --context "inventários históricos em português, séculos XVIII–XX"
   ```
   *(Por padrão, o programa lê tudo o que estiver em `entrada/` e salva os resultados em `saida/`. Se preferir usar outras pastas, basta adicionar `--input-dir "./outra_pasta" --output-dir "./outra_saida"`.)*
   * Uma barra de progresso e o custo acumulado em dólares aparecerão na tela.
   * **Se fechar ou cair a internet:** basta rodar o mesmo comando de novo — ele tem *checkpoint* automático e continua exatamente de onde parou, sem pagar nada duas vezes.

---

## 7. Como Visualizar os Resultados

Abra a pasta **`saida/`** preenchida pelo programa:
* **Para ler cada documento original comparado ao OCR:** abra `<nome_do_pdf>_comparativo.pdf` dentro da subpasta de cada arquivo em `saida/`.
* **Para explorar a Árvore Genealógica:** dê dois cliques em `saida/pass_4/arvore_interativa.html` (abre no Chrome, Edge ou Brave, mesmo sem internet):
  * Use os botões no topo para alternar entre **Árvore (FamilySearch)** e **Grafo Completo (Rede)**.
  * Clique em qualquer pessoa para ver pais, cônjuges, filhos, irmãos, datas, locais e o trecho exato do PDF de onde aquela informação veio.
  * Marque **`Ocultar suspeitos (<70%)`** se quiser ver apenas os parentescos mais confiáveis.
* **Para conferir dúvidas e trechos rasgados:** abra `saida/pass_4/revisao_humana.md`.
* **Para comparar dados brutos vs. refinados:** explore `saida/pass_1/` até `saida/pass_4/` e `saida/comparacao_passes.md`.

---

## Problemas Comuns

| Mensagem / Sintoma | O que significa e como resolver |
| :--- | :--- |
| `'python' não é reconhecido como comando` | Você esqueceu de marcar **"Add python.exe to PATH"** ao instalar o Python. Reinstale marcando essa opção. |
| `ModuleNotFoundError: No module named 'fitz'` | Faltou rodar `pip install -r requirements.txt`. |
| `Chave GEMINI_API_KEY não encontrada` | O arquivo `.env` foi salvo como `.env.txt` ou está na pasta errada. Verifique na pasta e renomeie para `.env`. |
| `402 RESOURCE_EXHAUSTED` / `Quota exceeded` | Os créditos da conta acabaram ou o faturamento (*Billing*) não foi ativado no Google AI Studio. |

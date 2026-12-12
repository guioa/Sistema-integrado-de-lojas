# SKILL.md — Monitor de Preços multi-loja

Guia técnico do que foi construído e, principalmente, **como extrair informação
das lojas brasileiras**. Use como referência ao adicionar novas lojas ou
funcionalidades.

---

## 1. Arquitetura em uma página

```
app/
├── collectors/        # 1 adaptador por loja (interface StoreAdapter)
│   ├── base.py        # Offer, ShippingQuote, StoreAdapter
│   ├── mercadolivre.py / americanas.py / vtex.py (Carrefour)
│   ├── kabum.py / aliexpress.py / amazon.py
│   └── browser.py     # Playwright headless para lojas com antibot
├── matching.py        # EAN canônico, sinônimos, similaridade, conflito de medidas
├── pricing.py         # total = preço − cupom + frete + imposto estimado; parse_brl
├── coupons.py         # cadastro/validade/melhor cupom
├── alerts.py          # regras de discrepância e mínimo histórico + Telegram HTML
├── collection.py      # orquestra busca → matching → snapshot
├── search.py          # busca unificada em todas as lojas (usada pelo dashboard)
├── catalog.py         # catálogo curado de 31 buscas + deduplicação
├── display.py         # nomes de lojas, títulos bonitos, BRL
├── db.py              # engine SQLite (WAL) + migração leve
├── models.py          # products, listings, price_snapshots, coupons, watch_items, alerts, oauth_tokens
├── ml_auth.py         # OAuth Mercado Livre (refresh automático)
├── doctor.py          # diagnóstico de tokens/lojas
├── api.py / cli.py / scheduler.py
dashboard/app.py       # interface Streamlit
tests/                 # 41 testes pytest
```

Fluxo de coleta: `watchlist → adapter.search(query) → pick_best_offer →
record_offer (cupom + frete + imposto) → PriceSnapshot → alertas → Telegram`.

---

## 2. Dashboard (Streamlit)

### Tema e visual
- Tema escuro em `.streamlit/config.toml` (`primaryColor #f43f5e`, fundo `#0b1220`).
- CSS próprio via `st.markdown(..., unsafe_allow_html=True)`: hero em gradiente,
  cards de métrica, abas em pílula, badges, linhas de oferta.
- Prefira HTML/CSS próprio para o que o Streamlit não estiliza (linhas de oferta,
  badges); use widgets nativos para o que precisa ser interativo (forms, botões,
  tabelas com seleção).

### Sessões de banco e threads (a armadilha que mais quebrou)
- **Nunca compartilhe uma `Session` do SQLAlchemy entre threads.** O Streamlit
  executa o script numa thread; ações longas (coleta/Playwright) rodam em outra.
- Padrão usado: `_run_in_thread(work)` com `ThreadPoolExecutor(1)`; `work` abre a
  própria `SessionLocal()`, faz o trabalho e fecha no `finally`.
- Leituras de tela: bloco curto `with db() as session:` → materializa listas de
  dicts → fecha antes de renderizar botões.
- SQLite: `PRAGMA journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON` no
  evento `connect` (app/db.py) para permitir escrita durante leitura.

### Ações longas e feedback
- Botão clicado → `st.spinner` → ação → `flash(msg)` (guarda em
  `st.session_state`) → `st.rerun()` → a mensagem aparece no topo da aba.
- Sem isso o `st.success` some no rerun e o botão parece "não funcionar".
- `run_async(coro)`: se não houver event loop na thread, `asyncio.run`;
  se houver, roda `asyncio.run` num `ThreadPoolExecutor`.
- No worker de Playwright use sempre uma thread com loop próprio (Proactor no
  Windows) e sessão própria.

### Componentes que funcionam bem
- `st.tabs`, `st.container(border=True)`, `st.form`, `st.metric`, `st.multiselect`,
  `st.slider`, `st.dataframe(..., on_select="rerun", selection_mode="multi-row",
  column_config={ImageColumn, NumberColumn, LinkColumn, ProgressColumn})`.
- `st.column_config.ImageColumn` renderiza foto por URL em tabelas.
- `width="stretch"` (substitui o depreciado `use_container_width=True`).

### Armadilhas observadas
- Função usada antes de ser definida no arquivo (execução top-down do script).
- `selectbox` com opções não-hasháveis (dict) → use rótulos string e mapeie por índice.
- Chamar `st.rerun()` dentro de blocos que seguem executando → o rerun interrompe o script.
- `default=` em widget com `key=` depois do primeiro run é ignorado.
- Emojis em print no console Windows (cp1252) quebram o script de teste; use
  `sys.stdout.reconfigure(encoding="utf-8")` nos scripts auxiliares.

### Validação sem navegador
```python
from streamlit.testing.v1 import AppTest
at = AppTest.from_file("dashboard/app.py", default_timeout=120)
at.run()
print(at.exception)   # ElementList() = sem erros
print(len(at.tabs))
# simular clique:
for b in at.button:
    if "Verificar alertas" in b.label:
        b.click()
at.run()
```
Para testar sem efeitos colaterais, sobrescreva env vars antes do import:
`SIL_DATABASE_URL=sqlite:///data/apptest.db`, `SIL_TELEGRAM_BOT_TOKEN=""`.

---

## 3. Extração de informação (o coração do projeto)

### Princípios gerais
1. **Sempre tente HTTP simples primeiro** (`httpx` + User-Agent de navegador) e
   procure um endpoint público/JSON antes de partir para navegador.
2. **Só use Playwright quando o HTTP simples for bloqueado** (403/503/antibot).
   Navegador é lento (~10 s por busca) e pesado; use com parcimônia.
3. **Prefira JSON a HTML**: dados embutidos (`__NEXT_DATA__`, `itemList`, GraphQL)
   são mais estáveis que seletores CSS.
4. Salve uma **amostra do HTML** e inspecione antes de escrever o parser.
5. Separe **fetch** (rede) de **parse** (função pura): `offers_from_x_html(html)`
   é testável com fixture sem rede.
6. Toda oferta vira a mesma estrutura `Offer` (store, title, url, price,
   list_price, ean, sku, available, shipping, coupon_code, image_url).
7. Trate falha por loja: `collect_product` faz try/except por adaptador,
   commit por oferta e rollback em erro; uma loja fora do ar não derruba as outras.

### Playbook por loja

| Loja | Como extrair | Observações |
|---|---|---|
| **Americanas** | GraphQL público da vitrine (VTEX): `GET /api/graphql?operationName=ClientManyProductsQueryWithSearchId&operationHash=cb154b...&variables={...}` | `variables` = `{first, after:"0", sort:"orders_desc", term, selectedFacets:[channel, locale]}`. Node tem `gtin`, `name`, `link` (relativo → prefixar domínio), `image[].url` e `offers.lowPrice`. Funciona sem cookies. |
| **Carrefour** | Busca inteligente VTEX IO: `GET /api/io/_v/api/intelligent-search/product_search/?query=...&count=10` | O catálogo clássico (`/api/catalog_system/...`) retorna 403 por antibot; a intelligent-search é pública. Estrutura igual à VTEX (items→sellers→commertialOffer). |
| **KaBuM** | `GET /busca/{query}` → HTML → `script#__NEXT_DATA__` → `props.pageProps.data` | `data` pode vir **string JSON ou dict** (trate os dois). `catalogServer.data[]` tem `code`, `name`, `price`, `priceWithDiscount`, `oldPrice`, `available`, `thumbnail`/`images`. URL: `/produto/{code}/{friendlyName}`. 404 em algumas categorias → retornar lista vazia. |
| **AliExpress** | HTML → procurar `"itemList":` → extrair objeto JSON balanceado → `content[]` | Cada item tem `productId`, `title.displayTitle`, `prices.salePrice.minPrice`, `image.imgUrl` (protocolo-relativo `//` → prefixar `https:`). URLs: `/item/{productId}.html`. |
| **Amazon** | **Playwright** (`browser.fetch_html`) em `https://www.amazon.com.br/s?k=...` | Blocked para httpx (503). Card: `div[data-component-type="s-search-result"]` com `data-asin`, `h2`, `.a-price .a-offscreen` e `.a-text-price .a-offscreen` (preço antigo), `img.s-image`. Canonicalizar URL como `/dp/{asin}` (o link do card pode ser redirect de patrocinado). |
| **Mercado Livre** | API oficial `api.mercadolibre.com` | Exige OAuth (`SIL_ML_ACCESS_TOKEN` ou fluxo `sil ml-login` com refresh automático). `/sites/MLB/search?q=...`; item traz `price`, `permalink`, `thumbnail`, `shipping.free_shipping`, atributos `GTIN/EAN/UPC`. |

### Lojas que bloqueiam scraping puro (até agora)
- **Magazine Luiza** e **Casas Bahia**: 403 mesmo com Playwright + anti-detecção.
- **Fast Shop**: 503.
- **Shopee**: página abre, produtos só via app/API interna.
- Caminho realista: API de afiliados/programas de parceria ou proxy residencial pago.

### Como sondar uma loja nova (receita)
```python
import httpx
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ... Chrome/131.0 Safari/537.36"
r = httpx.get("https://loja.com.br/busca/geladeira", headers={"User-Agent": UA}, follow_redirects=True, timeout=40)
print(r.status_code, len(r.text), r.text.count("R$"))
soup = BeautifulSoup(r.text, "lxml")
print([tag.get("data-testid") for tag in soup.find_all(attrs={"data-testid": True})][:15])
```
- 403/503 → tente Playwright (`browser.fetch_html`) e observe se o conteúdo aparece.
- Procure `__NEXT_DATA__`, `application/ld+json`, `window.__INITIAL_STATE__`,
  `_dida_config_`, `itemList`, `preloadState` etc.
- Se achar JSON, imprima as chaves recursivamente até a lista de produtos.
- Confirme preço, título, link, EAN e imagem de um item antes de escrever o adaptador.

### Extrair JSON embutido sem quebrar
JSON dentro de `<script>` não é um documento inteiro; use extrator balanceado
(ignora chaves dentro de strings e escapes):
```python
def extract_json_object(text: str, start: int) -> str | None:
    # text[start] == "{"; conta profundidade respeitando strings/escapes
    ...
    return text[start:index + 1]
```
Depois `json.loads(...)`. Exemplo real: AliExpress (app/collectors/aliexpress.py).

### Normalização de dados
- **EAN/GTIN**: valide dígito verificador e normalize para **GTIN-14** (`zfill(14)`)
  para comparar entre lojas (`canonical_gtin`). GTIN pode vir em atributo, JSON-LD
  ou campo `ean`.
- **Preço BRL**: `parse_brl("R$ 1.234,56") → Decimal("1234.56")` (regex do padrão
  com vírgula decimal; evita capturar parcelas).
- **Título**: `normalize_title` = minúsculas, sem acentos, sem pontuação,
  sinônimos (`airfryer→air fryer`, `refrigerador→geladeira`, `tv→televisão`,
  `lavadora→maquina de lavar`).
- **Imagem**: `image_url` no `Offer` → `Listing.image_url` (coluna nova; migração
  leve em `db.py` adiciona via `ALTER TABLE` em SQLite).

### Matching de produtos (evitar discrepância falsa)
1. Se o produto tem EAN, só aceita oferta com o mesmo EAN canônico.
2. Senão, `title_similarity`:
   - rejeita acessório vs produto pelo **token principal** (`capa`, `suporte`,
     `filtro`, `kit`... ≠ `geladeira`, `fone`...);
   - exige similaridade ≥ `SIL_FUZZY_THRESHOLD` (90).
3. `numeric_conflict`: se os dois títulos citam a mesma medida com valores
   diferentes (400L vs 500L, 110V vs 220V, 50 vs 65 polegadas, 2 vs 3 portas),
   **não são o mesmo produto**.
4. `same_product_title`: usado para deduplicar o catálogo (mesmo primeiro token,
   sem conflito numérico, similaridade ≥ 95).
5. Entre candidatos válidos, escolhe o mais barato **disponível**.

### Modelo de oferta e histórico
- `Listing` = anúncio por loja: único por `(store, store_sku)`; guarda url, título,
  imagem, disponibilidade, última coleta.
- `PriceSnapshot` = coleta no tempo: preço, preço "de", cupom e desconto, frete,
  imposto estimado, **total**, disponibilidade, `captured_at`.
- Histórico vem dos snapshots; o dashboard mostra o último por loja.

### Preço total
```python
total = max(0, preço − desconto_cupom)
      + max(0, frete − desconto_frete)
      + imposto_estimado
```
- Cupom: percentual, valor fixo ou frete grátis, respeitando compra mínima e validade.
- Imposto: **0 para lojas nacionais** (preço já inclui tributos); para importados
  (AliExpress/Shopee) estimativa configurável (importação + ICMS).
- Frete desconhecido fica `None` (aparece “frete n/d”), nunca finge ser 0.

### Alertas
- Discrepância: menor total ≤ mediana × (1 − 15%).
- Mínimo histórico: menor total ≤ mínimo anterior × (1 − 20%).
- Cooldown por `(produto, regra)` para não repetir; envio em lote fora da transação.
- Telegram em HTML (`<b>`, `<a href>`), com emoji, loja vencedora, economia,
  outras lojas e aviso de frete não cotado. Escaping de HTML no link.

---

## 4. Checklist para adicionar uma loja

1. Sondar com httpx; se bloqueado, testar no Playwright.
2. Encontrar a fonte de dados (API pública, JSON embutido, DOM).
3. Escrever `app/collectors/{loja}.py`:
   - classe herdando `StoreAdapter` (`name`, `search`, opcional `fetch`/`shipping`);
   - função pura `offers_from_{loja}_...` para o parsing;
   - imagem, EAN quando existir, disponibilidade.
4. Registrar em `app/collectors/__init__.py` (`get_adapters`).
5. Teste unitário com fixture (sem rede) em `tests/test_collectors.py`.
6. Teste ao vivo: `adapter.search("geladeira")`.
7. `sil doctor` para confirmar tudo integrado.
8. Rodar `pytest` e commitar.

---

## 5. Comandos úteis

```powershell
.venv\Scripts\Activate.ps1
sil doctor                 # tokens, banco e busca real em cada loja
sil catalog                # lista as 31 sugestões
sil discover --limit 5     # adiciona produtos do catálogo e coleta
sil add --query "..." --cep 01310-100
sil list
sil collect
sil check-alerts
sil dashboard              # http://localhost:8501
.venv\Scripts\python.exe -m pytest -q
```

Validação do dashboard:
```powershell
.venv\Scripts\python.exe -c "from streamlit.testing.v1 import AppTest; at = AppTest.from_file('dashboard/app.py', default_timeout=120); at.run(); print(at.exception)"
```

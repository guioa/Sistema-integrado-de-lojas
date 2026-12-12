# Sistema Integrado de Lojas

Monitor de preços para lojas brasileiras: coleta ofertas de tecnologia e
eletrodomésticos, compara o **preço total** (preço − cupom + frete + imposto
estimado) entre lojas e envia alertas de discrepância pelo Telegram.

## Status

Fase 0 concluída: esqueleto, banco, matching de produtos, motor de preço,
regras de alerta, coleta no Mercado Livre (API) e Carrefour (VTEX), CLI,
API, dashboard e agendador.

| Loja | Adaptador | Fonte |
| --- | --- | --- |
| Mercado Livre | `mercadolivre` | API oficial (requer `SIL_ML_ACCESS_TOKEN`) |
| Americanas | `americanas` | GraphQL pública da vitrine (VTEX) |
| Carrefour | `carrefour` | busca inteligente VTEX IO (pública) |
| KaBuM | `kabum` | catálogo JSON embutido na busca |
| AliExpress | `aliexpress` | JSON embutido na busca |
| Amazon BR | `amazon` | navegador headless (Playwright) |
| Shopee | pendente | API de afiliados / scraping |
| Magazine Luiza | pendente | scraping (antibot bloqueia) |
| Casas Bahia | pendente | scraping (antibot bloqueia) |
| Fast Shop | pendente | scraping |

## Requisitos

- Python 3.12+
- Git

## Instalação

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Opcional:

```powershell
pip install -e ".[dashboard]"   # dashboard Streamlit
pip install -e ".[scraping]"    # Playwright para lojas com antibot
playwright install chromium
```

Copie `.env.example` para `.env` e preencha o que precisar (o sistema funciona
sem Telegram; nesse caso os alertas ficam só no banco/dashboard).

## Uso

```powershell
sil init-db
sil add --query "geladeira frost free 400l inox" --target 3200 --cep 01310-100
sil list
sil collect
sil check-alerts
sil coupon add --store mercadolivre --code CUPOM10 --type percent --value 10 --min 100
sil ml-login     # autoriza o Mercado Livre (renovação automática)
sil doctor       # diagnostico de tokens, banco e lojas
sil serve        # API em http://127.0.0.1:8000/docs
sil dashboard    # dashboard Streamlit
sil scheduler    # coleta periódica + alertas
```

## Interfaces

Depois de instalado, o sistema roda sozinho na sua máquina (não depende do agente):

- **Dashboard:** `sil dashboard` ou duplo clique em `abrir_dashboard.bat` →
  http://localhost:8501
- **Agendador (coleta + alertas em segundo plano):** `sil scheduler` ou
  `rodar_agendador.bat`
- **API interativa:** `sil serve` → http://127.0.0.1:8000/docs
- **CLI:** `sil --help`

Para a coleta automática funcionar, deixe o agendador rodando enquanto quiser.
No Windows você pode criar uma Tarefa Agendada apontando para
`rodar_agendador.bat` para ele iniciar junto com o sistema.

## Aplicativo (.exe)

O menu do aplicativo também abre sem empacotar: duplo clique em
`iniciar_app.bat`.

Para gerar o executável (o spec já está no repositório):

```powershell
pip install pyinstaller
python -m PyInstaller SistemaLojas.spec
```

O executável sai em `dist\SistemaLojas.exe` e é portátil: o banco `data\precos.db`
e o `.env` ficam na mesma pasta do `.exe`.

Atenção: com o **Smart App Control** do Windows ativo, executáveis sem assinatura
digital são bloqueados. Nesse caso use os atalhos `.bat` ou assine o executável
com um certificado de code signing.

## Como funciona

1. **Coleta** (`app/collectors/`): cada loja tem um adaptador com a mesma
   interface (`search`, `fetch`, `shipping`).
2. **Matching** (`app/matching.py`): GTIN/EAN canônico primeiro; se não houver,
   similaridade de título normalizado (marca penaliza divergência).
3. **Preço total** (`app/pricing.py`):
   `total = preço − cupom + frete + imposto estimado`.
   Preços nacionais já embutem tributos; para importados aplica-se uma
   estimativa configurável (imposto de importação + ICMS).
4. **Alertas** (`app/alerts.py`): discrepância vs. mediana das lojas, queda vs.
   mínimo histórico, com cooldown para não repetir.
5. **Notificação** (`app/notifier.py`): Telegram (opcional) + registro no banco.

## Estrutura

```
app/
├── alerts.py          # regras + envio
├── api.py             # FastAPI
├── cli.py             # comandos sil
├── collection.py      # orquestra coleta e snapshots
├── config.py          # configuração (.env)
├── coupons.py         # cupons
├── db.py              # engine/sessão
├── matching.py        # EAN + similaridade
├── models.py          # tabelas
├── notifier.py        # Telegram
├── pricing.py         # motor de preço total
├── scheduler.py       # jobs periódicos
└── collectors/        # um adaptador por loja
dashboard/app.py       # Streamlit
tests/                 # pytest
```

## Aviso legal

Scraping pode violar os Termos de Uso das lojas e ser bloqueado por sistemas
antibot. Este projeto prioriza APIs oficiais e mantém coleta de baixa
frequência para uso pessoal. Use por sua conta e risco, respeitando
`robots.txt` e limites de requisição.

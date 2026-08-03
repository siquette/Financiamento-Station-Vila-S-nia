# Controle de Financiamento — Station Vila Sônia

Dashboard pessoal dos dois credores: **Integra** (parte não financiada) e
**CAIXA** (financiamento MCMV, 420 meses).

## Persistência: leia isto primeiro

O app usa **Postgres** quando há uma connection string configurada, e cai para
**SQLite local** quando não há. Isso importa por causa de ONDE você roda:

- **No seu PC**: SQLite local funciona perfeito. Não precisa fazer nada.
- **No Streamlit Cloud**: o container é efêmero — hiberna e renasce só com o
  que está no Git. Um SQLite local **é apagado na hibernação** e você perde os
  pagamentos marcados. Por isso, na nuvem, é obrigatório configurar Postgres.

### Passo a passo do Postgres (Neon) — uma vez só

1. Crie um projeto no [Neon](https://neon.tech) (plano free basta: 0,5 GB,
   sem cartão, não expira).
2. No projeto: **Connection Details** → copie a connection string
   (`postgresql://...`). Ela contém senha — trate como senha.
3. No Streamlit Cloud: **Settings → Secrets** → cole:
   ```
   DATABASE_URL = "postgresql://usuario:senha@ep-xxxx.sa-east-1.aws.neon.tech/neondb?sslmode=require"
   ```
4. `git push` → o Streamlit redeploya → os dados agora persistem entre
   hibernações. O schema é criado sozinho no primeiro boot.

Para rodar local conectando no mesmo Postgres, copie
`.streamlit/secrets.toml.example` para `.streamlit/secrets.toml` e preencha.
Esse arquivo está no `.gitignore` — nunca é versionado.

## Rodar

```bash
pip install -r requirements.txt
python gera_csv_caixa.py      # gera data/caixa.csv
streamlit run app.py
```

## Abas

- **Visão geral** — Integra (total/pago/falta) e CAIXA (saldo devedor,
  desembolsado, encargo do mês), barras de progresso por fase, próximos
  vencimentos, totais por ano para o IR, export CSV.
- **Marcar pagamentos** — marca pago/data/valor real. Persiste no banco.
- **Simular amortização** — estimativa de redução de prazo/prestação.
- **Anotações** — log datado (ligações, protocolos, decisões).

## Decisões de arquitetura

- **Postgres na nuvem, SQLite local, mesma API**: o `db.py` detecta o backend
  por `st.secrets["DATABASE_URL"]`. O `app.py` não sabe nem se importa qual é.
- **Teórico ≠ realizado**: cronograma contratado é imutável; você só edita
  `pagamentos`. O app cruza os dois.
- **Boletos fora do Git**: `boletos/` no `.gitignore`. O banco guarda só o
  caminho, nunca o PDF (tem CPF e linha digitável).
- **Secrets fora do Git**: a connection string tem senha; vive em
  `st.secrets`, nunca no repositório.

## Pendências de dados (dependem de terceiros)

- Fase de amortização da CAIXA usa prestação fixa (R$ 1.124,39) e MIP
  aproximado. Reimporte o CSV oficial para fidelidade total.
- Divergência R$ 163.008 → R$ 176.000 no financiamento: a esclarecer com a
  Integra. O app mostra, não resolve.

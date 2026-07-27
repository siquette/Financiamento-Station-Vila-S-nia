# Controle de Financiamento — Station Vila Sônia

Dashboard pessoal para acompanhar os dois credores do apartamento:
**Integra** (parte não financiada, paga direto à incorporadora) e
**CAIXA** (financiamento MCMV, 420 meses).

## Rodar

```bash
pip install -r requirements.txt
python gera_csv_caixa.py      # gera data/caixa.csv (base de trabalho)
streamlit run app.py
```

O banco (`data/financiamento.db`) é criado e semeado automaticamente na
primeira execução, com os dados reais dos contratos.

## O que cada aba faz

- **Visão geral** — quanto você já quitou da Integra, próximos vencimentos
  dos dois credores, parcelas vencidas não marcadas, e o painel de
  divergências entre os contratos (o ponto a cobrar da Integra).
- **Marcar pagamentos** — tabela editável; marque pago, data e valor real.
  Salva em SQLite, persiste entre sessões.
- **Simular amortização** — estimativa de redução de prazo ou de prestação
  ao amortizar o saldo CAIXA. É estimativa didática, não a conta oficial.

## Decisões de arquitetura

- **SQLite, não Google Sheets**: arquivo único, sem API/auth/rede, transacional.
  O `st.data_editor` já dá a interface de edição — não precisa de duas.
- **Teórico ≠ realizado**: o cronograma contratado (Integra e CAIXA) é imutável
  e vem do banco. Você só edita `pagamentos`. O app cruza os dois.
- **Boletos fora do Git**: a pasta `boletos/` está no `.gitignore`. O banco
  guarda só o caminho do PDF, nunca o arquivo — boleto tem CPF e linha
  digitável, que não podem entrar num histórico de repositório.

## Dados que ainda dependem de terceiros

- **Fase de amortização da CAIXA**: `gera_csv_caixa.py` usa a prestação fixa
  (R$ 1.124,39) e MIP aproximado. Para fidelidade total, reimporte o CSV
  oficial da CAIXA quando tiver o arquivo completo das 420 linhas.
- **Divergência de valores** (R$ 163.008 → R$ 176.000 no financiamento):
  a esclarecer com a Integra. O app mostra, não resolve.
- **Cronograma Integra**: as mensais estão com início real 20/06/2026
  (o contrato dizia 05/2027). Se o carnê real divergir, ajuste em `db.py`.
```

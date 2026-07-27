"""
Camada de dados do controle de financiamento.

Decisão de arquitetura: SQLite num arquivo local.
- O "teórico" (cronograma contratado) é semeado uma vez e não muda.
- O "realizado" (o que você marcou como pago) é o que você edita.
- O app cruza os dois. Nunca sobrescreva o teórico com o realizado.

Três tabelas:
  parcelas_integra  -> as parcelas contratadas com a Integra (fixas, do contrato)
  parcelas_caixa    -> as 420 linhas da planilha CAIXA (importadas 1x de CSV)
  pagamentos        -> o que você efetivamente pagou (data real, valor real, boleto)

Privacidade: o caminho do boleto é guardado aqui, mas o PDF em si NUNCA
entra no banco nem no Git. Fica na pasta local ./boletos (no .gitignore).
"""

import sqlite3
from datetime import date
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "financiamento.db"


def conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init_db():
    """Cria o schema se não existir. Idempotente."""
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS parcelas_integra (
                id            INTEGER PRIMARY KEY,
                clausula      TEXT    NOT NULL,   -- 5.1, 5.2, 5.6, 5.7
                descricao     TEXT    NOT NULL,
                num_ordem     INTEGER NOT NULL,   -- 1a, 2a... dentro da cláusula
                vencimento    TEXT    NOT NULL,   -- ISO date
                valor_previsto REAL   NOT NULL,
                UNIQUE(clausula, num_ordem)
            );

            CREATE TABLE IF NOT EXISTS parcelas_caixa (
                id            INTEGER PRIMARY KEY,
                num           INTEGER NOT NULL UNIQUE,  -- 1..420
                fase          TEXT    NOT NULL,         -- 'obra' | 'amortizacao'
                vencimento    TEXT    NOT NULL,
                prestacao     REAL    NOT NULL,
                mip           REAL    DEFAULT 0,
                dfi           REAL    DEFAULT 0,
                tx_adm        REAL    DEFAULT 0,
                encargo       REAL    NOT NULL,         -- total do mês
                saldo_dev     REAL    DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS pagamentos (
                id            INTEGER PRIMARY KEY,
                origem        TEXT    NOT NULL,   -- 'integra' | 'caixa'
                ref_id        INTEGER NOT NULL,   -- id na tabela de origem
                data_pagto    TEXT,               -- quando você pagou (ISO)
                valor_pago    REAL,               -- quanto saiu de fato
                boleto_path   TEXT,               -- caminho local do PDF (fora do Git)
                obs           TEXT,
                UNIQUE(origem, ref_id)
            );

            CREATE TABLE IF NOT EXISTS notas (
                id            INTEGER PRIMARY KEY,
                data_ref      TEXT    NOT NULL,   -- a data do fato observado (ISO)
                titulo        TEXT    NOT NULL,
                texto         TEXT    NOT NULL,
                tag           TEXT,               -- ex: CAIXA, Integra, Digimat, Cartório
                criado_em     TEXT    NOT NULL    -- quando você registrou
            );
            """
        )


# ---------------------------------------------------------------------------
# Seed do cronograma Integra — números REAIS confirmados com o usuário.
#   Entrada (5.1): R$ 2.000 no ato
#   26 mensais de R$ 900 (5.7) começando 20/06/2026
#   3 anuais de R$ 5.544,56 (5.6) em dezembro 2026, 2027, 2028
#   1 parcela de R$ 297,90 (5.2) em abril/2027
# ---------------------------------------------------------------------------

def _mensais_integra():
    """26 parcelas de R$ 900, dia 20, a partir de 06/2026."""
    out = []
    ano, mes = 2026, 6
    for i in range(1, 27):
        out.append(("5.7", "Mensal R$ 900", i, date(ano, mes, 20).isoformat(), 900.00))
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    return out


def seed_integra(force=False):
    """Popula parcelas_integra. Se force=True, limpa antes (recomeça do zero)."""
    with conn() as c:
        if force:
            c.execute("DELETE FROM parcelas_integra")
        existe = c.execute("SELECT COUNT(*) AS n FROM parcelas_integra").fetchone()["n"]
        if existe and not force:
            return  # já semeado

        linhas = []
        # Entrada
        linhas.append(("5.1", "Entrada (ato)", 1, date(2026, 6, 20).isoformat(), 2000.00))
        # Parcela avulsa 5.2
        linhas.append(("5.2", "Parcela única", 1, date(2027, 4, 20).isoformat(), 297.90))
        # Anuais 5.6
        for i, ano in enumerate([2026, 2027, 2028], start=1):
            linhas.append(("5.6", "Anual R$ 5.544,56", i, date(ano, 12, 20).isoformat(), 5544.56))
        # Mensais 5.7
        linhas.extend(_mensais_integra())

        c.executemany(
            """INSERT OR REPLACE INTO parcelas_integra
               (clausula, descricao, num_ordem, vencimento, valor_previsto)
               VALUES (?,?,?,?,?)""",
            linhas,
        )


# ---------------------------------------------------------------------------
# Import da planilha CAIXA (CSV). Colunas esperadas (flexível):
#   num, fase, vencimento, prestacao, mip, dfi, tx_adm, encargo, saldo_dev
# ---------------------------------------------------------------------------

def import_caixa_from_rows(rows):
    """rows: lista de dicts. Substitui integralmente a tabela caixa."""
    with conn() as c:
        c.execute("DELETE FROM parcelas_caixa")
        c.executemany(
            """INSERT INTO parcelas_caixa
               (num, fase, vencimento, prestacao, mip, dfi, tx_adm, encargo, saldo_dev)
               VALUES (:num,:fase,:vencimento,:prestacao,:mip,:dfi,:tx_adm,:encargo,:saldo_dev)""",
            rows,
        )


def seed_caixa(force=False):
    """Popula parcelas_caixa a partir de data/caixa.csv, se existir.

    Corrige o boot: sem isso a aba CAIXA nasce vazia. Se o CSV não existe,
    tenta gerá-lo chamando gera_csv_caixa. Idempotente: só semeia se vazio.
    """
    import csv
    csv_path = Path(__file__).parent / "data" / "caixa.csv"

    with conn() as c:
        existe = c.execute("SELECT COUNT(*) AS n FROM parcelas_caixa").fetchone()["n"]
    if existe and not force:
        return

    # gera o CSV se ainda não houver
    if not csv_path.exists():
        try:
            import gera_csv_caixa
            gera_csv_caixa.build()
        except Exception:
            return  # sem CSV e sem gerador: deixa vazia, o app avisa

    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "num": int(r["num"]),
                "fase": r["fase"],
                "vencimento": r["vencimento"],
                "prestacao": float(r["prestacao"]),
                "mip": float(r["mip"]),
                "dfi": float(r["dfi"]),
                "tx_adm": float(r["tx_adm"]),
                "encargo": float(r["encargo"]),
                "saldo_dev": float(r["saldo_dev"]),
            })
    if rows:
        import_caixa_from_rows(rows)


# ---------------------------------------------------------------------------
# Anotações — log datado de observações (ligações, protocolos, decisões)
# ---------------------------------------------------------------------------

def add_nota(data_ref, titulo, texto, tag=None):
    with conn() as c:
        c.execute(
            "INSERT INTO notas (data_ref, titulo, texto, tag, criado_em) VALUES (?,?,?,?,?)",
            (data_ref, titulo, texto, tag, date.today().isoformat()),
        )


def get_notas():
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM notas ORDER BY data_ref DESC, id DESC"
        ).fetchall()]


def del_nota(nota_id):
    with conn() as c:
        c.execute("DELETE FROM notas WHERE id=?", (nota_id,))


# ---------------------------------------------------------------------------
# Pagamentos
# ---------------------------------------------------------------------------

def marcar_pago(origem, ref_id, data_pagto, valor_pago, boleto_path=None, obs=None):
    with conn() as c:
        c.execute(
            """INSERT INTO pagamentos (origem, ref_id, data_pagto, valor_pago, boleto_path, obs)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(origem, ref_id) DO UPDATE SET
                 data_pagto=excluded.data_pagto,
                 valor_pago=excluded.valor_pago,
                 boleto_path=COALESCE(excluded.boleto_path, pagamentos.boleto_path),
                 obs=excluded.obs""",
            (origem, ref_id, data_pagto, valor_pago, boleto_path, obs),
        )


def desmarcar_pago(origem, ref_id):
    with conn() as c:
        c.execute("DELETE FROM pagamentos WHERE origem=? AND ref_id=?", (origem, ref_id))


def get_pagamentos():
    with conn() as c:
        return {
            (r["origem"], r["ref_id"]): dict(r)
            for r in c.execute("SELECT * FROM pagamentos").fetchall()
        }

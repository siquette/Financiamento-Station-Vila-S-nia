"""
Camada de dados do controle de financiamento.

PERSISTÊNCIA (importante): este módulo fala com Postgres quando há uma
connection string em st.secrets["DATABASE_URL"] (caso do Streamlit Cloud,
onde o container é efêmero e um arquivo SQLite não sobrevive à hibernação).
Se não houver secret — ex.: rodando no seu PC — cai para SQLite local,
para você testar sem depender da nuvem.

Decisão de arquitetura:
- O "teórico" (cronograma contratado) é semeado uma vez e não muda.
- O "realizado" (o que você marcou como pago) é o que você edita.
- O app cruza os dois. Nunca sobrescreva o teórico com o realizado.

Privacidade: o caminho do boleto é guardado aqui, mas o PDF em si NUNCA
entra no banco nem no Git. Fica na pasta local ./boletos (no .gitignore).
A connection string do Postgres contém senha — vive em st.secrets ou na
variável de ambiente DATABASE_URL, NUNCA no código nem no Git.
"""

import os
from datetime import date
from pathlib import Path

# ---------------------------------------------------------------------------
# Seleção de backend: Postgres (nuvem) ou SQLite (local)
# ---------------------------------------------------------------------------
def _database_url():
    """Retorna a URL do Postgres se configurada, senão None (usa SQLite)."""
    # 1) st.secrets (Streamlit Cloud). Import tardio: db.py roda fora do app tb.
    try:
        import streamlit as st
        if "DATABASE_URL" in st.secrets:
            return st.secrets["DATABASE_URL"]
    except Exception:
        pass
    # 2) variável de ambiente (útil em testes/CI)
    return os.environ.get("DATABASE_URL")


DATABASE_URL = _database_url()
USING_PG = bool(DATABASE_URL)

if USING_PG:
    import psycopg2
    import psycopg2.extras
    PH = "%s"          # placeholder de parâmetro no psycopg2
else:
    import sqlite3
    PH = "?"           # placeholder no sqlite3
    DB_PATH = Path(__file__).parent / "data" / "financiamento.db"


# ---------------------------------------------------------------------------
# Conexão — abstrai as diferenças entre os dois backends
# ---------------------------------------------------------------------------
class _Conn:
    """Context manager que devolve conexão com row->dict e commit no exit.

    Uniformiza as duas libs: em ambos os casos, cursor.fetchall() devolve
    linhas acessíveis por nome de coluna (dict-like), e o commit é automático.
    """
    def __enter__(self):
        if USING_PG:
            self._c = psycopg2.connect(DATABASE_URL)
            self._cur = self._c.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            DB_PATH.parent.mkdir(exist_ok=True)
            self._c = sqlite3.connect(DB_PATH)
            self._c.row_factory = sqlite3.Row
            self._cur = self._c.cursor()
        return self

    def execute(self, sql, params=()):
        # Traduz placeholders "?" para "%s" quando em Postgres, para o app.py
        # e este módulo poderem escrever SQL num dialeto só ("?").
        if USING_PG and "?" in sql:
            sql = sql.replace("?", "%s")
        self._cur.execute(sql, params)
        return self._cur

    def executemany(self, sql, seq):
        if USING_PG and "?" in sql:
            sql = sql.replace("?", "%s")
        self._cur.executemany(sql, seq)
        return self._cur

    def fetchall(self):
        return self._cur.fetchall()

    def fetchone(self):
        return self._cur.fetchone()

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._c.commit()
        else:
            self._c.rollback()
        self._c.close()
        return False


def conn():
    return _Conn()


def _rows_to_dicts(rows):
    """RealDictCursor já devolve dict; sqlite3.Row precisa de dict()."""
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Schema — SERIAL no Postgres, INTEGER PRIMARY KEY no SQLite
# ---------------------------------------------------------------------------
def init_db():
    """Cria o schema se não existir. Idempotente nos dois backends."""
    pk = "SERIAL PRIMARY KEY" if USING_PG else "INTEGER PRIMARY KEY"
    real = "DOUBLE PRECISION" if USING_PG else "REAL"

    ddl = [
        f"""
        CREATE TABLE IF NOT EXISTS parcelas_integra (
            id             {pk},
            clausula       TEXT    NOT NULL,
            descricao      TEXT    NOT NULL,
            num_ordem      INTEGER NOT NULL,
            vencimento     TEXT    NOT NULL,
            valor_previsto {real}  NOT NULL,
            UNIQUE(clausula, num_ordem)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS parcelas_caixa (
            id         {pk},
            num        INTEGER NOT NULL UNIQUE,
            fase       TEXT    NOT NULL,
            vencimento TEXT    NOT NULL,
            prestacao  {real}  NOT NULL,
            mip        {real}  DEFAULT 0,
            dfi        {real}  DEFAULT 0,
            tx_adm     {real}  DEFAULT 0,
            encargo    {real}  NOT NULL,
            saldo_dev  {real}  DEFAULT 0
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS pagamentos (
            id          {pk},
            origem      TEXT    NOT NULL,
            ref_id      INTEGER NOT NULL,
            data_pagto  TEXT,
            valor_pago  {real},
            boleto_path TEXT,
            obs         TEXT,
            UNIQUE(origem, ref_id)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS notas (
            id        {pk},
            data_ref  TEXT NOT NULL,
            titulo    TEXT NOT NULL,
            texto     TEXT NOT NULL,
            tag       TEXT,
            criado_em TEXT NOT NULL
        )""",
    ]
    with conn() as c:
        for stmt in ddl:
            try:
                c.execute(stmt)
            except Exception:
                # 'CREATE TABLE IF NOT EXISTS' pode colidir no catálogo do
                # Postgres quando dois boots rodam quase juntos (UniqueViolation
                # em pg_type). A tabela já existe — seguir é seguro.
                pass


# ---------------------------------------------------------------------------
# Seed do cronograma Integra — números REAIS confirmados com o usuário.
# ---------------------------------------------------------------------------
def _mensais_integra():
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
    with conn() as c:
        if force:
            c.execute("DELETE FROM parcelas_integra")
        n = c.execute("SELECT COUNT(*) AS n FROM parcelas_integra").fetchone()["n"]
        if n and not force:
            return

        linhas = []
        linhas.append(("5.1", "Entrada (ato)", 1, date(2026, 6, 20).isoformat(), 2000.00))
        linhas.append(("5.2", "Parcela única", 1, date(2027, 4, 20).isoformat(), 297.90))
        for i, ano in enumerate([2026, 2027, 2028], start=1):
            linhas.append(("5.6", "Anual R$ 5.544,56", i, date(ano, 12, 20).isoformat(), 5544.56))
        linhas.extend(_mensais_integra())

        # upsert idempotente nos dois backends
        for cl, desc, ordem, venc, val in linhas:
            c.execute(
                """INSERT INTO parcelas_integra
                   (clausula, descricao, num_ordem, vencimento, valor_previsto)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(clausula, num_ordem) DO UPDATE SET
                     descricao=excluded.descricao,
                     vencimento=excluded.vencimento,
                     valor_previsto=excluded.valor_previsto""",
                (cl, desc, ordem, venc, val),
            )


# ---------------------------------------------------------------------------
# CAIXA
# ---------------------------------------------------------------------------
def import_caixa_from_rows(rows):
    with conn() as c:
        c.execute("DELETE FROM parcelas_caixa")
        for r in rows:
            c.execute(
                """INSERT INTO parcelas_caixa
                   (num, fase, vencimento, prestacao, mip, dfi, tx_adm, encargo, saldo_dev)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(num) DO UPDATE SET
                     fase=excluded.fase, vencimento=excluded.vencimento,
                     prestacao=excluded.prestacao, mip=excluded.mip,
                     dfi=excluded.dfi, tx_adm=excluded.tx_adm,
                     encargo=excluded.encargo, saldo_dev=excluded.saldo_dev""",
                (r["num"], r["fase"], r["vencimento"], r["prestacao"], r["mip"],
                 r["dfi"], r["tx_adm"], r["encargo"], r["saldo_dev"]),
            )


def seed_caixa(force=False):
    import csv
    csv_path = Path(__file__).parent / "data" / "caixa.csv"

    with conn() as c:
        n = c.execute("SELECT COUNT(*) AS n FROM parcelas_caixa").fetchone()["n"]
    if n and not force:
        return

    if not csv_path.exists():
        try:
            import gera_csv_caixa
            gera_csv_caixa.build()
        except Exception:
            return

    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "num": int(r["num"]), "fase": r["fase"], "vencimento": r["vencimento"],
                "prestacao": float(r["prestacao"]), "mip": float(r["mip"]),
                "dfi": float(r["dfi"]), "tx_adm": float(r["tx_adm"]),
                "encargo": float(r["encargo"]), "saldo_dev": float(r["saldo_dev"]),
            })
    if rows:
        import_caixa_from_rows(rows)


# ---------------------------------------------------------------------------
# Anotações
# ---------------------------------------------------------------------------
def add_nota(data_ref, titulo, texto, tag=None):
    with conn() as c:
        c.execute(
            "INSERT INTO notas (data_ref, titulo, texto, tag, criado_em) VALUES (?,?,?,?,?)",
            (data_ref, titulo, texto, tag, date.today().isoformat()),
        )


def get_notas():
    with conn() as c:
        c.execute("SELECT * FROM notas ORDER BY data_ref DESC, id DESC")
        return _rows_to_dicts(c.fetchall())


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
        c.execute("SELECT * FROM pagamentos")
        return {(r["origem"], r["ref_id"]): dict(r) for r in c.fetchall()}

"""
Controle de Financiamento — Station Vila Sônia
Integra (parte não financiada) + CAIXA (financiamento MCMV).

Três abas:
  1. Visão geral   — consolida os dois credores, próximos vencimentos, quanto já quitou
  2. Pagamentos    — marca o que foi pago (data e valor reais), persiste em SQLite
  3. Amortização   — simula amortização extraordinária sobre o saldo CAIXA

Princípio: o cronograma contratado (Integra e CAIXA) é imutável e vem do banco.
O que você edita é só o "realizado" (pagamentos). O app cruza os dois.
"""

from datetime import date, datetime

import pandas as pd
import streamlit as st

import db

# ---------------------------------------------------------------------------
# Constantes do contrato (para reconciliação e simulador)
# ---------------------------------------------------------------------------
META_INTEGRA = 42331.58        # soma real das parcelas Integra (parte não financiada)
FINANCIAMENTO_CAIXA = 176000.00
PRECO_TOTAL = 220000.00
JUROS_MENSAL = 0.005833        # 0,5833% a.m. (7% a.a. nominal)
TARIFA_ADMIN = 25.00

st.set_page_config(page_title="Financiamento · Station Vila Sônia",
                   page_icon="🏠", layout="wide")

# --- inicialização idempotente ---------------------------------------------
db.init_db()
db.seed_integra()
db.seed_caixa()   # auto-importa data/caixa.csv (gera se não existir)

# Aviso de persistência: sem Postgres na nuvem, os dados somem na hibernação.
if not db.USING_PG:
    st.warning(
        "⚠️ Rodando com banco local (SQLite). No seu PC isso é normal e os dados "
        "ficam salvos. **Mas se este app estiver no Streamlit Cloud, os pagamentos "
        "vão sumir quando ele hibernar** — configure `DATABASE_URL` nos Secrets "
        "(Neon/Postgres) para persistir. Veja o README.",
        icon="⚠️",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def brl(v):
    if v is None:
        return "—"
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@st.cache_data(ttl=5)
def carregar_integra():
    with db.conn() as c:
        rows = c.execute(
            "SELECT * FROM parcelas_integra ORDER BY vencimento, clausula, num_ordem"
        ).fetchall()
    return [dict(r) for r in rows]


@st.cache_data(ttl=5)
def carregar_caixa():
    with db.conn() as c:
        rows = c.execute(
            "SELECT * FROM parcelas_caixa ORDER BY "
            "CASE fase WHEN 'obra' THEN 0 ELSE 1 END, num"
        ).fetchall()
    return [dict(r) for r in rows]


def pagamentos():
    return db.get_pagamentos()


def status_parcela(origem, ref_id, pagos):
    return pagos.get((origem, ref_id))


# ---------------------------------------------------------------------------
# Cabeçalho
# ---------------------------------------------------------------------------
st.title("Financiamento · Station Vila Sônia")
st.caption("Apartamento 915 · HIS-2 · MCMV · contrato CAIXA 8.7877.2821838-4")

integra = carregar_integra()
caixa = carregar_caixa()
pagos = pagamentos()

# ---------------------------------------------------------------------------
# Abas
# ---------------------------------------------------------------------------
aba_visao, aba_pagar, aba_amort, aba_notas = st.tabs(
    ["Visão geral", "Marcar pagamentos", "Simular amortização", "Anotações"]
)

# ===========================================================================
# ABA 1 — VISÃO GERAL
# ===========================================================================
with aba_visao:
    # --- Integra: quanto já quitou da parte não financiada ---
    total_integra_prev = sum(p["valor_previsto"] for p in integra)
    pago_integra = sum(
        (pg["valor_pago"] or 0)
        for (org, _rid), pg in pagos.items() if org == "integra"
    )
    n_pagas_integra = sum(
        1 for (org, _rid), pg in pagos.items()
        if org == "integra" and pg.get("valor_pago") is not None
    )

    # --- Alerta de vencimento próximo (7 dias) — topo, alta visibilidade ---
    hoje_alert = date.today()
    a_vencer_7d = []
    for p in integra:
        pg = status_parcela("integra", p["id"], pagos)
        if pg and pg.get("valor_pago") is not None:
            continue
        v = datetime.fromisoformat(p["vencimento"]).date()
        dias = (v - hoje_alert).days
        if 0 <= dias <= 7:
            a_vencer_7d.append((v, dias, f'Integra · {p["descricao"]}', p["valor_previsto"]))
    for p in caixa:
        pg = status_parcela("caixa", p["id"], pagos)
        if pg and pg.get("valor_pago") is not None:
            continue
        v = datetime.fromisoformat(p["vencimento"]).date()
        dias = (v - hoje_alert).days
        if 0 <= dias <= 7:
            a_vencer_7d.append((v, dias, f'CAIXA · parcela {p["num"]}', p["encargo"]))

    if a_vencer_7d:
        a_vencer_7d.sort()
        itens = " · ".join(
            f'{desc} ({brl(val)}) {"hoje" if d==0 else f"em {d}d"}'
            for v, d, desc, val in a_vencer_7d
        )
        st.error(f"**Vence nos próximos 7 dias:** {itens}")

    st.subheader("Onde você está")

    # --- Bloco Integra: dívida finita, tudo que paga abate ---
    st.markdown("**Integra** — parte não financiada (paga direto à incorporadora)")
    i1, i2, i3 = st.columns(3)
    i1.metric("Total (sua parte)", brl(total_integra_prev),
              help="Soma real das parcelas: entrada + mensais + anuais + parcela única.")
    i2.metric("Já pago", brl(pago_integra),
              delta=f"{n_pagas_integra} de {len(integra)} parcelas")
    i3.metric("Falta", brl(total_integra_prev - pago_integra))

    # --- Bloco CAIXA: dívida com juros; "pago" e "saldo" NÃO são complementares ---
    # Cálculos:
    #   saldo devedor   = principal que você ainda deve (só cai na amortização)
    #   já desembolsado = soma do que você efetivamente pagou (juros de obra + amort.)
    #   encargo do mês  = o que vence este mês (o número acionável)
    desembolsado_caixa = sum(
        (pg["valor_pago"] or 0)
        for (org, _rid), pg in pagos.items() if org == "caixa"
    )
    n_pagas_caixa = sum(
        1 for (org, _rid), pg in pagos.items()
        if org == "caixa" and pg.get("valor_pago") is not None
    )

    # saldo devedor atual: se já amortizou, pega o último saldo pago; senão, o total
    saldo_caixa = FINANCIAMENTO_CAIXA
    amort_ordenada = sorted(
        [p for p in caixa if p["fase"] != "obra"], key=lambda x: x["num"]
    )
    for p in amort_ordenada:
        if (status_parcela("caixa", p["id"], pagos) or {}).get("valor_pago") is not None:
            saldo_caixa = p["saldo_dev"]

    # encargo do mês corrente (primeira parcela CAIXA em aberto do mês atual)
    hoje_m = date.today()
    encargo_mes = None
    for p in caixa:
        v = datetime.fromisoformat(p["vencimento"]).date()
        if v.year == hoje_m.year and v.month == hoje_m.month:
            encargo_mes = p["encargo"]
            break

    st.markdown("**CAIXA** — financiamento MCMV (420 meses)")
    x1, x2, x3, x4 = st.columns(4)
    x1.metric("Saldo devedor", brl(saldo_caixa),
              help="Quanto você ainda deve de principal. É o 'falta' real da CAIXA — "
                   "só começa a cair na amortização (após set/2029). O seguro cobre "
                   "este valor.")
    x2.metric("Já desembolsado", brl(desembolsado_caixa),
              delta=f"{n_pagas_caixa} parcelas" if n_pagas_caixa else "nada pago ainda",
              help="Soma do que você efetivamente pagou à CAIXA (juros de obra, "
                   "seguro, taxa e, depois, amortização). NÃO é o mesmo que abater "
                   "o saldo — na obra, você paga sem reduzir o principal.")
    x3.metric("Encargo deste mês",
              brl(encargo_mes) if encargo_mes else "—",
              help="O que vence este mês para a CAIXA. Zero enquanto a primeira "
                   "parcela (set/2026) não chega.")
    x4.metric("Financiamento total", brl(FINANCIAMENTO_CAIXA),
              help="Principal financiado. Ponto de partida do saldo devedor.")

    # Barras de progresso lado a lado
    col_pi, col_pc = st.columns(2)

    with col_pi:
        prog = pago_integra / total_integra_prev if total_integra_prev else 0
        st.progress(min(prog, 1.0), text=f"Integra quitada: {prog:.0%}")

    with col_pc:
        # A CAIXA tem duas fases. A barra reflete a fase em que você está:
        #  - Fase de obra (até ~09/2029): você paga juros/seguro/taxa, sem abater
        #    o saldo. Aqui a barra mede ESFORÇO (parcelas de obra pagas), não dívida.
        #  - Fase de amortização: aí sim a barra mede o SALDO DEVEDOR abatido.
        parc_obra = [p for p in caixa if p["fase"] == "obra"]
        parc_amort = [p for p in caixa if p["fase"] != "obra"]

        obra_pagas = sum(
            1 for p in parc_obra
            if (status_parcela("caixa", p["id"], pagos) or {}).get("valor_pago") is not None
        )
        amort_pagas = sum(
            1 for p in parc_amort
            if (status_parcela("caixa", p["id"], pagos) or {}).get("valor_pago") is not None
        )

        if amort_pagas == 0:
            # ainda na obra (ou antes dela): mede parcelas de obra pagas
            total_obra = len(parc_obra) or 1
            p_obra = obra_pagas / total_obra
            st.progress(
                min(p_obra, 1.0),
                text=f"CAIXA · fase de obra: {obra_pagas} de {total_obra} parcelas",
            )
        else:
            # já amortizando: mede o saldo devedor abatido
            saldo_atual = FINANCIAMENTO_CAIXA
            for p in sorted(parc_amort, key=lambda x: x["num"]):
                if (status_parcela("caixa", p["id"], pagos) or {}).get("valor_pago") is not None:
                    saldo_atual = p["saldo_dev"]
            abatido = 1 - (saldo_atual / FINANCIAMENTO_CAIXA)
            st.progress(
                min(max(abatido, 0), 1.0),
                text=f"CAIXA · saldo quitado: {abatido:.1%}",
            )

    # Nota sobre a fase de obra — evita a leitura errada de "0% = parado"
    if not any(
        (status_parcela("caixa", p["id"], pagos) or {}).get("valor_pago") is not None
        for p in caixa if p["fase"] != "obra"
    ):
        st.caption("Durante a obra (até set/2029) você paga juros, seguro e taxa — "
                   "isso ainda não abate o saldo de R$ 176.000. A amortização do "
                   "principal começa depois da entrega.")

    st.divider()

    # --- Próximos vencimentos consolidados ---
    st.subheader("Próximos vencimentos")

    hoje = date.today()
    linhas = []

    for p in integra:
        pg = status_parcela("integra", p["id"], pagos)
        venc = datetime.fromisoformat(p["vencimento"]).date()
        linhas.append({
            "Credor": "Integra",
            "Descrição": f'{p["clausula"]} · {p["descricao"]}',
            "Vencimento": venc,
            "Previsto": p["valor_previsto"],
            "Pago": (pg or {}).get("valor_pago"),
            "Status": "✅ pago" if pg and pg.get("valor_pago") is not None else "○ aberto",
        })

    for p in caixa:
        pg = status_parcela("caixa", p["id"], pagos)
        venc = datetime.fromisoformat(p["vencimento"]).date()
        fase = "obra" if p["fase"] == "obra" else "amortização"
        linhas.append({
            "Credor": f"CAIXA ({fase})",
            "Descrição": f'Parcela {p["num"]}',
            "Vencimento": venc,
            "Previsto": p["encargo"],
            "Pago": (pg or {}).get("valor_pago"),
            "Status": "✅ pago" if pg and pg.get("valor_pago") is not None else "○ aberto",
        })

    df = pd.DataFrame(linhas).sort_values("Vencimento")

    # foco no que importa: próximos 6 em aberto + os já vencidos não pagos
    abertos = df[df["Status"] == "○ aberto"]
    vencidos = abertos[abertos["Vencimento"] < hoje]
    proximos = abertos[abertos["Vencimento"] >= hoje].head(8)

    if len(vencidos):
        st.warning(f"**{len(vencidos)} parcela(s) vencida(s) e não marcada(s) como paga(s).** "
                   "Se você pagou, marque na aba 'Marcar pagamentos'.")
        st.dataframe(
            vencidos.assign(
                Previsto=vencidos["Previsto"].map(brl),
                Pago=vencidos["Pago"].map(lambda v: brl(v) if pd.notna(v) else "—"),
            )[["Credor", "Descrição", "Vencimento", "Previsto", "Status"]],
            hide_index=True, width='stretch',
        )

    st.markdown("**A vencer:**")
    st.dataframe(
        proximos.assign(
            Previsto=proximos["Previsto"].map(brl),
        )[["Credor", "Descrição", "Vencimento", "Previsto"]],
        hide_index=True, width='stretch',
    )

    st.divider()

    # --- Totais por ano (para o imposto de renda) ---
    st.subheader("Totais por ano (para o IR)")
    st.caption("Soma do que você efetivamente pagou, por ano-calendário. "
               "Útil na hora de declarar. Só conta parcelas marcadas como pagas.")

    pagos_por_ano = {}
    for (org, ref_id), pg in pagos.items():
        if pg.get("valor_pago") is None or not pg.get("data_pagto"):
            continue
        ano = datetime.fromisoformat(pg["data_pagto"]).year
        chave = (ano, "CAIXA" if org == "caixa" else "Integra")
        pagos_por_ano[chave] = pagos_por_ano.get(chave, 0) + pg["valor_pago"]

    if pagos_por_ano:
        anos = sorted({a for (a, _c) in pagos_por_ano})
        tab = []
        for a in anos:
            tab.append({
                "Ano": a,
                "Integra": pagos_por_ano.get((a, "Integra"), 0),
                "CAIXA": pagos_por_ano.get((a, "CAIXA"), 0),
                "Total": pagos_por_ano.get((a, "Integra"), 0) + pagos_por_ano.get((a, "CAIXA"), 0),
            })
        dft = pd.DataFrame(tab)
        st.dataframe(
            dft.assign(
                Integra=dft["Integra"].map(brl),
                CAIXA=dft["CAIXA"].map(brl),
                Total=dft["Total"].map(brl),
            ),
            hide_index=True, width='stretch',
        )
    else:
        st.info("Nenhum pagamento registrado ainda. Marque na aba 'Marcar pagamentos' "
                "para ver os totais anuais aparecerem aqui.")

    # --- Export do consolidado ---
    st.subheader("Exportar")
    export_rows = []
    for p in integra:
        pg = status_parcela("integra", p["id"], pagos)
        export_rows.append({
            "credor": "Integra", "referencia": f'{p["clausula"]}-{p["num_ordem"]}',
            "descricao": p["descricao"], "vencimento": p["vencimento"],
            "valor_previsto": p["valor_previsto"],
            "pago": bool(pg and pg.get("valor_pago") is not None),
            "data_pagamento": (pg or {}).get("data_pagto"),
            "valor_pago": (pg or {}).get("valor_pago"),
        })
    for p in caixa:
        pg = status_parcela("caixa", p["id"], pagos)
        export_rows.append({
            "credor": f'CAIXA-{p["fase"]}', "referencia": p["num"],
            "descricao": f'parcela {p["num"]}', "vencimento": p["vencimento"],
            "valor_previsto": p["encargo"],
            "pago": bool(pg and pg.get("valor_pago") is not None),
            "data_pagamento": (pg or {}).get("data_pagto"),
            "valor_pago": (pg or {}).get("valor_pago"),
        })
    csv_bytes = pd.DataFrame(export_rows).to_csv(index=False).encode("utf-8")
    st.download_button(
        "Baixar consolidado (CSV)", csv_bytes,
        file_name=f"financiamento_{date.today().isoformat()}.csv",
        mime="text/csv",
        help="Todas as parcelas dos dois credores + status de pagamento. "
             "Para você cruzar no seu próprio ferramental.",
    )

# ===========================================================================
# ABA 2 — MARCAR PAGAMENTOS
# ===========================================================================
with aba_pagar:
    st.subheader("Marcar o que já foi pago")
    st.caption("Marque a parcela, a data real e o valor que saiu. Fica salvo entre sessões.")

    credor = st.radio("Credor", ["Integra", "CAIXA"], horizontal=True)

    if credor == "Integra":
        registros = integra
        origem = "integra"
    else:
        registros = caixa
        origem = "caixa"

    # monta dataframe editável do realizado
    rows = []
    for p in registros:
        pg = status_parcela(origem, p["id"], pagos)
        if origem == "integra":
            desc = f'{p["clausula"]} · {p["descricao"]}'
            previsto = p["valor_previsto"]
        else:
            fase = "obra" if p["fase"] == "obra" else "amort."
            desc = f'#{p["num"]} ({fase})'
            previsto = p["encargo"]
        rows.append({
            "_id": p["id"],
            "Parcela": desc,
            "Vencimento": datetime.fromisoformat(p["vencimento"]).date(),
            "Previsto": previsto,
            "Pago?": bool(pg and pg.get("valor_pago") is not None),
            "Data pagto": (datetime.fromisoformat(pg["data_pagto"]).date()
                           if pg and pg.get("data_pagto") else None),
            "Valor pago": (pg or {}).get("valor_pago"),
        })

    df_edit = pd.DataFrame(rows)

    edited = st.data_editor(
        df_edit,
        hide_index=True,
        width='stretch',
        height=420,
        column_config={
            "_id": None,  # oculto
            "Parcela": st.column_config.TextColumn(disabled=True),
            "Vencimento": st.column_config.DateColumn(disabled=True, format="DD/MM/YYYY"),
            "Previsto": st.column_config.NumberColumn(disabled=True, format="R$ %.2f"),
            "Pago?": st.column_config.CheckboxColumn(),
            "Data pagto": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Valor pago": st.column_config.NumberColumn(format="R$ %.2f"),
        },
        key=f"editor_{origem}",
    )

    if st.button("Salvar pagamentos", type="primary"):
        n = 0
        for _, r in edited.iterrows():
            if r["Pago?"]:
                # se marcou pago mas não pôs valor, assume o previsto
                valor = r["Valor pago"] if pd.notna(r["Valor pago"]) else r["Previsto"]
                dt = (r["Data pagto"].isoformat()
                      if pd.notna(r["Data pagto"]) else date.today().isoformat())
                db.marcar_pago(origem, int(r["_id"]), dt, float(valor))
                n += 1
            else:
                db.desmarcar_pago(origem, int(r["_id"]))
        st.cache_data.clear()
        st.success(f"{n} parcela(s) marcada(s) como paga(s).")
        st.rerun()

# ===========================================================================
# ABA 3 — SIMULADOR DE AMORTIZAÇÃO
# ===========================================================================
with aba_amort:
    st.subheader("Simular amortização extraordinária")
    st.caption("Estimativa sobre o saldo CAIXA na fase de amortização (PRICE, 7% a.a.).")

    st.info(
        "**Leia antes de decidir.** Isto é uma estimativa didática, não a conta "
        "oficial da CAIXA. Dois pontos do seu contrato: (1) a cláusula 1.4 diz que "
        "amortizar/quitar nos primeiros 5 anos obriga a devolver subsídio proporcional "
        "— no seu caso o subsídio declarado é R$ 0, então provavelmente não se aplica, "
        "mas confirme; (2) a amortização só é permitida na fase de amortização "
        "(após set/2029). Para a conta exata, use o simulador da CAIXA ou peça na agência."
    )

    # saldo inicial da amortização = último saldo da fase de obra
    saldo_inicio_amort = FINANCIAMENTO_CAIXA
    for p in caixa:
        if p["fase"] == "amortizacao":
            saldo_inicio_amort = p["saldo_dev"] + p["prestacao"]  # aproxima o saldo pré-1ª parcela
            break

    col1, col2 = st.columns(2)
    with col1:
        saldo = st.number_input(
            "Saldo devedor atual (R$)",
            value=float(round(FINANCIAMENTO_CAIXA, 2)),
            min_value=0.0, step=1000.0,
            help="Comece com o saldo no início da amortização; ajuste conforme for pagando.",
        )
        prest = st.number_input(
            "Prestação mensal (A+J, sem seguro/taxa) (R$)",
            value=1124.39, min_value=0.01, step=10.0,
        )
    with col2:
        modo = st.radio("O que você quer simular",
                        ["Reduzir prazo", "Reduzir prestação", "Combinar os dois"],
                        horizontal=False)

    # Campos de valor dependem do modo escolhido
    if modo == "Combinar os dois":
        cc1, cc2 = st.columns(2)
        with cc1:
            extra_prazo = st.number_input(
                "Valor para reduzir PRAZO (R$)",
                value=25000.0, min_value=0.0, step=1000.0,
            )
        with cc2:
            extra_prest = st.number_input(
                "Valor para reduzir PRESTAÇÃO (R$)",
                value=25000.0, min_value=0.0, step=1000.0,
            )
        extra = extra_prazo + extra_prest
    else:
        extra = st.number_input(
            "Valor da amortização extra (R$)",
            value=10000.0, min_value=0.0, step=1000.0,
        )

    def simular(saldo0, prestacao, juros, extra_amort):
        """Roda PRICE mês a mês. Retorna (n_meses, total_pago, total_juros)."""
        s = saldo0
        meses, total_pago, total_juros = 0, 0.0, 0.0
        # trava de segurança
        while s > 0.005 and meses < 1000:
            j = s * juros
            amort = prestacao - j
            if amort <= 0:
                return None  # prestação não cobre juros → não amortiza
            if amort > s:
                amort = s
                pago_mes = j + amort
            else:
                pago_mes = prestacao
            s -= amort
            total_pago += pago_mes
            total_juros += j
            meses += 1
        return meses, total_pago, total_juros

    def nova_prestacao(saldo_novo, n_rest, i):
        """PRICE: prestação para quitar saldo_novo em n_rest meses."""
        if n_rest <= 0:
            return 0.0
        return saldo_novo * i / (1 - (1 + i) ** (-n_rest))

    base = simular(saldo, prest, JUROS_MENSAL, 0)

    if base is None:
        st.error("A prestação informada não cobre os juros do saldo — reveja os valores.")
    else:
        n0, pago0, juros0 = base

        if modo == "Reduzir prazo":
            novo = simular(max(saldo - extra, 0), prest, JUROS_MENSAL, 0)
            n1, pago1, juros1 = novo

            m1, m2, m3 = st.columns(3)
            m1.metric("Prazo sem amortizar", f"{n0} meses", help=f"≈ {n0/12:.1f} anos")
            m2.metric("Prazo amortizando", f"{n1} meses",
                      delta=f"-{n0 - n1} meses", delta_color="inverse")
            m3.metric("Juros economizados", brl(juros0 - juros1))

            st.markdown(
                f"Aplicando **{brl(extra)}** agora, você encerra o financiamento "
                f"**{n0 - n1} meses** antes (≈ {(n0-n1)/12:.1f} anos) e paga "
                f"**{brl(juros0 - juros1)}** a menos de juros no total."
            )

        elif modo == "Reduzir prestação":
            saldo_novo = max(saldo - extra, 0)
            nova_prest = nova_prestacao(saldo_novo, n0, JUROS_MENSAL)

            m1, m2, m3 = st.columns(3)
            m1.metric("Prestação atual", brl(prest))
            m2.metric("Prestação após amortizar", brl(nova_prest),
                      delta=brl(nova_prest - prest), delta_color="inverse")
            m3.metric("Alívio mensal", brl(prest - nova_prest))

            st.markdown(
                f"Aplicando **{brl(extra)}** e mantendo o prazo de **{n0} meses**, "
                f"a prestação (A+J) cai de {brl(prest)} para **{brl(nova_prest)}** — "
                f"alívio de {brl(prest - nova_prest)} por mês."
            )

        else:  # Combinar os dois
            # ORDEM FIXA: prazo primeiro (sobre saldo cheio, maximiza economia de
            # juros), depois prestação (sobre o saldo e prazo já reduzidos).
            # A ordem importa nos números — por isso é declarada na tela.

            # Passo 1: aplica extra_prazo reduzindo prazo (mantém prestação)
            apos_prazo = simular(max(saldo - extra_prazo, 0), prest, JUROS_MENSAL, 0)
            n1, _, juros1 = apos_prazo
            saldo_apos_prazo = max(saldo - extra_prazo, 0)

            # Passo 2: aplica extra_prest reduzindo prestação, no prazo n1 já encurtado
            saldo_final = max(saldo_apos_prazo - extra_prest, 0)
            nova_prest = nova_prestacao(saldo_final, n1, JUROS_MENSAL)

            st.info(
                "**Ordem aplicada:** primeiro o valor de prazo (sobre o saldo cheio), "
                "depois o valor de prestação (sobre o saldo e prazo já reduzidos). "
                "A ordem afeta o resultado — esta maximiza a economia de juros.",
                icon="ℹ️",
            )

            st.markdown("**Efeito no prazo** (do valor de redução de prazo)")
            m1, m2, m3 = st.columns(3)
            m1.metric("Prazo sem amortizar", f"{n0} meses", help=f"≈ {n0/12:.1f} anos")
            m2.metric("Prazo após amortizar", f"{n1} meses",
                      delta=f"-{n0 - n1} meses", delta_color="inverse")
            m3.metric("Juros economizados", brl(juros0 - juros1))

            st.markdown("**Efeito na prestação** (do valor de redução de prestação)")
            p1, p2, p3 = st.columns(3)
            p1.metric("Prestação atual", brl(prest))
            p2.metric("Prestação após amortizar", brl(nova_prest),
                      delta=brl(nova_prest - prest), delta_color="inverse")
            p3.metric("Alívio mensal", brl(prest - nova_prest))

            st.markdown(
                f"Aplicando **{brl(extra_prazo)}** para prazo e **{brl(extra_prest)}** "
                f"para prestação (total {brl(extra)}): o financiamento encerra "
                f"**{n0 - n1} meses** antes (≈ {(n0-n1)/12:.1f} anos), a prestação cai "
                f"para **{brl(nova_prest)}** (alívio de {brl(prest - nova_prest)}/mês), "
                f"e você economiza **{brl(juros0 - juros1)}** de juros pela redução de prazo."
            )
            st.caption(
                "Nota: a economia de juros mostrada vem da redução de prazo. A redução "
                "de prestação alivia o mês mas, mantendo o prazo, não corta juros — "
                "só redistribui. Por isso a ordem prazo→prestação é a mais econômica."
            )

        st.caption("Não inclui seguro (MIP/DFI) nem tarifa de administração (R$ 25/mês), "
                   "que continuam sendo cobrados. Cálculo em juros nominais, sem correção "
                   "monetária do saldo (TR), que a CAIXA aplica mês a mês.")

# ===========================================================================
# ABA 4 — ANOTAÇÕES
# ===========================================================================
with aba_notas:
    st.subheader("Anotações")
    st.caption("Registre observações datadas: ligações, protocolos, o que foi "
               "combinado, pendências. Num contrato de 35 anos, é a memória que "
               "você vai querer depois e não vai lembrar.")

    with st.form("nova_nota", clear_on_submit=True):
        col_a, col_b = st.columns([1, 2])
        with col_a:
            data_ref = st.date_input("Data do fato", value=date.today(),
                                     format="DD/MM/YYYY")
            tag = st.selectbox("Assunto",
                               ["", "CAIXA", "Integra", "Digimat", "Cartório",
                                "Seguro", "Pagamento", "Outro"])
        with col_b:
            titulo = st.text_input("Título", placeholder="ex: Liguei na CAIXA sobre a taxa CCA")
            texto = st.text_area("Observação",
                                 placeholder="ex: Atendente confirmou que o CCA é "
                                             "remunerado pela CAIXA. Protocolo 20260720.001. "
                                             "Não há taxa devida por mim.")
        salvar = st.form_submit_button("Salvar anotação", type="primary")

    if salvar:
        if titulo.strip() and texto.strip():
            db.add_nota(data_ref.isoformat(), titulo.strip(), texto.strip(),
                        tag or None)
            st.cache_data.clear()
            st.success("Anotação salva.")
            st.rerun()
        else:
            st.warning("Preencha ao menos o título e a observação.")

    st.divider()

    notas = db.get_notas()
    if not notas:
        st.info("Nenhuma anotação ainda. A primeira boa candidata: o protocolo "
                "da ligação que você fez à CAIXA sobre a taxa do CCA.")
    else:
        # filtro por assunto
        tags_existentes = sorted({n["tag"] for n in notas if n["tag"]})
        filtro = st.multiselect("Filtrar por assunto", tags_existentes)
        for n in notas:
            if filtro and n["tag"] not in filtro:
                continue
            data_fmt = datetime.fromisoformat(n["data_ref"]).strftime("%d/%m/%Y")
            tag_txt = f' · `{n["tag"]}`' if n["tag"] else ""
            with st.expander(f'**{data_fmt}** — {n["titulo"]}{tag_txt}'):
                st.write(n["texto"])
                st.caption(f'registrado em {datetime.fromisoformat(n["criado_em"]).strftime("%d/%m/%Y")}')
                if st.button("Excluir", key=f'del_{n["id"]}'):
                    db.del_nota(n["id"])
                    st.cache_data.clear()
                    st.rerun()

# ---------------------------------------------------------------------------
# Rodapé
# ---------------------------------------------------------------------------
st.divider()
st.caption("Controle pessoal · dados dos contratos Integra e CAIXA · "
           "valores da fase de amortização são estimativa; reimporte o CSV oficial "
           "da CAIXA para fidelidade total.")

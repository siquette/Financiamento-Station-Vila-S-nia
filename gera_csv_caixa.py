"""
Gera data/caixa.csv a partir da planilha oficial da CAIXA.

A fase de OBRA (36 linhas) é transcrita EXATAMENTE do PDF oficial —
esses valores não são recalculáveis por fórmula simples (dependem do
cronograma de liberação da obra), então vêm digitados do documento.

A fase de AMORTIZAÇÃO (420 linhas PRICE) segue a prestação fixa de
R$ 1.124,39 informada na planilha. MIP/DFI variam mês a mês; aqui uso
os valores-âncora do PDF e mantenho DFI fixo (R$ 21,37) e TA (R$ 25).
O MIP real decresce com o saldo — para fidelidade total, reimporte o
CSV oficial da CAIXA quando tiver o arquivo. Isto é uma base de trabalho.
"""

import csv
from datetime import date
from pathlib import Path

OUT = Path(__file__).parent / "data" / "caixa.csv"

# Fase de obra: (num, vencimento, prestacao/juros, mip, dfi, tx_adm, encargo, saldo_dev)
# Transcrito da planilha oficial (páginas da fase de obra).
OBRA = [
    (1,  "2026-09-14", 199.89, 19.00, 21.37, 25.00, 265.26, 34976.46),
    (2,  "2026-10-14", 204.02, 19.00, 21.37, 25.00, 269.39, 35685.12),
    (3,  "2026-11-14", 208.16, 19.00, 21.37, 25.00, 273.53, 37102.44),
    (4,  "2026-12-14", 216.43, 19.00, 21.37, 25.00, 281.80, 41354.41),
    (5,  "2027-01-14", 241.23, 19.00, 21.37, 25.00, 306.60, 47023.69),
    (6,  "2027-02-14", 274.30, 19.00, 21.37, 25.00, 339.67, 52692.98),
    (7,  "2027-03-14", 307.37, 19.00, 21.37, 25.00, 372.74, 58362.27),
    (8,  "2027-04-14", 340.44, 19.00, 21.37, 25.00, 405.81, 65448.88),
    (9,  "2027-05-14", 381.78, 19.00, 21.37, 25.00, 447.15, 72535.49),
    (10, "2027-06-14", 423.12, 19.00, 21.37, 25.00, 488.49, 83874.07),
    (11, "2027-07-14", 489.26, 19.00, 21.37, 25.00, 554.63, 90960.68),
    (12, "2027-08-14", 530.60, 19.00, 21.37, 25.00, 595.97, 96629.96),
    (13, "2027-09-14", 563.67, 19.00, 21.37, 25.00, 629.04, 102299.25),
    (14, "2027-10-14", 596.74, 19.00, 21.37, 25.00, 662.11, 107968.54),
    (15, "2027-11-14", 629.81, 19.00, 21.37, 25.00, 695.18, 113637.83),
    (16, "2027-12-14", 662.88, 19.00, 21.37, 25.00, 728.25, 119307.12),
    (17, "2028-01-14", 695.95, 19.00, 21.37, 25.00, 761.32, 124976.40),
    (18, "2028-02-14", 729.02, 19.00, 21.37, 25.00, 794.39, 129228.37),
    (19, "2028-03-14", 753.83, 19.00, 21.37, 25.00, 819.20, 133480.34),
    (20, "2028-04-14", 778.63, 19.00, 21.37, 25.00, 844.00, 137732.30),
    (21, "2028-05-14", 803.43, 19.00, 21.37, 25.00, 868.80, 141984.27),
    (22, "2028-06-14", 828.24, 19.00, 21.37, 25.00, 893.61, 146236.23),
    (23, "2028-07-14", 853.04, 19.00, 21.37, 25.00, 918.41, 150488.20),
    (24, "2028-08-14", 877.84, 19.00, 21.37, 25.00, 943.21, 154740.17),
    (25, "2028-09-14", 902.65, 19.00, 21.37, 25.00, 968.02, 157574.81),
    (26, "2028-10-14", 919.18, 19.00, 21.37, 25.00, 984.55, 160409.45),
    (27, "2028-11-14", 935.72, 19.00, 21.37, 25.00, 1001.09, 161826.78),
    (28, "2028-12-14", 943.98, 19.00, 21.37, 25.00, 1009.35, 163244.10),
    (29, "2029-01-14", 952.25, 19.00, 21.37, 25.00, 1017.62, 164661.42),
    (30, "2029-02-14", 960.52, 19.00, 21.37, 25.00, 1025.89, 165370.08),
    (31, "2029-03-14", 964.65, 19.00, 21.37, 25.00, 1030.02, 166078.74),
    (32, "2029-04-14", 968.79, 19.00, 21.37, 25.00, 1034.16, 166787.40),
    (33, "2029-05-14", 972.92, 19.00, 21.37, 25.00, 1038.29, 167496.06),
    (34, "2029-06-14", 977.06, 19.00, 21.37, 25.00, 1042.43, 168204.72),
    (35, "2029-07-14", 981.19, 19.00, 21.37, 25.00, 1046.56, 168913.39),
    (36, "2029-08-14", 985.32, 19.00, 21.37, 25.00, 1050.69, 176000.00),
]

# Âncoras da fase de amortização, direto do PDF (prestação fixa R$ 1.124,39).
AMORT_1 = (1, "2029-09-14", 1124.39, 25.33, 21.37, 25.00, 1196.09, 175902.28)


def next_month(d: date) -> date:
    y, m = d.year, d.month
    m += 1
    if m > 12:
        m = 1
        y += 1
    return date(y, m, 14)


def build():
    rows = []
    for (num, venc, prest, mip, dfi, ta, enc, saldo) in OBRA:
        rows.append(dict(num=num, fase="obra", vencimento=venc, prestacao=prest,
                         mip=mip, dfi=dfi, tx_adm=ta, encargo=enc, saldo_dev=saldo))

    # Amortização: 420 parcelas PRICE. Prestação fixa; saldo decresce.
    # Aproximação de trabalho: MIP ~ proporcional ao saldo (âncora do PDF),
    # DFI e TA fixos. Reimporte o CSV oficial para exatidão total.
    prest = 1124.39
    dfi = 21.37
    ta = 25.00
    saldo = 176000.00
    taxa = 0.005833  # 0,5833% a.m. nominal
    venc = date(2029, 9, 14)
    mip_ref = 25.33          # MIP na parcela 1 de amort (âncora PDF)
    saldo_ref = 176000.00
    for n in range(1, 421):
        juros = saldo * taxa
        amort = prest - juros
        saldo_novo = max(0.0, saldo - amort)
        mip = round(mip_ref * (saldo / saldo_ref), 2)
        encargo = round(prest + mip + dfi + ta, 2)
        rows.append(dict(num=36 + n, fase="amortizacao",
                         vencimento=venc.isoformat(),
                         prestacao=round(prest, 2), mip=mip, dfi=dfi, tx_adm=ta,
                         encargo=encargo, saldo_dev=round(saldo_novo, 2)))
        saldo = saldo_novo
        venc = next_month(venc)
        if saldo <= 0:
            break

    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["num", "fase", "vencimento", "prestacao",
                                          "mip", "dfi", "tx_adm", "encargo", "saldo_dev"])
        w.writeheader()
        w.writerows(rows)
    print(f"Gerado {OUT} com {len(rows)} linhas.")


if __name__ == "__main__":
    build()

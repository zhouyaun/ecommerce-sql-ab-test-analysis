"""E-commerce SQL + A/B test analysis (UCI Online Retail II).

Run from the project root:  python src/analysis.py
- Downloads the raw workbook into data/raw/ if it is not cached
  (see src/download_data.py; raw data and the SQLite file are local
  only and git-ignored).
- Cleans invoice lines with explicit flags, loads them into a local
  SQLite database, runs every query in sql/queries.sql and writes
  small aggregate CSVs, SVG charts and outputs/summary.json.
- Runs the simulated A/B test method demo in src/ab_test.py
  (模拟数据方法演示 -- not a real experiment).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ab_test import run_ab_test          # noqa: E402
from download_data import download       # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB_PATH = ROOT / "data" / "retail.db"    # local only, git-ignored

# Stock codes that are not merchandise: postage, fees, manual entries,
# discounts, gift cards, test rows, bad-debt adjustments, etc.
NONPRODUCT_CODES = {"POST", "DOT", "M", "C2", "D", "S", "B", "BANK CHARGES",
                    "AMAZONFEE", "ADJUST", "CRUK", "PADS"}
NONPRODUCT_PREFIXES = ("gift_", "TEST", "DCGS")

# The source has no category field. This coarse keyword mapping on the
# product description is a documented heuristic for contribution
# analysis only -- "Other 其他" is expected to stay large.
CATEGORY_RULES = [
    ("Christmas 圣诞", ["CHRISTMAS", "XMAS", "SANTA", "REINDEER", "SNOWMAN"]),
    ("Heart 爱心", ["HEART"]),
    ("Bags & purses 包袋", ["BAG", "PURSE", "WALLET", "TOTE"]),
    ("Candles & lights 蜡烛灯具", ["CANDLE", "LIGHT", "LAMP", "LANTERN", "TEALIGHT"]),
    ("Kitchen & tableware 厨具餐具",
     ["MUG", "CUP", "PLATE", "BOWL", "TEAPOT", "KITCHEN", "CAKE", "BAKING",
      "JAR", "BOTTLE", "GLASS"]),
    ("Cards & stationery 卡片文具",
     ["CARD", "NOTEBOOK", "PENCIL", "PEN ", "PAPER", "STICKER", "WRAP"]),
    ("Boxes & storage 盒子收纳", ["BOX", "TIN", "STORAGE", "BASKET", "DRAWER"]),
    ("Garden & outdoor 花园户外", ["GARDEN", "PLANT", "FLOWER", "BIRD", "WATERING"]),
    ("Toys & games 玩具", ["TOY", "GAME", "DOLL", "PUZZLE", "TEDDY"]),
    ("Home decor 家居装饰",
     ["CLOCK", "MIRROR", "FRAME", "CUSHION", "DOORMAT", "SIGN", "HOOK",
      "HANGER", "PHOTO"]),
]


def categorise(description: str) -> str:
    # Word-boundary matching avoids false hits such as TIN in BUNTING.
    text = str(description).upper()
    for label, keywords in CATEGORY_RULES:
        if any(re.search(rf"\b{re.escape(k.strip())}\b", text)
               for k in keywords):
            return label
    return "Other 其他"


def load_and_clean(xlsx: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (cleaned fact table, cleaning-audit table)."""
    sheets = pd.read_excel(xlsx, sheet_name=None,
                           dtype={"Invoice": str, "StockCode": str})
    df = pd.concat(sheets.values(), ignore_index=True)
    audit = [("raw_lines 原始行数", len(df))]

    df = df.rename(columns={"Invoice": "invoice", "StockCode": "stock_code",
                            "Description": "description", "Quantity": "quantity",
                            "InvoiceDate": "invoice_date", "Price": "price",
                            "Customer ID": "customer_id", "Country": "country"})
    df["invoice"] = df["invoice"].str.strip()
    df["stock_code"] = df["stock_code"].str.strip()
    df["description"] = df["description"].fillna("").str.strip()
    df["country"] = df["country"].fillna("Unknown").str.strip()
    df["amount"] = (df["quantity"] * df["price"]).round(2)

    # Exact duplicates (all 8 source fields identical, incl. timestamp)
    # are dropped: they are heavily concentrated in Dec-2010, which
    # points to an extract duplication rather than split invoice lines.
    # Keeping them would inflate GMV by roughly GBP 0.47m (see README).
    dup_mask = df.duplicated(subset=["invoice", "stock_code", "description",
                                     "quantity", "invoice_date", "price",
                                     "customer_id", "country"])
    audit.append(("exact_duplicates_removed 完全重复行删除", int(dup_mask.sum())))
    df = df.loc[~dup_mask].reset_index(drop=True)
    audit.append(("rows_after_dedup 去重后行数", len(df)))

    # --- cleaning flags (kept as columns so SQL can audit every rule) ---
    df["is_cancelled"] = df["invoice"].str.startswith("C", na=False)
    df["is_nonproduct"] = (
        df["stock_code"].isin(NONPRODUCT_CODES)
        | df["stock_code"].str.startswith(NONPRODUCT_PREFIXES, na=False))
    df["is_valid_sale"] = (~df["is_cancelled"] & ~df["is_nonproduct"]
                           & (df["quantity"] > 0) & (df["price"] > 0))

    audit += [
        ("cancelled_invoice_lines 取消单行数 (Invoice 以 C 开头)",
         int(df["is_cancelled"].sum())),
        ("negative_quantity_lines 负数量行数", int((df["quantity"] < 0).sum())),
        ("nonpositive_price_lines 价格<=0 行数", int((df["price"] <= 0).sum())),
        ("nonproduct_lines 非商品行数 (邮费/手续费/手工调整等)",
         int(df["is_nonproduct"].sum())),
        ("missing_customer_id_lines CustomerID 缺失行数",
         int(df["customer_id"].isna().sum())),
        ("missing_description_lines Description 缺失行数",
         int((df["description"] == "").sum())),
        ("valid_sale_lines 有效销售行数 (GMV 口径)",
         int(df["is_valid_sale"].sum())),
    ]
    for col in ["is_cancelled", "is_nonproduct", "is_valid_sale"]:
        df[col] = df[col].astype(int)
    df["invoice_date"] = df["invoice_date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    audit_df = pd.DataFrame(audit, columns=["item", "rows"])
    audit_df["share_of_raw_pct"] = (100 * audit_df["rows"] / audit[0][1]).round(2)
    return df, audit_df


def build_dimensions(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    valid = df[df["is_valid_sale"] == 1]
    # Modal (most frequent) description per SKU.
    desc = (valid[valid["description"] != ""]
            .groupby(["stock_code", "description"]).size()
            .reset_index(name="n").sort_values("n", ascending=False)
            .drop_duplicates("stock_code")[["stock_code", "description"]])
    dim_product = desc.copy()
    dim_product["category"] = dim_product["description"].map(categorise)
    # SKUs that only appear on non-valid lines still need a dim row.
    missing = set(df["stock_code"]) - set(dim_product["stock_code"])
    if missing:
        extra = pd.DataFrame({"stock_code": sorted(missing),
                              "description": "", "category": "Other 其他"})
        dim_product = pd.concat([dim_product, extra], ignore_index=True)

    cust = valid.dropna(subset=["customer_id"])
    dim_customer = (cust.groupby("customer_id")
                    .agg(home_country=("country",
                                       lambda s: s.mode().iat[0]),
                         first_order_date=("invoice_date", "min"),
                         last_order_date=("invoice_date", "max"))
                    .reset_index())
    dim_customer["customer_id"] = dim_customer["customer_id"].astype(int)
    return dim_product, dim_customer


def run_sql(df, dim_product, dim_customer) -> dict[str, pd.DataFrame]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    fact = df.copy()
    fact["customer_id"] = fact["customer_id"].astype("Int64")
    with sqlite3.connect(DB_PATH) as conn:
        fact.to_sql("transactions_clean", conn, index=False)
        dim_product.to_sql("dim_product", conn, index=False)
        dim_customer.to_sql("dim_customer", conn, index=False)
        # Indexes on join keys are essential: without one on
        # dim_product.stock_code the category/product JOINs degrade
        # into a ~1M x 5k nested loop.
        conn.execute("CREATE INDEX idx_t_valid ON transactions_clean"
                     "(is_valid_sale, invoice_date)")
        conn.execute("CREATE INDEX idx_t_cust ON transactions_clean"
                     "(customer_id)")
        conn.execute("CREATE INDEX idx_t_stock ON transactions_clean"
                     "(stock_code)")
        conn.execute("CREATE UNIQUE INDEX idx_dim_product_stock "
                     "ON dim_product(stock_code)")
        conn.execute("CREATE UNIQUE INDEX idx_dim_customer_id "
                     "ON dim_customer(customer_id)")
        sql_text = (ROOT / "sql" / "queries.sql").read_text(encoding="utf-8")
        parts = re.split(r"--\s*name:\s*(\w+)\s*\n", sql_text)
        results = {}
        for name, query in zip(parts[1::2], parts[2::2]):
            # Strip comment lines, keep the single SELECT statement.
            stmt = "\n".join(l for l in query.splitlines()
                             if not l.strip().startswith("--")).strip()
            stmt = stmt.rstrip(";")
            results[name] = pd.read_sql_query(stmt, conn)
            print(f"[sql] {name}: {len(results[name])} rows")
    return results


# ---------------------------------------------------------------- charts
def svg_bar_chart(labels, values, title, path, colour="#4C78A8",
                  value_fmt="{:,.0f}"):
    w, h, pad_l, pad_b, pad_t = 880, 380, 70, 64, 44
    vmax = max(values) * 1.12 or 1
    bw = (w - pad_l - 20) / len(values)
    bars, texts = [], []
    for i, (lab, val) in enumerate(zip(labels, values)):
        bh = (h - pad_b - pad_t) * val / vmax
        x, y = pad_l + i * bw + bw * 0.15, h - pad_b - bh
        bars.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw*0.7:.1f}" '
                    f'height="{bh:.1f}" fill="{colour}"/>')
        texts.append(f'<text x="{x+bw*0.35:.1f}" y="{y-5:.1f}" font-size="10" '
                     f'text-anchor="middle" fill="#333">{value_fmt.format(val)}</text>')
        texts.append(f'<text x="{x+bw*0.35:.1f}" y="{h-pad_b+16:.1f}" font-size="10" '
                     f'text-anchor="middle" fill="#333" '
                     f'transform="rotate(-35 {x+bw*0.35:.1f} {h-pad_b+16:.1f})">{lab}</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'font-family="sans-serif"><rect width="100%" height="100%" fill="white"/>'
           f'<text x="{w/2}" y="26" font-size="16" font-weight="bold" '
           f'text-anchor="middle" fill="#222">{title}</text>'
           f'<line x1="{pad_l}" y1="{h-pad_b}" x2="{w-10}" y2="{h-pad_b}" stroke="#999"/>'
           + "".join(bars) + "".join(texts) + "</svg>")
    path.write_text(svg, encoding="utf-8")


def svg_ab_chart(ab: dict, path: Path):
    pm = ab["primary_metric"]
    rates = [pm["control_rate"] * 100, pm["treatment_rate"] * 100]
    # 95% CI half-width per arm (normal approx on each proportion).
    halves = []
    for rate, n in [(pm["control_rate"], ab["randomisation_checks"]["n_control"]),
                    (pm["treatment_rate"], ab["randomisation_checks"]["n_treatment"])]:
        halves.append(1.96 * np.sqrt(rate * (1 - rate) / n) * 100)
    labels = ["Control 对照组", "Treatment 实验组"]
    w, h = 560, 360
    vmax = max(rates) * 1.35
    elems = []
    for i, (lab, val, half) in enumerate(zip(labels, rates, halves)):
        x = 150 + i * 220
        bh = 230 * val / vmax
        y = 290 - bh
        err = 230 * half / vmax
        elems.append(f'<rect x="{x}" y="{y:.1f}" width="110" height="{bh:.1f}" '
                     f'fill="{"#B0B0B0" if i == 0 else "#4C78A8"}"/>')
        elems.append(f'<line x1="{x+55}" y1="{y-err:.1f}" x2="{x+55}" '
                     f'y2="{y+err:.1f}" stroke="#222" stroke-width="2"/>')
        elems.append(f'<text x="{x+55}" y="{y-err-8:.1f}" font-size="13" '
                     f'text-anchor="middle" fill="#222">{val:.2f}%</text>')
        elems.append(f'<text x="{x+55}" y="315" font-size="13" '
                     f'text-anchor="middle" fill="#333">{lab}</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'font-family="sans-serif"><rect width="100%" height="100%" fill="white"/>'
           f'<text x="{w/2}" y="30" font-size="15" font-weight="bold" '
           f'text-anchor="middle" fill="#222">A/B conversion rate with 95% CI '
           f'(模拟数据)</text>'
           f'<line x1="60" y1="290" x2="520" y2="290" stroke="#999"/>'
           + "".join(elems) + "</svg>")
    path.write_text(svg, encoding="utf-8")


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-download", action="store_true",
                    help="fail instead of downloading if raw data is absent")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    xlsx = ROOT / "data" / "raw" / "online_retail_II.xlsx"
    if not xlsx.exists():
        if args.no_download:
            raise SystemExit(f"Raw data not found: {xlsx}. "
                             "Run: python src/download_data.py")
        xlsx = download()
    print(f"[data] {xlsx}")

    df, audit = load_and_clean(xlsx)
    dim_product, dim_customer = build_dimensions(df)
    results = run_sql(df, dim_product, dim_customer)

    audit.to_csv(OUT / "cleaning_audit.csv", index=False, encoding="utf-8")
    for name, frame in results.items():
        frame.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8")

    monthly = results["monthly_gmv"]
    svg_bar_chart(monthly["month"].tolist(), monthly["gmv_gbp"].tolist(),
                  "Monthly GMV (GBP) — Dec 2011 is partial (to 9 Dec)",
                  OUT / "monthly_gmv.svg")
    rfm = results["rfm_segments"]
    svg_bar_chart(rfm["segment"].tolist(), rfm["total_monetary_gbp"].tolist(),
                  "RFM segment monetary total (GBP)", OUT / "rfm_segments.svg",
                  colour="#54A24B")

    ab_summary, balance = run_ab_test()
    pd.DataFrame(balance).to_csv(OUT / "ab_covariate_balance.csv",
                                 index=False, encoding="utf-8")
    pd.DataFrame([{
        "group": "control",
        "n": ab_summary["randomisation_checks"]["n_control"],
        "conversions": ab_summary["primary_metric"]["control_conversions"],
        "conversion_rate": ab_summary["primary_metric"]["control_rate"],
    }, {
        "group": "treatment",
        "n": ab_summary["randomisation_checks"]["n_treatment"],
        "conversions": ab_summary["primary_metric"]["treatment_conversions"],
        "conversion_rate": ab_summary["primary_metric"]["treatment_rate"],
    }]).to_csv(OUT / "ab_primary_metric.csv", index=False, encoding="utf-8")
    svg_ab_chart(ab_summary, OUT / "ab_conversion.svg")

    kpi = results["overall_kpi"].iloc[0].to_dict()
    repeat = results["repeat_purchase"]
    repeat_rate = float(repeat.loc[repeat["order_band"] != "1 order",
                                   "customer_share_pct"].sum())
    summary = {
        "dataset": {
            "name": "UCI Online Retail II",
            "citation": "Chen, D. (2012). Online Retail II [Dataset]. "
                        "UCI Machine Learning Repository. "
                        "https://doi.org/10.24432/C5CG6D",
            "licence": "CC BY 4.0",
            "period": "2009-12-01 to 2011-12-09",
            "currency": "GBP",
        },
        "cleaning_audit": audit.to_dict("records"),
        "kpi": {k: (float(v) if isinstance(v, (np.floating, np.integer))
                    else v) for k, v in kpi.items()},
        "repeat_customer_rate_pct": round(repeat_rate, 1),
        "ab_test_simulated": ab_summary,
    }
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[done] outputs written to {OUT}")
    print(json.dumps(summary["kpi"], ensure_ascii=False, indent=2))
    print("[ab] primary:", ab_summary["primary_metric"])
    print("[ab] decision:", ab_summary["decision"]["recommendation"])


if __name__ == "__main__":
    main()

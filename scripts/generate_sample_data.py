"""Generate the two sample datasets (deterministic, synthetic, no licence issues).

Each generator first builds the *true* records, then produces a deliberately messy CSV
from them (stray spaces, mixed date formats, "$1,299.00" prices, duplicates, blanks).
Because the truth is known, the tests can check that the cleaning job recovers it.

    python scripts/generate_sample_data.py
"""

from __future__ import annotations

import calendar
import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "samples"

# --------------------------------------------------------------------------- e-commerce

CATALOGUE = {
    "Electronics": [("Wireless Headphones", 89.0), ("Smartwatch", 199.0), ("Laptop", 1299.0), ("Bluetooth Speaker", 49.0)],
    "Clothing": [("T-Shirt", 15.0), ("Jeans", 45.0), ("Jacket", 110.0), ("Sneakers", 75.0)],
    "Home & Kitchen": [("Blender", 60.0), ("Coffee Maker", 95.0), ("Cookware Set", 140.0), ("Air Fryer", 120.0)],
    "Books": [("Novel", 12.0), ("Cookbook", 28.0), ("Textbook", 70.0)],
    "Sports": [("Yoga Mat", 25.0), ("Dumbbell Set", 85.0), ("Tennis Racket", 130.0)],
}
CATEGORY_WEIGHTS = [26, 28, 20, 14, 12]
REGIONS = ["North", "South", "East", "West"]
REGION_WEIGHTS = [31, 27, 18, 24]
PAYMENTS = ["Credit Card", "Debit Card", "UPI", "PayPal", "Cash on Delivery"]
PAYMENT_WEIGHTS = [32, 21, 25, 13, 9]
STATUSES = ["Delivered", "Cancelled", "Returned", "Shipped"]
STATUS_WEIGHTS = [80, 8, 7, 5]
MONTH_WEIGHTS = [7, 6, 7, 7, 8, 7, 8, 8, 9, 10, 13, 16]

ECOMMERCE_HEADER = {
    "order_id": "Order ID",
    "order_date": "Order Date",
    "customer_id": "Customer ID",
    "region": "Region ",
    "category": "Category",
    "product": "Product",
    "quantity": "Quantity",
    "unit_price": "Unit Price",
    "discount_pct": "Discount %",
    "revenue": "Revenue",
    "payment_method": "Payment Method",
    "order_status": "Order Status",
    "rating": "Rating",
}


def ecommerce_truth(n: int = 4000, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        month = rng.choices(range(1, 13), weights=MONTH_WEIGHTS)[0]
        order_date = date(2025, month, rng.randint(1, calendar.monthrange(2025, month)[1]))
        category = rng.choices(list(CATALOGUE), weights=CATEGORY_WEIGHTS)[0]
        product, base_price = rng.choice(CATALOGUE[category])
        quantity = rng.choices([1, 2, 3, 4, 5], weights=[55, 22, 12, 7, 4])[0]
        unit_price = round(base_price * rng.uniform(0.9, 1.1), 2)
        discount = rng.choices([0, 5, 10, 15, 20], weights=[50, 18, 17, 9, 6])[0]
        status = rng.choices(STATUSES, weights=STATUS_WEIGHTS)[0]
        rating = None
        if status in ("Delivered", "Returned") and rng.random() > 0.12:
            weights = [4, 6, 14, 38, 38] if status == "Delivered" else [28, 30, 22, 12, 8]
            rating = rng.choices([1, 2, 3, 4, 5], weights=weights)[0]
        rows.append(
            {
                "order_id": f"ORD-{10001 + i}",
                "order_date": order_date,
                "customer_id": f"C{int(rng.triangular(1, 900, 1)):04d}",
                "region": rng.choices(REGIONS, weights=REGION_WEIGHTS)[0],
                "category": category,
                "product": product,
                "quantity": quantity,
                "unit_price": unit_price,
                "discount_pct": discount,
                "revenue": round(quantity * unit_price * (1 - discount / 100), 2),
                "payment_method": rng.choices(PAYMENTS, weights=PAYMENT_WEIGHTS)[0],
                "order_status": status,
                "rating": rating,
            }
        )
    return rows


def _messy_text(value: str, rng: random.Random, rate: float) -> str:
    if rng.random() >= rate:
        return value
    return rng.choice([value.lower(), value.upper(), f"  {value} ", f"{value} "])


def ecommerce_messy(rows: list[dict], seed: int = 7, duplicates: int = 25) -> list[dict]:
    rng = random.Random(seed)
    messy = []
    for row in rows:
        out = {key: ("" if value is None else str(value)) for key, value in row.items()}
        if rng.random() < 0.10:
            out["order_date"] = row["order_date"].strftime("%d/%m/%Y")
        out["region"] = _messy_text(row["region"], rng, 0.04)
        out["category"] = _messy_text(row["category"], rng, 0.03)
        if rng.random() < 0.10:
            out["unit_price"] = f"${row['unit_price']:,.2f}"
        if row["rating"] is None:
            out["rating"] = rng.choice(["", "N/A"])
        messy.append(out)
    for source in rng.sample(range(len(messy)), duplicates):
        messy.insert(rng.randrange(len(messy)), dict(messy[source]))
    return messy


# --------------------------------------------------------------------------- telecom churn

TELECOM_HEADER = {
    "customer_id": "customerID",
    "gender": "gender",
    "senior_citizen": "SeniorCitizen",
    "partner": "Partner",
    "tenure_months": "Tenure Months",
    "contract": "Contract",
    "internet_service": "InternetService",
    "payment_method": "PaymentMethod",
    "monthly_charges": "MonthlyCharges",
    "total_charges": "TotalCharges",
    "signup_date": "SignupDate",
    "churn": "Churn",
}
SNAPSHOT = date(2025, 12, 31)


def telecom_truth(n: int = 3000, seed: int = 2024) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        contract = rng.choices(["Month-to-month", "One year", "Two year"], weights=[55, 22, 23])[0]
        if contract == "Month-to-month":
            tenure = int(rng.triangular(0, 72, 2))
        elif contract == "One year":
            tenure = int(rng.triangular(0, 72, 36))
        else:
            tenure = int(rng.triangular(0, 73, 66))
        internet = rng.choices(["Fiber optic", "DSL", "No internet"], weights=[44, 35, 21])[0]
        base = {"Fiber optic": 85.0, "DSL": 58.0, "No internet": 21.0}[internet]
        monthly = round(base + rng.uniform(-8, 22), 2)
        payment = rng.choices(
            ["Electronic check", "Mailed check", "Bank transfer", "Credit card"], weights=[34, 22, 22, 22]
        )[0]
        senior = 1 if rng.random() < 0.16 else 0

        risk = {"Month-to-month": 0.38, "One year": 0.11, "Two year": 0.03}[contract]
        risk += 0.12 if internet == "Fiber optic" else 0.0
        risk += 0.10 if payment == "Electronic check" else 0.0
        risk += 0.05 if senior else 0.0
        risk += 0.12 if tenure < 6 else (-0.08 if tenure > 36 else 0.0)

        rows.append(
            {
                "customer_id": f"T-{i + 1:05d}",
                "gender": rng.choice(["Female", "Male"]),
                "senior_citizen": senior,
                "partner": rng.random() < 0.48,
                "tenure_months": tenure,
                "contract": contract,
                "internet_service": internet,
                "payment_method": payment,
                "monthly_charges": monthly,
                "total_charges": None if tenure == 0 else round(monthly * tenure * rng.uniform(0.96, 1.04), 2),
                "signup_date": SNAPSHOT - timedelta(days=int(tenure * 30.44) + rng.randint(0, 27)),
                "churn": rng.random() < min(max(risk, 0.01), 0.9),
            }
        )
    return rows


def telecom_messy(rows: list[dict], seed: int = 11, duplicates: int = 15) -> list[dict]:
    rng = random.Random(seed)
    messy = []
    for row in rows:
        out = {key: ("" if value is None else str(value)) for key, value in row.items()}
        out["partner"] = "Yes" if row["partner"] else "No"
        out["churn"] = "Yes" if row["churn"] else "No"
        out["gender"] = _messy_text(row["gender"], rng, 0.03)
        out["contract"] = _messy_text(row["contract"], rng, 0.03)
        if row["total_charges"] is None:
            out["total_charges"] = " "
        messy.append(out)
    for source in rng.sample(range(len(messy)), duplicates):
        messy.insert(rng.randrange(len(messy)), dict(messy[source]))
    return messy


# --------------------------------------------------------------------------- output


def write_csv(path: Path, header: dict[str, str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header.values())
        writer.writerows([row[key] for key in header] for row in rows)


def main() -> None:
    write_csv(OUT_DIR / "ecommerce_orders.csv", ECOMMERCE_HEADER, ecommerce_messy(ecommerce_truth()))
    write_csv(OUT_DIR / "telecom_churn.csv", TELECOM_HEADER, telecom_messy(telecom_truth()))
    for path in sorted(OUT_DIR.glob("*.csv")):
        print(f"{path.name}: {path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()

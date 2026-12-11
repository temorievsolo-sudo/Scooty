import json
import os
import threading
from datetime import datetime
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, abort

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "scooty-local-secret")
DATA_FILE = Path(os.environ.get("DATA_FILE", "data/scooty.json"))
DATA_LOCK = threading.Lock()


def now_text():
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def load_data():
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

    if not DATA_FILE.exists():
        data = {
            "scooters": [],
            "rentals": [],
            "next_scooter_id": 1,
            "next_rental_id": 1
        }
        save_data(data)
        return data

    try:
        with DATA_FILE.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (json.JSONDecodeError, OSError):
        data = {
            "scooters": [],
            "rentals": [],
            "next_scooter_id": 1,
            "next_rental_id": 1
        }

    data.setdefault("scooters", [])
    data.setdefault("rentals", [])
    data.setdefault("next_scooter_id", 1)
    data.setdefault("next_rental_id", 1)

    return data


def save_data(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

    temp_file = DATA_FILE.with_suffix(".tmp")

    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)

    temp_file.replace(DATA_FILE)


def scooter_by_id(data, scooter_id):
    return next(
        (s for s in data["scooters"] if s["id"] == scooter_id),
        None
    )


@app.context_processor
def common_values():
    return {"year": datetime.now().year}


@app.get("/")
def index():
    data = load_data()

    active_scooter_ids = {
        r["scooter_id"]
        for r in data["rentals"]
        if r["status"] == "В процессе"
    }

    scooters = []

    for scooter in data["scooters"]:
        item = dict(scooter)

        item["is_rented"] = item["id"] in active_scooter_ids

        item["is_available"] = (
            item["condition"] == "Исправен"
            and not item["is_rented"]
        )

        item["active_rental"] = next(
            (
                r for r in data["rentals"]
                if r["scooter_id"] == item["id"]
                and r["status"] == "В процессе"
            ),
            None
        )

        scooters.append(item)

    available = sum(1 for s in scooters if s["is_available"])
    rented = sum(1 for s in scooters if s["is_rented"])
    broken = sum(
        1 for s in scooters
        if s["condition"] == "Неисправен"
    )

    return render_template(
        "index.html",
        scooters=scooters,
        available=available,
        rented=rented,
        broken=broken
    )


@app.route("/scooters/new", methods=["GET", "POST"])
def scooter_new():
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        model = request.form.get("model", "").strip()
        condition = request.form.get("condition", "Исправен")
        notes = request.form.get("notes", "").strip()

        data = load_data()

        if not code or not model:
            flash("Заполни инвентарный номер и модель.", "error")

        elif condition not in ("Исправен", "Неисправен"):
            flash("Некорректное состояние.", "error")

        elif any(
            s["code"].lower() == code.lower()
            for s in data["scooters"]
        ):
            flash("Такой инвентарный номер уже есть.", "error")

        else:
            with DATA_LOCK:
                data = load_data()

                scooter_id = data["next_scooter_id"]
                data["next_scooter_id"] += 1

                data["scooters"].append({
                    "id": scooter_id,
                    "code": code,
                    "model": model,
                    "condition": condition,
                    "notes": notes,
                    "created_at": now_text()
                })

                save_data(data)

            flash("Самокат добавлен.", "success")
            return redirect(url_for("index"))

    return render_template(
        "scooter_form.html",
        scooter=None,
        page_title="Новый самокат"
    )


@app.route("/scooters/<int:scooter_id>/edit", methods=["GET", "POST"])
def scooter_edit(scooter_id):
    data = load_data()
    scooter = scooter_by_id(data, scooter_id)

    if scooter is None:
        abort(404)

    if request.method == "POST":
        code = request.form.get("code", "").strip()
        model = request.form.get("model", "").strip()
        condition = request.form.get("condition", "Исправен")
        notes = request.form.get("notes", "").strip()

        data = load_data()
        scooter = scooter_by_id(data, scooter_id)

        if not code or not model:
            flash("Заполни инвентарный номер и модель.", "error")

        elif condition not in ("Исправен", "Неисправен"):
            flash("Некорректное состояние.", "error")

        elif any(
            s["id"] != scooter_id
            and s["code"].lower() == code.lower()
            for s in data["scooters"]
        ):
            flash("Такой инвентарный номер уже есть.", "error")

        else:
            active = any(
                r["scooter_id"] == scooter_id
                and r["status"] == "В процессе"
                for r in data["rentals"]
            )

            if condition == "Неисправен" and active:
                flash(
                    "Нельзя отметить неисправным самокат с активной арендой.",
                    "error"
                )

            else:
                scooter.update({
                    "code": code,
                    "model": model,
                    "condition": condition,
                    "notes": notes
                })

                with DATA_LOCK:
                    save_data(data)

                flash("Изменения сохранены.", "success")
                return redirect(url_for("index"))

    return render_template(
        "scooter_form.html",
        scooter=scooter,
        page_title="Изменить самокат"
    )


@app.post("/scooters/<int:scooter_id>/delete")
def scooter_delete(scooter_id):
    with DATA_LOCK:
        data = load_data()
        scooter = scooter_by_id(data, scooter_id)

        if scooter is None:
            abort(404)

        active = any(
            r["scooter_id"] == scooter_id
            and r["status"] == "В процессе"
            for r in data["rentals"]
        )

        if active:
            flash("Сначала заверши или отмени аренду.", "error")

        else:
            data["scooters"] = [
                s for s in data["scooters"]
                if s["id"] != scooter_id
            ]

            save_data(data)
            flash("Самокат удалён.", "success")

    return redirect(url_for("index"))


@app.post("/scooters/<int:scooter_id>/condition")
def scooter_condition(scooter_id):
    with DATA_LOCK:
        data = load_data()
        scooter = scooter_by_id(data, scooter_id)

        if scooter is None:
            abort(404)

        active = any(
            r["scooter_id"] == scooter_id
            and r["status"] == "В процессе"
            for r in data["rentals"]
        )

        if scooter["condition"] == "Исправен" and active:
            flash("Сначала заверши или отмени аренду.", "error")

        else:
            scooter["condition"] = (
                "Неисправен"
                if scooter["condition"] == "Исправен"
                else "Исправен"
            )

            save_data(data)
            flash("Состояние самоката обновлено.", "success")

    return redirect(url_for("index"))


@app.post("/rentals/<int:scooter_id>/start")
def rental_start(scooter_id):
    with DATA_LOCK:
        data = load_data()
        scooter = scooter_by_id(data, scooter_id)

        if scooter is None:
            abort(404)

        active = any(
            r["scooter_id"] == scooter_id
            and r["status"] == "В процессе"
            for r in data["rentals"]
        )

        if scooter["condition"] != "Исправен":
            flash(
                "Неисправный самокат нельзя отправить в аренду.",
                "error"
            )

        elif active:
            flash("Этот самокат уже арендуют.", "error")

        else:
            rental_id = data["next_rental_id"]
            data["next_rental_id"] += 1

            data["rentals"].append({
                "id": rental_id,
                "scooter_id": scooter_id,
                "started_at": now_text(),
                "ended_at": None,
                "status": "В процессе"
            })

            save_data(data)
            flash("Аренда начата.", "success")

    return redirect(url_for("index"))


def close_rental(rental_id, status):
    with DATA_LOCK:
        data = load_data()

        rental = next(
            (r for r in data["rentals"] if r["id"] == rental_id),
            None
        )

        if rental is None:
            abort(404)

        if rental["status"] == "В процессе":
            rental["status"] = status
            rental["ended_at"] = now_text()
            save_data(data)


@app.post("/rentals/<int:rental_id>/finish")
def rental_finish(rental_id):
    close_rental(rental_id, "Завершена")

    flash("Аренда завершена.", "success")

    return redirect(url_for("history"))


@app.post("/rentals/<int:rental_id>/cancel")
def rental_cancel(rental_id):
    close_rental(rental_id, "Отменена")

    flash("Аренда отменена.", "success")

    return redirect(url_for("history"))


@app.get("/history")
def history():
    data = load_data()

    scooters = {
        s["id"]: s
        for s in data["scooters"]
    }

    rentals = []

    for rental in sorted(
        data["rentals"],
        key=lambda r: r["id"],
        reverse=True
    ):
        scooter = scooters.get(rental["scooter_id"], {})

        item = dict(rental)
        item["code"] = scooter.get("code", "Удалённый самокат")
        item["model"] = scooter.get("model", "")

        rentals.append(item)

    return render_template(
        "history.html",
        rentals=rentals
    )


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=True
    )
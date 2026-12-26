
import os
import json
import time
import requests

from datetime import datetime, timezone
from pathlib import Path


# ============================================================
# KONFIGURACJA
# ============================================================

API_KEY = os.getenv("API_FOOTBALL_KEY", "WPISZ_TUTAJ_SWÓJ_KLUCZ_API")

BASE_URL = "https://v3.football.api-sports.io"

PREDICTIONS_FILE = Path("predictions_today.json")
PREDICTIONS_ALIAS = Path("predictions.json")
HISTORY_FILE = Path("history.json")

# Odświeżanie aktywnych meczów
LIVE_REFRESH_SECONDS = 180

# Ponowne sprawdzenie po planowanej godzinie,
# jeśli API jeszcze nie wykryło rozpoczęcia meczu
START_CHECK_SECONDS = 60

REQUEST_TIMEOUT = 30

LIVE_STATUSES = {
    "1H", "HT", "2H", "ET", "BT", "P", "SUSP", "INT"
}

FINISHED_STATUSES = {
    "FT", "AET", "PEN", "AWD", "WO"
}

CANCELLED_STATUSES = {
    "CANC", "ABD", "PST"
}


# ============================================================
# API
# ============================================================

def fetch_api(endpoint, params=None):
    """Wysyła zapytanie do API-Football."""

    headers = {
        "x-apisports-key": API_KEY
    }

    try:
        response = requests.get(
            f"{BASE_URL}/{endpoint}",
            headers=headers,
            params=params or {},
            timeout=REQUEST_TIMEOUT
        )

        response.raise_for_status()
        data = response.json()

        errors = data.get("errors")

        if errors:
            print(f"[API ERROR] {errors}")
            return []

        return data.get("response", [])

    except requests.RequestException as error:
        print(f"[REQUEST ERROR] {error}")
        return []

    except ValueError as error:
        print(f"[JSON ERROR] {error}")
        return []


# ============================================================
# OBSŁUGA CZASU
# ============================================================

def parse_kickoff(match):
    """Odczytuje godzinę rozpoczęcia meczu z predictions."""

    date_value = match.get("date")

    if not date_value:
        return None

    try:
        value = datetime.fromisoformat(
            date_value.replace("Z", "+00:00")
        )

        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


def current_time():
    return datetime.now(timezone.utc)


def format_time(seconds):
    seconds = max(0, int(seconds))

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours:
        return f"{hours} godz. {minutes} min."

    if minutes:
        return f"{minutes} min. {secs} sek."

    return f"{secs} sek."


# ============================================================
# PLIKI JSON
# ============================================================

def load_json(path, default):
    if not path.exists():
        return default

    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)

    except (json.JSONDecodeError, OSError) as error:
        print(f"[FILE ERROR] {path}: {error}")
        return default


def save_json(path, data):
    """Bezpieczny zapis przez plik tymczasowy."""

    temp_path = path.with_suffix(path.suffix + ".tmp")

    try:
        with open(temp_path, "w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                ensure_ascii=False,
                indent=4
            )

        os.replace(temp_path, path)

    except OSError as error:
        print(f"[SAVE ERROR] {path}: {error}")


def load_predictions():
    if PREDICTIONS_FILE.exists():
        return load_json(PREDICTIONS_FILE, {})

    if PREDICTIONS_ALIAS.exists():
        print("[INFO] Używam predictions.json")
        return load_json(PREDICTIONS_ALIAS, {})

    print("[ERROR] Nie znaleziono pliku predictions_today.json")
    return {}


def save_predictions(data):
    save_json(PREDICTIONS_FILE, data)

    # Zachowujemy również plik aliasu.
    save_json(PREDICTIONS_ALIAS, data)


# ============================================================
# STATUSY MECZÓW
# ============================================================

def is_finished(match):
    return match.get("status") == "Finished"


def is_cancelled(match):
    return match.get("status") in {
        "Cancelled", "Postponed"
    }


def is_live(match):
    return match.get("status") == "In Play"


def get_api_status(api_fixture):
    return (
        api_fixture.get("fixture", {})
        .get("status", {})
        .get("short", "")
    )


def convert_status(api_status):
    if api_status in LIVE_STATUSES:
        return "In Play"

    if api_status in FINISHED_STATUSES:
        return "Finished"

    if api_status in CANCELLED_STATUSES:
        return "Cancelled"

    return "Pending"


# ============================================================
# ZBIORCZE POBIERANIE MECZÓW
# ============================================================

def get_all_updates(matches):
    """
    Pobiera zbiorczo wszystkie mecze, których godzina
    rozpoczęcia już nadeszła.

    Jeden request na każdą potrzebną datę, a nie osobny
    request dla każdego fixture_id.
    """

    now = current_time()

    dates_to_check = set()

    fixture_ids = set()

    for match in matches:

        fixture_id = match.get("fixture_id")

        if not fixture_id:
            continue

        if is_finished(match) or is_cancelled(match):
            continue

        kickoff = parse_kickoff(match)

        # Nie odpytujemy API przed planowaną godziną.
        if kickoff and kickoff <= now:
            dates_to_check.add(kickoff.date().isoformat())
            fixture_ids.add(str(fixture_id))

        # Mecze już oznaczone jako LIVE również sprawdzamy.
        elif is_live(match) and kickoff:
            dates_to_check.add(kickoff.date().isoformat())
            fixture_ids.add(str(fixture_id))

    if not dates_to_check:
        return {}

    updates = {}

    for date_str in sorted(dates_to_check):

        print(f"[API] Zbiorcze pobieranie meczów: {date_str}")

        fixtures = fetch_api(
            "fixtures",
            {
                "date": date_str
            }
        )

        for fixture in fixtures:

            fixture_id = fixture.get("fixture", {}).get("id")

            if fixture_id is None:
                continue

            fixture_id = str(fixture_id)

            if fixture_id in fixture_ids:
                updates[fixture_id] = fixture

    print(f"[API] Znaleziono aktualizacje: {len(updates)}")

    return updates


# ============================================================
# ROZLICZANIE TYPÓW
# ============================================================

def get_actual_1x2(home_goals, away_goals):

    if home_goals > away_goals:
        return "1"

    if home_goals < away_goals:
        return "2"

    return "X"


def normalize_prediction_1x2(value):
    """
    Obsługuje m.in.:
    1, X, 2
    Home, Draw, Away
    Home Win, Draw, Away Win
    """

    if value is None:
        return None

    value = str(value).strip().lower()

    mapping = {
        "1": "1",
        "home": "1",
        "home win": "1",
        "home team": "1",

        "x": "X",
        "draw": "X",
        "tie": "X",

        "2": "2",
        "away": "2",
        "away win": "2",
        "away team": "2"
    }

    if value in mapping:
        return mapping[value]

    # Obsługa typów podwójnej szansy, np. 1X, X2, 12.
    compact = value.upper().replace(" ", "")

    if compact in ("1X", "X2", "12"):
        return compact

    return None


def evaluate_1x2(prediction, actual):
    predicted = normalize_prediction_1x2(prediction)

    if predicted is None:
        return None

    if len(predicted) > 1:
        return actual in predicted

    return predicted == actual


def evaluate_gg(prediction, home_goals, away_goals):

    if prediction is None:
        return None

    prediction = str(prediction).strip().upper()

    actual = "GG" if home_goals > 0 and away_goals > 0 else "NG"

    if prediction in ("GG", "NG"):
        return prediction == actual

    return None


def evaluate_ou(prediction, home_goals, away_goals):

    if prediction is None:
        return None

    prediction = str(prediction).strip().lower()

    total_goals = home_goals + away_goals

    if "over" in prediction:
        return total_goals > 2.5

    if "under" in prediction:
        return total_goals < 2.5

    return None


def evaluate_predictions(match, api_fixture):
    """Aktualizuje pojedynczy mecz danymi z API."""

    fixture = api_fixture.get("fixture", {})
    goals = api_fixture.get("goals", {})
    teams = api_fixture.get("teams", {})

    api_status = fixture.get("status", {}).get("short", "")

    match["status"] = convert_status(api_status)

    elapsed = fixture.get("status", {}).get("elapsed")

    if elapsed is not None:
        match["elapsed"] = elapsed

    if match["status"] == "Cancelled":
        print(
            f"[CANCELLED] {match.get('home_team')} - "
            f"{match.get('away_team')}"
        )
        return

    home_goals = goals.get("home")
    away_goals = goals.get("away")

    if home_goals is not None:
        match["home_goals"] = home_goals

    if away_goals is not None:
        match["away_goals"] = away_goals

    if match["status"] != "Finished":
        return

    if home_goals is None or away_goals is None:
        print("[WARNING] Brak wyniku końcowego w API.")
        return

    # Rozliczamy rynki dopiero po zakończeniu meczu.
    actual_1x2 = get_actual_1x2(home_goals, away_goals)

    match["correct_1x2"] = evaluate_1x2(
        match.get("prediction_1x2"),
        actual_1x2
    )

    match["correct_gg"] = evaluate_gg(
        match.get("prediction_gg"),
        home_goals,
        away_goals
    )

    match["correct_ou"] = evaluate_ou(
        match.get("prediction_ou"),
        home_goals,
        away_goals
    )

    match["actual_1x2"] = actual_1x2

    match["actual_gg"] = (
        "GG" if home_goals > 0 and away_goals > 0 else "NG"
    )

    match["actual_ou"] = (
        "Over 2.5" if home_goals + away_goals > 2.5
        else "Under 2.5"
    )

    print(
        f"[FINISHED] {match.get('home_team')} "
        f"{home_goals}:{away_goals} "
        f"{match.get('away_team')}"
    )


# ============================================================
# HISTORIA I STATYSTYKI
# ============================================================

def update_history(matches):

    history = load_json(
        HISTORY_FILE,
        {
            "history_log": []
        }
    )

    if not isinstance(history, dict):
        history = {"history_log": []}

    history_log = history.get("history_log", [])

    if not isinstance(history_log, list):
        history_log = []

    # Indeks istniejących rekordów po fixture_id.
    history_index = {}

    for entry in history_log:

        fixture_id = entry.get("fixture_id")

        if fixture_id is not None:
            history_index[str(fixture_id)] = entry

    # Dodajemy lub aktualizujemy zakończone mecze.
    for match in matches:

        if not is_finished(match):
            continue

        fixture_id = match.get("fixture_id")

        if fixture_id is None:
            continue

        fixture_id = str(fixture_id)

        if match.get("home_goals") is None:
            continue

        if match.get("away_goals") is None:
            continue

        entry = history_index.get(fixture_id)

        if entry is None:
            entry = {}
            history_log.append(entry)
            history_index[fixture_id] = entry

        entry.update(match)

    # Statystyki liczone na podstawie całej historii.
    settled = [
        entry for entry in history_log
        if entry.get("status") == "Finished"
    ]

    def market_stats(key):

        evaluated = [
            entry for entry in settled
            if isinstance(entry.get(key), bool)
        ]

        correct = sum(
            1 for entry in evaluated
            if entry[key] is True
        )

        total = len(evaluated)

        accuracy = (
            round(correct / total * 100, 2)
            if total else 0
        )

        return {
            "total": total,
            "correct": correct,
            "incorrect": total - correct,
            "accuracy": accuracy
        }

    stats = {
        "total_finished": len(settled),
        "1x2": market_stats("correct_1x2"),
        "gg": market_stats("correct_gg"),
        "ou": market_stats("correct_ou"),
        "last_updated": datetime.now(timezone.utc).isoformat()
    }

    history["history_log"] = history_log
    history["stats"] = stats

    save_json(HISTORY_FILE, history)

    print("\n========== STATYSTYKI ==========")
    print(f"Zakończone mecze: {stats['total_finished']}")

    for market in ("1x2", "gg", "ou"):
        result = stats[market]

        print(
            f"{market.upper()}: "
            f"{result['correct']}/{result['total']} "
            f"({result['accuracy']}%)"
        )

    print("================================\n")


# ============================================================
# HARMONOGRAM
# ============================================================

def get_schedule(matches):
    """
    Zwraca:
    - live: są mecze na żywo
    - due: minęła godzina rozpoczęcia, ale mecz nie jest
      jeszcze oznaczony jako LIVE lub zakończony
    - upcoming: najbliższy przyszły mecz
    - done: brak meczów do sprawdzania
    """

    now = current_time()

    live_matches = []
    due_matches = []
    upcoming_matches = []

    for match in matches:

        if is_finished(match) or is_cancelled(match):
            continue

        kickoff = parse_kickoff(match)

        if kickoff is None:
            continue

        if is_live(match):
            live_matches.append(match)

        elif kickoff <= now:
            due_matches.append(match)

        else:
            upcoming_matches.append(kickoff)

    if live_matches:
        return "live", 0

    if due_matches:
        return "due", 0

    if upcoming_matches:
        next_kickoff = min(upcoming_matches)

        seconds = (
            next_kickoff - now
        ).total_seconds()

        return "upcoming", max(1, int(seconds))

    return "done", None


# ============================================================
# GŁÓWNA PĘTLA
# ============================================================

def main():

    if API_KEY == "WPISZ_TUTAJ_SWÓJ_KLUCZ_API":
        print("[ERROR] Uzupełnij API_KEY.")
        return

    print("\n====================================")
    print("     FOOTBALL PREDICTIONS UPDATER")
    print("====================================\n")

    while True:

        data = load_predictions()

        if not data:
            print("[ERROR] Brak danych predictions.")
            break

        matches = data.get("matches", [])

if not matches:
    print("[INFO] Brak meczów do aktualizacji.")
    break

# Zapisz zakończone mecze do historii
# nawet jeśli API nie zwróciło nowych aktualizacji.
update_history(matches)

mode, seconds = get_schedule(matches)

        # Nie ma żadnego meczu do sprawdzania.
        if mode == "done":
            print("[DONE] Wszystkie mecze zostały zakończone.")
            break

        # Czekamy bez zapytań API do planowanego rozpoczęcia.
        if mode == "upcoming":

            print(
                f"[WAIT] Następny mecz za "
                f"{format_time(seconds)}."
            )

            time.sleep(seconds)
            continue

        # O tej porze powinien już być LIVE lub dostępny wynik.
        updates = get_all_updates(matches)

        if updates:

            for match in matches:

                fixture_id = match.get("fixture_id")

                if fixture_id is None:
                    continue

                api_fixture = updates.get(str(fixture_id))

                if api_fixture:
                    evaluate_predictions(match, api_fixture)

            data["matches"] = matches

            save_predictions(data)

            update_history(matches)

        else:
            print("[INFO] API nie zwróciło jeszcze aktualizacji.")

        # Po aktualizacji ponownie sprawdzamy harmonogram.
        mode, seconds = get_schedule(matches)

        if mode == "live":

            print(
                f"[LIVE] Kolejne zbiorcze odświeżenie za "
                f"{LIVE_REFRESH_SECONDS} sekund."
            )

            time.sleep(LIVE_REFRESH_SECONDS)

        elif mode == "due":

            print(
                f"[WAIT] Mecz jeszcze nie wystartował według API. "
                f"Ponowne sprawdzenie za "
                f"{START_CHECK_SECONDS} sekund."
            )

            time.sleep(START_CHECK_SECONDS)

        elif mode == "upcoming":

            print(
                f"[WAIT] Kolejny mecz za "
                f"{format_time(seconds)}."
            )

            time.sleep(seconds)

        else:

            print("[DONE] Nie ma już meczów do aktualizacji.")
            break


if __name__ == "__main__":
    main()

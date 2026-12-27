import os
import json
import requests
from datetime import datetime
import time

API_KEY = os.environ.get('API_FOOTBALL_KEY')
API_URL = "https://v3.football.api-sports.io/fixtures"


def fetch_result(fixture_id):
    if not API_KEY:
        print("ERROR: Brak API_FOOTBALL_KEY")
        return None

    headers = {'x-apisports-key': API_KEY}

    try:
        response = requests.get(
            API_URL,
            headers=headers,
            params={'id': fixture_id},
            timeout=20
        )

        if response.status_code != 200:
            print(f"API ERROR: {response.status_code}")
            return None

        data = response.json()

        if data.get('errors'):
            print(f"API ERRORS: {data['errors']}")
            return None

        fixtures = data.get('response', [])

        if fixtures:
            return fixtures[0]

    except Exception as e:
        print(f"REQUEST ERROR: {e}")

    return None


def evaluate_predictions(match, result):

    home_goals = result['goals']['home']
    away_goals = result['goals']['away']

    if home_goals is None or away_goals is None:
        return match

    total_goals = home_goals + away_goals

    # ACTUAL 1X2
    actual_1x2 = (
        "1" if home_goals > away_goals
        else "2" if away_goals > home_goals
        else "X"
    )

    # CHECK 1X2
    short_tip = match.get('short_tip', '1X2')
    correct_1x2 = actual_1x2 in short_tip

    # CHECK GG / NG
    actual_gg = "GG" if home_goals > 0 and away_goals > 0 else "NG"

    prediction_gg = match.get('prediction_gg')
    correct_gg = (
        prediction_gg == actual_gg
        if prediction_gg in ['GG', 'NG']
        else None
    )

    # CHECK OVER / UNDER 2.5
    actual_ou = "Over 2.5" if total_goals > 2.5 else "Under 2.5"

    prediction_ou = match.get('prediction_ou')
    correct_ou = (
        prediction_ou == actual_ou
        if prediction_ou in ['Over 2.5', 'Under 2.5']
        else None
    )

    # SAVE RESULTS
    match['actual_1x2'] = actual_1x2
    match['correct_1x2'] = correct_1x2

    match['actual_gg'] = actual_gg
    match['correct_gg'] = correct_gg

    match['actual_ou'] = actual_ou
    match['correct_ou'] = correct_ou

    match['status'] = "Finished"
    match['home_goals'] = home_goals
    match['away_goals'] = away_goals

    return match


def main():

    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(script_dir, '..', 'data')

    preds_file = os.path.join(data_dir, 'predictions.json')
    history_file = os.path.join(data_dir, 'history.json')

    if not os.path.exists(preds_file):
        print("Brak predictions.json")
        return

    with open(preds_file, 'r') as f:
        data = json.load(f)

    updated_matches = []

    for match in data.get('matches', []):

        if match.get('status') != 'Finished':

            print(
                f"Checking: {match['home_team']} "
                f"vs {match['away_team']}..."
            )

            result = fetch_result(match['fixture_id'])

            if result:

                # IMPORTANT: API status is inside fixture.status
                status_short = (
                    result.get('fixture', {})
                    .get('status', {})
                    .get('short')
                )

                if status_short in ['FT', 'AET', 'PEN']:

                    match = evaluate_predictions(match, result)

                    print(
                        f"FINISHED: {match['home_team']} "
                        f"{match['home_goals']}:"
                        f"{match['away_goals']} "
                        f"{match['away_team']}"
                    )

                time.sleep(0.2)

        else:
            # Re-evaluate already finished matches
            # if their scores are available in predictions.json
            if (
                match.get('home_goals') is not None
                and match.get('away_goals') is not None
            ):
                result = {
                    'goals': {
                        'home': match['home_goals'],
                        'away': match['away_goals']
                    }
                }
                match = evaluate_predictions(match, result)

        updated_matches.append(match)

    # SAVE UPDATED PREDICTIONS
    data['matches'] = updated_matches

    with open(preds_file, 'w') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

    # LOAD HISTORY
    history = {
        "total_1x2": 0,
        "correct_1x2": 0,
        "total_gg": 0,
        "correct_gg": 0,
        "total_ou": 0,
        "correct_ou": 0,
        "history_log": []
    }

    if os.path.exists(history_file):
        try:
            with open(history_file, 'r') as f:
                history = json.load(f)
        except Exception as e:
            print(f"History read error: {e}")

    # Ensure new counters exist (backward compatibility)
    for key in [
        'total_1x2', 'correct_1x2',
     
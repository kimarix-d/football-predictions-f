import os
import json
import requests
from datetime import datetime, timedelta
import time
import shutil

# TOP 15 EUROPE + POLAND
LEAGUES = {
39: "Premier League",
140: "La Liga", 
135: "Serie A",
78: "Bundesliga",
61: "Ligue 1",
88: "Eredivisie",
94: "Primeira Liga",
144: "Belgian Pro League",
203: "Süper Lig",
179: "Scottish Premiership",
40: "Championship",
307: "Saudi Pro League",
71: "Brazil Série A",
2: "Champions League",
3: "Europa League",
106: "Ekstraklasa"
}

API_KEY = os.environ.get('API_FOOTBALL_KEY')
API_URL = "https://v3.football.api-sports.io"

def fetch_api(endpoint, params):
    if not API_KEY:
        print("BLAD: Brak API_FOOTBALL_KEY!")
        return None

    headers = {'x-apisports-key': API_KEY}

    try:
        response = requests.get(
            f"{API_URL}/{endpoint}",
            headers=headers,
            params=params,
            timeout=20
        )

        data = response.json()

        if response.status_code != 200:
            print(f"API ERROR {response.status_code}: {data}")
            return None

        if data.get('errors'):
            print(f"API ERRORS {endpoint}: {data['errors']}")
            return None

        print(
            f"API OK: {endpoint}, "
            f"wynikow: {data.get('results', 0)}, "
            f"parametry: {params}"
        )

        return data.get('response', [])

    except Exception as e:
        print(f"REQUEST ERROR {endpoint}: {e}")
        return None

def get_fixtures_for_date(date_str):
    all_fixtures = []

    date_obj = datetime.strptime(date_str, '%Y-%m-%d')

    # European football season starts around July
    season = date_obj.year if date_obj.month >= 7 else date_obj.year - 1

    for league_id in LEAGUES:
        fixtures = fetch_api("fixtures", {
            "date": date_str,
            "league": league_id,
            "season": season
        })

        if fixtures:
            all_fixtures.extend(fixtures)

        time.sleep(0.15)

    # Remove duplicates
    unique_fixtures = {
        f['fixture']['id']: f
        for f in all_fixtures
    }

    # Sort matches by kickoff time
    sorted_fixtures = sorted(
        unique_fixtures.values(),
        key=lambda x: x['fixture']['date']
    )

    return sorted_fixtures



def get_prediction(fixture_id):
    preds = fetch_api("predictions", {"fixture": fixture_id})
    if preds and len(preds) > 0: return preds[0]
    return None

def get_odds(fixture_id):
    odds_resp = fetch_api("odds", {"fixture": fixture_id})
    if odds_resp and len(odds_resp) > 0:
        bookmakers = odds_resp[0].get('bookmakers', [])
        if not bookmakers: return None
        bookmaker = bookmakers[0]
        bets = bookmaker.get('bets', [])
        for bet in bets:
            if bet['name'] == 'Match Winner' or bet['id'] == 1:
                vals = bet.get('values', [])
                home_odd = next((v['odd'] for v in vals if v['value'] == 'Home'), 'N/A')
                draw_odd = next((v['odd'] for v in vals if v['value'] == 'Draw'), 'N/A')
                away_odd = next((v['odd'] for v in vals if v['value'] == 'Away'), 'N/A')
                return {"home": home_odd, "draw": draw_odd, "away": away_odd}
    return None

def generate_short_tip(win_percent):
    try:
        h = float(str(win_percent.get('home', '33%')).replace('%',''))
        d = float(str(win_percent.get('draw', '33%')).replace('%',''))
        a = float(str(win_percent.get('away', '33%')).replace('%',''))
        
        if h >= 50: return "1"
        if a >= 50: return "2"
        if h > 40 and d > 30: return "1X"
        if a > 40 and d > 30: return "X2"
        if d >= 40: return "X"
        if h > a: return "1X"
        return "X2"
    except:
        return "1X2"

def process_day(date_obj, filename, data_dir):
    date_str = date_obj.strftime('%Y-%m-%d')
    fixtures = get_fixtures_for_date(date_str)
    predictions = []
    
    api_calls = 0
    for f in fixtures:
        if len(predictions) >= 25: break
        if api_calls >= 35: break # Stop searching after 15 failed prediction attempts
        
        fix_id = f['fixture']['id']
        print(f"Fetching prediction & odds for {fix_id} on {date_str}...")
        
        time.sleep(0.15) 
        pred_data = get_prediction(fix_id)
        api_calls += 1
        
        if not pred_data: continue
            
        win_percent = pred_data['predictions']['percent']
        advice = pred_data['predictions']['advice']
        
        home_goals_pred = pred_data['predictions']['goals']['home']
        away_goals_pred = pred_data['predictions']['goals']['away']
        home_g = float(str(home_goals_pred).replace('-','0') if home_goals_pred else 0)
        away_g = float(str(away_goals_pred).replace('-','0') if away_goals_pred else 0)
        
        time.sleep(0.15) 
        odds_data = get_odds(fix_id)
        time.sleep(0.15) 

        status_short = f['fixture']['status']['short']
        is_finished = status_short in ['FT', 'AET', 'PEN']
        home_goals = f['goals']['home']
        away_goals = f['goals']['away']
        
        correct_1x2 = False
        if is_finished and home_goals is not None and away_goals is not None:
            actual_1x2 = "1" if home_goals > away_goals else "2" if away_goals > home_goals else "X"
            short_tip = generate_short_tip(win_percent)
            correct_1x2 = actual_1x2 in short_tip

        predictions.append({
            "fixture_id": fix_id,
            "date": f['fixture']['date'],
            "league": f['league']['name'],
            "home_team": f['teams']['home']['name'],
            "home_logo": f['teams']['home']['logo'],
            "away_team": f['teams']['away']['name'],
            "away_logo": f['teams']['away']['logo'],
            "prediction_1x2": pred_data['predictions']['winner']['comment'],
            "short_tip": generate_short_tip(win_percent),
            "percent_home": win_percent.get('home', '33%'),
            "percent_draw": win_percent.get('draw', '33%'),
            "percent_away": win_percent.get('away', '33%'),
            "prediction_gg": "GG" if home_goals_pred and away_goals_pred and str(home_goals_pred) != "0" and str(away_goals_pred) != "0" else "NG",
            "prediction_ou": "Over 2.5" if home_g + away_g > 2.5 else "Under 2.5",
            "advice": advice,
            "odds": odds_data,
            "status": "Finished" if is_finished else "Pending" if status_short == 'NS' else "In Play",
            "home_goals": home_goals if is_finished else None,
            "away_goals": away_goals if is_finished else None,
            "correct_1x2": correct_1x2
        })
        
    output_file = os.path.join(data_dir, filename)
    with open(output_file, 'w') as f:
        json.dump({"date": date_str, "matches": predictions}, f, indent=4)
    print(f"Saved {len(predictions)} predictions to {output_file}")

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(script_dir, '..', 'data')
    os.makedirs(data_dir, exist_ok=True)
    
    today = datetime.now()
    
    # Generate only today's file to save API limits
    process_day(today, 'predictions_today.json', data_dir)
    
    # We also keep predictions.json as an alias for today to not break backward compatibility
    shutil.copyfile(os.path.join(data_dir, 'predictions_today.json'), os.path.join(data_dir, 'predictions.json'))

if __name__ == "__main__":
    main()

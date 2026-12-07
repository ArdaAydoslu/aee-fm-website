"""Club crests for catalogue clubs (crest = 'catalog:<slug>').

The image comes straight from ESPN's logo CDN (allowed by the CSP in security.py).
Every id below was checked against ESPN's own team data on 2026-12-07, so no
name matching happens in the browser any more. If a logo ever fails to load,
static/js/club-crests.js swaps in img/club-placeholder.svg.

To add a club: find its id in https://site.api.espn.com/apis/site/v2/sports/soccer/<league>/teams
(league = eng.1, esp.1, ger.1, ita.1, fra.1, tur.1) and add "slug": id here.
"""

ESPN_LOGO_URL = "https://a.espncdn.com/i/teamlogos/soccer/500/{}.png"

ESPN_TEAM_IDS = {
    # Premier League
    "arsenal": 359, "liverpool": 364, "manchester-united": 360, "aston-villa": 362,
    "afc-bournemouth": 349, "brentford": 337, "brighton-hove-albion": 331, "chelsea": 363,
    "coventry-city": 388, "crystal-palace": 384, "everton": 368, "fulham": 370,
    "hull-city": 306, "ipswich-town": 373, "leeds-united": 357, "manchester-city": 382,
    "newcastle-united": 361, "nottingham-forest": 393, "sunderland": 366, "tottenham-hotspur": 367,
    # La Liga
    "alaves": 96, "athletic-club": 93, "atletico-madrid": 1068, "barcelona": 83,
    "celta-vigo": 85, "elche": 3751, "espanyol": 88, "getafe": 2922, "girona": 9812,
    "levante": 1538, "mallorca": 84, "osasuna": 97, "rayo-vallecano": 101, "real-betis": 244,
    "real-madrid": 86, "real-oviedo": 92, "real-sociedad": 89, "sevilla": 243,
    "valencia": 94, "villarreal": 102, "racing-santander": 87, "deportivo-la-coruna": 90,
    "malaga": 99,
    # Bundesliga
    "fc-augsburg": 3841, "bayern-munich": 132, "bayer-leverkusen": 131, "borussia-dortmund": 124,
    "borussia-monchengladbach": 268, "eintracht-frankfurt": 125, "sc-freiburg": 126,
    "hamburger-sv": 127, "heidenheim": 6418, "hoffenheim": 7911, "fc-koln": 122,
    "rb-leipzig": 11420, "mainz-05": 2950, "st-pauli": 270, "vfb-stuttgart": 134,
    "union-berlin": 598, "werder-bremen": 137, "vfl-wolfsburg": 138, "schalke-04": 133,
    "elversberg": 10388, "paderborn": 3307,
    # Serie A
    "atalanta": 105, "bologna": 107, "cagliari": 2925, "como": 2572, "cremonese": 4050,
    "fiorentina": 109, "genoa": 3263, "hellas-verona": 119, "inter-milan": 110, "juventus": 111,
    "lazio": 112, "lecce": 113, "ac-milan": 103, "napoli": 114, "parma": 115, "pisa": 3956,
    "roma": 104, "sassuolo": 3997, "torino": 239, "udinese": 118, "venezia": 17530,
    "frosinone": 4057, "monza": 4007,
    # Ligue 1
    "angers": 7868, "auxerre": 172, "brest": 6997, "le-havre": 3236, "lens": 175, "lille": 166,
    "lorient": 273, "lyon": 167, "marseille": 176, "metz": 177, "monaco": 174, "nantes": 165,
    "nice": 2502, "paris-fc": 6851, "paris-saint-germain": 160, "rennes": 169,
    "strasbourg": 180, "toulouse": 179, "troyes": 170, "le-mans": 2697,
    # Süper Lig
    "alanyaspor": 9078, "antalyaspor": 3794, "besiktas": 1895, "caykur-rizespor": 7656,
    "eyupspor": 20729, "fatih-karagumruk": 20736, "fenerbahce": 436, "galatasaray": 432,
    "gaziantep-fk": 20070, "genclerbirligi": 996, "goztepe": 789, "istanbul-basaksehir": 7914,
    "kasmpasa": 6870, "kayserispor": 3643, "kocaelispor": 995, "konyaspor": 7648,
    "samsunspor": 11429, "trabzonspor": 997,
}


def catalog_crest_url(slug):
    """ESPN logo URL for a catalogue slug, or None if the club has no known id."""
    team_id = ESPN_TEAM_IDS.get(slug or "")
    return ESPN_LOGO_URL.format(team_id) if team_id else None

"""
Retrain ONLY the investment_score (Random Forest) model.
Run this on your Mac to fix the sklearn version mismatch on PythonAnywhere.

Usage:
    /opt/anaconda3/bin/python3 retrain_investment_score.py
"""

import pandas as pd
import numpy as np
import os, json, joblib, re, warnings
from pymongo import MongoClient
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import MinMaxScaler
import sklearn

warnings.filterwarnings('ignore')

MONGO_URI  = "mongodb+srv://jahanzaibstudy559_db_user:siddiqui789@elite-horizon.ol74uro.mongodb.net/elite-horizon"
MODELS_DIR = os.path.join(os.path.dirname(__file__), 'models')
os.makedirs(MODELS_DIR, exist_ok=True)

print(f"\n{'='*60}")
print(f"  Retraining: investment_score_model")
print(f"  sklearn version: {sklearn.__version__}")
print(f"{'='*60}\n")

# ── City / location encoding (matches train.py) ───────────────────────────────
CITY_MAP = {
    'lahore': 0, 'islamabad': 1, 'karachi': 2,
    'multan': 3, 'peshawar': 4, 'sialkot': 5, 'faisalabad': 6,
}
LOCATION_ZONES = {
    'lahore':     {'dha': 5, 'gulberg': 4, 'bahria': 4, 'model town': 4, 'garden town': 3, 'johar town': 3, 'cantt': 3, 'valencia': 3, 'wapda town': 2, 'iqbal town': 2},
    'islamabad':  {'f-6': 5, 'f-7': 5, 'e-7': 5, 'f-8': 4, 'f-10': 4, 'f-11': 4, 'e-11': 4, 'blue area': 5, 'dha': 4, 'g-10': 3, 'g-11': 3, 'i-8': 3},
    'karachi':    {'dha': 5, 'clifton': 5, 'pechs': 4, 'gulshan': 3, 'north nazimabad': 3, 'bahria': 4, 'defence': 5, 'korangi': 2},
    'multan':     {'dha': 5, 'cantt': 4, 'gulgasht': 3, 'wapda town': 3, 'model town': 3, 'bahria': 4, 'bosan': 2},
    'peshawar':   {'hayatabad': 5, 'cantt': 4, 'university town': 4, 'bahria': 4, 'askari': 3, 'gulbahar': 2},
    'sialkot':    {'cantt': 4, 'iqbal town': 3, 'satellite town': 3, 'gulshan': 2, 'paris road': 3},
    'faisalabad': {'gulberg': 4, 'dha': 5, 'canal road': 4, 'madina town': 3, 'peoples colony': 3, 'jinnah town': 3},
}
CITY_CENTROID = {
    'lahore':     (31.5204, 74.3587),
    'islamabad':  (33.6844, 73.0479),
    'karachi':    (24.8607, 67.0011),
    'multan':     (30.1575, 71.5249),
    'peshawar':   (34.0151, 71.5249),
    'sialkot':    (32.4945, 74.5229),
    'faisalabad': (31.4504, 73.1350),
}

def get_location_score(location, city):
    if not location: return 2
    loc = str(location).lower()
    zones = LOCATION_ZONES.get(str(city).lower(), {})
    for k, v in zones.items():
        if k in loc: return v
    return 2

def parse_area_sqft(val):
    try:
        val = str(val).lower().strip()
        m = re.match(r'[\d.]+', val)
        if not m: return np.nan
        num = float(m.group())
        if 'kanal' in val:  return num * 5445.0
        if 'sq. ft' in val or 'sqft' in val or 'sq ft' in val: return num
        if 'sq. yd' in val or 'sqyd' in val: return num * 9.0
        return num * 272.25  # default: marla
    except: return np.nan

# ── Load ALL properties from MongoDB ─────────────────────────────────────────
print("Connecting to MongoDB...")
client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000)
db = client['elite-horizon']

docs = list(db.properties.find(
    {'price': {'$gt': 100000}},
    {'price': 1, 'rentPrice': 1, 'area': 1, 'bedrooms': 1, 'bathrooms': 1,
     'city': 1, 'location': 1, 'type': 1, 'lat': 1, 'lng': 1, '_id': 0}
))
client.close()
print(f"✅ Fetched {len(docs)} records from MongoDB")

# ── Feature engineering ───────────────────────────────────────────────────────
df = pd.DataFrame(docs)
df.rename(columns={'lat': 'latitude', 'lng': 'longitude', 'type': 'property_type'}, inplace=True)
df['price']     = pd.to_numeric(df.get('price', 0), errors='coerce')
df['area_sqft'] = df['area'].apply(parse_area_sqft)
df['bedrooms']  = pd.to_numeric(df.get('bedrooms', 0), errors='coerce').fillna(0)
df['bathrooms'] = pd.to_numeric(df.get('bathrooms', 0), errors='coerce').fillna(0)
df['latitude']  = pd.to_numeric(df.get('latitude', np.nan), errors='coerce')
df['longitude'] = pd.to_numeric(df.get('longitude', np.nan), errors='coerce')
df['city']      = df['city'].astype(str).str.lower().str.strip()

# Fill missing lat/lng with city centroid
for city, (lat, lng) in CITY_CENTROID.items():
    mask = df['city'] == city
    df.loc[mask & df['latitude'].isna(),  'latitude']  = lat
    df.loc[mask & df['longitude'].isna(), 'longitude'] = lng

df['city_encoded']    = df['city'].map(CITY_MAP).fillna(0).astype(int)
df['location_score']  = df.apply(lambda r: get_location_score(r.get('location'), r.get('city')), axis=1)
df['price_per_sqft']  = df['price'] / df['area_sqft'].replace(0, np.nan)
df['demand_score']    = df['location_score'] * df['city_encoded'].map(
    {0:1.0,1:1.3,2:1.2,3:0.9,4:0.9,5:0.8,6:0.88}).fillna(1.0)

# Drop bad rows and clip extreme price outliers (2nd–98th percentile)
df = df.dropna(subset=['price', 'area_sqft', 'latitude', 'longitude'])
df = df[(df['price'] > 100000) & (df['area_sqft'] > 0) & (df['area_sqft'] < 500000)]
lo, hi = df['price'].quantile(0.02), df['price'].quantile(0.98)
df = df[(df['price'] >= lo) & (df['price'] <= hi)]
print(f"✅ Clean rows: {len(df)}")

# ── Train Random Forest ───────────────────────────────────────────────────────
features = ['area_sqft', 'bedrooms', 'bathrooms', 'city_encoded',
            'location_score', 'price_per_sqft', 'demand_score', 'latitude', 'longitude']
feats = [f for f in features if f in df.columns]

X = df[feats].fillna(0)
y = df['price']

scaler = MinMaxScaler(feature_range=(0, 100))
y_norm = scaler.fit_transform(y.values.reshape(-1, 1)).ravel()

X_train, X_test, y_train, y_test = train_test_split(X, y_norm, test_size=0.20, random_state=42)
print(f"\nTrain: {len(X_train)} | Test: {len(X_test)}")

model = RandomForestRegressor(
    n_estimators=200, max_depth=8, min_samples_leaf=5,
    n_jobs=-1, random_state=42,
)
print("Training Random Forest (this takes ~1 minute)...")
model.fit(X_train, y_train)

y_pred = model.predict(X_test)
mae = mean_absolute_error(y_test, y_pred)
r2  = r2_score(y_test, y_pred)
print(f"  MAE : {mae:.2f} score pts")
print(f"  R²  : {r2:.4f}  ({r2*100:.1f}%)")

# ── Save models ───────────────────────────────────────────────────────────────
joblib.dump(model,  os.path.join(MODELS_DIR, 'investment_score_model.pkl'))
joblib.dump(scaler, os.path.join(MODELS_DIR, 'investment_score_scaler.pkl'))

meta = {
    'model_name': 'investment_score_model', 'algorithm': 'Random Forest',
    'sklearn_version': sklearn.__version__,
    'features': feats, 'mae': float(mae), 'r2': float(r2),
    'train_samples': int(len(X_train)), 'test_samples': int(len(X_test)),
}
json.dump(meta, open(os.path.join(MODELS_DIR, 'investment_score_model_meta.json'), 'w'), indent=2)

print(f"\n✅ investment_score_model.pkl saved (sklearn {sklearn.__version__})")
print(f"✅ investment_score_scaler.pkl saved")
print(f"\nNow run:\n  git add ai-models/models/investment_score_model.pkl ai-models/models/investment_score_scaler.pkl ai-models/models/investment_score_model_meta.json")
print(f"  git commit -m 'Retrain investment_score with sklearn {sklearn.__version__}'")
print(f"  git push origin main")

from weather_feed import fetch,KALSHI,METEO
import sys
checks=[
 ("Kalshi",KALSHI+"/markets",{"series_ticker":"KXHIGHCHI","status":"open","limit":1}),
 ("Open-Meteo",METEO,{"latitude":41.78412,"longitude":-87.75514,"daily":"temperature_2m_max","models":"gfs_seamless","forecast_days":1})
]
ok=True
for name,url,params in checks:
    try:
        fetch(url,params)
        print(name+": OK")
    except Exception as exc:
        ok=False
        print(name+": FAILED",type(exc).__name__,str(exc))
sys.exit(0 if ok else 1)

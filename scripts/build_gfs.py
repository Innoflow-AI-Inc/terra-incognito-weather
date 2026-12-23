#!/usr/bin/env python3
# Copyright © 2026 Innoflow AI Inc.
"""Current temperature and precipitation from NOAA's GFS weather model (public domain), for Terra Incognito 5D.

Takes the newest GFS run, picks the forecast hour closest to now (so the map shows "now", not the run time), and
downloads only two fields through NOAA's GRIB filter: 2 m air temperature and surface precipitation rate.

  site/temp.png    equirectangular 2048 x 1024, greyscale: value = (°C + 60) * 2   (-60 °C .. +67.5 °C)
  site/precip.png  equirectangular 2048 x 1024, greyscale: value = sqrt(mm per hour / 25) * 255
  adds "gfs": {"run": ..., "valid": ...} to site/latest.json

Usage: build_gfs.py <site dir>
"""
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pygrib
from PIL import Image

W, H = 2048, 1024
FILTER = ("https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl?dir=%2Fgfs.{day}%2F{hh}%2Fatmos"
          "&file=gfs.t{hh}z.pgrb2.0p25.f{fh:03d}&var_TMP=on&var_PRATE=on&lev_2_m_above_ground=on&lev_surface=on")
UA = {"User-Agent": "terra-incognito-weather/1.0 (+https://github.com/Innoflow-AI-Inc/terra-incognito-weather)"}


def fetch(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                data = r.read()
            return data if data[:4] == b"GRIB" else None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(10 * (attempt + 1))
        except Exception:
            time.sleep(10 * (attempt + 1))
    return None


def resample(field, lats, lons):
    """GFS 0.25° grid (90..-90, 0..359.75) -> equirectangular W x H, -180..180, bilinear."""
    lon = lons[0]
    order = np.argsort(np.where(lon >= 180, lon - 360, lon))
    f = field[:, order]
    f = np.concatenate([f, f[:, :1]], axis=1)                       # wrap the date line
    ny, nx = f.shape
    y = (np.arange(H) + 0.5) / H * (ny - 1)
    x = (np.arange(W) + 0.5) / W * (nx - 1)
    y0 = np.floor(y).astype(int); y1 = np.minimum(y0 + 1, ny - 1); wy = (y - y0)[:, None]
    x0 = np.floor(x).astype(int); x1 = np.minimum(x0 + 1, nx - 1); wx = (x - x0)[None, :]
    top = f[np.ix_(y0, x0)] * (1 - wx) + f[np.ix_(y0, x1)] * wx
    bot = f[np.ix_(y1, x0)] * (1 - wx) + f[np.ix_(y1, x1)] * wx
    return top * (1 - wy) + bot * wy


def refine_clouds(site, skin_k):
    """Cloud = the satellite sees something clearly colder than the ground under it. Clear frozen ground and
    clear warm desert both come out clear; high cold tops are thick cloud; low warm clouds are thin."""
    ir_path, band_path = site.parent / "ir_kelvin.npy", site.parent / "ir_band.npy"
    if not ir_path.exists():
        return
    ir = np.load(ir_path)
    south, north = np.load(band_path)
    h, w = ir.shape
    ground = np.asarray(Image.fromarray(skin_k.astype(np.float32), "F").resize((w, h), Image.BILINEAR))
    diff = ground - ir
    dens = np.clip((diff - 7) / 38, 0, 1) ** 0.8
    dens = np.where(np.isfinite(dens) & (dens > 0.08), dens, 0)       # drop faint haze: smaller file, clearer sky
    out_lat = 90 - (np.arange(h) + 0.5) * 180 / h
    edge = np.clip(np.minimum(north - out_lat, out_lat - south) / 3, 0, 1)[:, None]
    img = (dens * edge * 255).astype(np.uint8)
    Image.fromarray(img, "L").save(site / "clouds.webp", "WEBP", quality=70, method=6)
    print(f"clouds refined with ground temperature: cloud cover {img.mean() / 2.55:.0f}%, "
          f"clouds.webp {(site / 'clouds.webp').stat().st_size / 1e3:.0f} kB")


def main(site):
    site = Path(site)
    now = dt.datetime.now(dt.timezone.utc)
    for back in range(0, 30, 6):                                     # newest run first; a run appears ~4 h late
        run = (now - dt.timedelta(hours=back)).replace(minute=0, second=0, microsecond=0)
        run = run.replace(hour=run.hour - run.hour % 6)
        fh = int(round((now - run).total_seconds() / 3600))
        if fh > 30:
            continue
        data = fetch(FILTER.format(day=run.strftime("%Y%m%d"), hh=run.strftime("%H"), fh=fh))
        if data:
            break
    else:
        sys.exit("No GFS run found in the last 30 hours")
    tmp = site / "gfs.grib2"
    site.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    grbs = pygrib.open(str(tmp))
    msgs = list(grbs)
    print("fields:", [(g.shortName, g.typeOfLevel, g.level) for g in msgs])
    t = next(g for g in msgs if g.shortName in ("2t", "t") and g.typeOfLevel == "heightAboveGround" and g.level == 2)
    p = next(g for g in msgs if g.shortName == "prate")
    lats, lons = t.latlons()
    temp_c = resample(t.values - 273.15, lats, lons)
    mmh = resample(np.maximum(p.values, 0) * 3600, lats, lons)
    mmh[mmh < 0.05] = 0                                              # drizzle-level noise: dry, and a much smaller file
    skin = next((g for g in msgs if g.shortName == "t" and g.typeOfLevel == "surface"), t)
    skin_k = resample(skin.values, lats, lons)
    tmp.unlink()
    refine_clouds(site, skin_k)
    Image.fromarray(np.clip((temp_c + 60) * 2, 0, 255).astype(np.uint8), "L").save(site / "temp.png")
    Image.fromarray(np.clip(np.sqrt(mmh / 25) * 255, 0, 255).astype(np.uint8), "L").save(site / "precip.png")
    valid = run + dt.timedelta(hours=fh)
    meta_path = site / "latest.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    meta["gfs"] = {"run": run.strftime("%Y-%m-%dT%H:%MZ"), "valid": valid.strftime("%Y-%m-%dT%H:%MZ"),
                   "source": "NOAA GFS 0.25° (public domain)", "width": W, "height": H}
    meta_path.write_text(json.dumps(meta))
    print(f"GFS run {meta['gfs']['run']} +{fh} h: {temp_c.min():.0f}..{temp_c.max():.0f} °C, "
          f"max rain {mmh.max():.1f} mm/h, temp.png {(site / 'temp.png').stat().st_size / 1e3:.0f} kB, "
          f"precip.png {(site / 'precip.png').stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main(sys.argv[1])

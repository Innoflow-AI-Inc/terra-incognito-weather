#!/usr/bin/env python3
# Copyright © 2026 Innoflow AI Inc.
"""Turns NOAA's latest Global Mosaic of Geostationary Satellite Imagery (GMGSI, longwave infrared, public domain)
into the live cloud picture used by Terra Incognito 5D's Live Weather add-on.

  site/clouds.jpg   equirectangular 4096 x 2048, greyscale: white = thick cloud, black = clear sky
  site/latest.json  {"time": ISO-8601 UTC of the satellite scan, "north": .., "south": ..}  latitude band covered

Cold cloud tops are bright in infrared. This script maps brightness temperature to cloud density with a fixed soft
ramp (275 K clear ... 225 K thick cloud); build_gfs.py then redraws the picture comparing each spot with the ground
temperature, so frozen ground in Siberia or Antarctica in winter is not mistaken for cloud. Outside the covered band
(GMGSI ends short of the poles) the picture is black and the app falls back to its own cloud layer there.

Usage: build_clouds.py <file.nc> <out dir>
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

import netCDF4
import numpy as np
from PIL import Image

W, H = 4096, 2048
WARM, COLD = 275.0, 225.0          # kelvin: clear sky ... thick cloud


def coord(ds, names):
    for n in ds.variables:
        if n.lower() in names:
            v = np.asarray(ds.variables[n][:], dtype=np.float64)
            return v if v.ndim == 1 else (v[:, 0] if names & {"lat", "latitude", "y"} else v[0, :])
    raise SystemExit(f"No coordinate among {names} in {list(ds.variables)}")


def main(src, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    ds = netCDF4.Dataset(src)
    ds.set_auto_maskandscale(True)
    # the image is the largest 2-D (or 3-D with one time step) variable
    print("variables:", {n: (v.shape, getattr(v, "units", "")) for n, v in ds.variables.items()})
    COORDS = {"lat", "latitude", "lon", "longitude", "x", "y", "time"}
    cands = [(np.prod(v.shape), n) for n, v in ds.variables.items()
             if n.lower() not in COORDS and v.ndim in (2, 3) and min(v.shape[-2:]) > 100]
    if not cands:
        raise SystemExit(f"No image variable in {list(ds.variables)}")
    # prefer the brightness-temperature layer (units K); quality-flag layers have the same size
    kelvin = [c for c in cands if getattr(ds.variables[c[1]], "units", "").strip().lower() in ("k", "kelvin")]
    name = max(kelvin or cands)[1]
    var = ds.variables[name]
    print(f"{name}: dtype={var.dtype} attrs={ {a: var.getncattr(a) for a in var.ncattrs()} }")
    data = np.ma.filled(np.ma.asarray(var[0] if var.ndim == 3 else var[:]).astype(np.float64), np.nan)
    lat = coord(ds, {"lat", "latitude", "y"})
    lon = coord(ds, {"lon", "longitude", "x"})
    units = getattr(var, "units", "")
    print(f"variable {name} {data.shape} units='{units}' lat {lat.min():.2f}..{lat.max():.2f} "
          f"lon {lon.min():.2f}..{lon.max():.2f} values p1={np.nanpercentile(data, 1):.1f} p99={np.nanpercentile(data, 99):.1f}")

    # GMGSI stores "0-255 Brightness Temperature": the standard McIDAS infrared count scale, where
    # T = 330 - C/2 for C <= 176 and T = 418 - C above (0 = 330 K warm, 255 = 163 K very cold cloud tops)
    if "0-255" in getattr(var, "long_name", "") or np.nanmax(data) <= 255 < 1000 and np.nanmedian(data) < 150:
        data = np.where(data <= 176, 330 - data / 2, 418 - data)
        print(f"converted counts to kelvin: p1={np.nanpercentile(data, 1):.1f} p99={np.nanpercentile(data, 99):.1f}")
    finite = data[np.isfinite(data)]
    if not (150 < np.median(finite) < 330):
        raise SystemExit("Values don't look like brightness temperatures in kelvin; refusing to publish a wrong map")

    lon = np.where(lon > 180, lon - 360, lon)
    order = np.argsort(lon)
    lon, data = lon[order], data[:, order]
    if lat[0] < lat[-1]:
        lat, data = lat[::-1], data[::-1]

    # nearest-neighbour resample onto the equirectangular output grid
    out_lat = 90 - (np.arange(H) + 0.5) * 180 / H
    out_lon = -180 + (np.arange(W) + 0.5) * 360 / W
    iy = np.clip(np.searchsorted(-lat, -out_lat), 0, len(lat) - 1)
    ix = np.clip(np.searchsorted(lon, out_lon), 0, len(lon) - 1)
    grid = data[np.ix_(iy, ix)]
    inside = (out_lat <= lat.max()) & (out_lat >= lat.min())
    grid[~inside, :] = np.nan

    # kept for build_gfs.py, which refines the cloud test with the ground temperature
    np.save(out.parent / "ir_kelvin.npy", grid.astype(np.float32))
    np.save(out.parent / "ir_band.npy", np.array([lat.min(), lat.max()], dtype=np.float32))
    dens = np.clip((WARM - grid) / (WARM - COLD), 0, 1) ** 0.85
    dens = np.where(np.isfinite(dens), dens, 0)
    # fade the edges of the covered band over 3 degrees so the app can blend in its own clouds
    edge = np.clip(np.minimum(lat.max() - out_lat, out_lat - lat.min()) / 3, 0, 1)[:, None]
    img = (dens * edge * 255).astype(np.uint8)
    Image.fromarray(img, "L").save(out / "clouds.jpg", "JPEG", quality=72, optimize=True, progressive=True)

    m = re.search(r"_s(\d{12})", Path(src).name)
    when = dt.datetime.strptime(m.group(1), "%Y%m%d%H%M").replace(tzinfo=dt.timezone.utc) if m else dt.datetime.now(dt.timezone.utc)
    meta = {"time": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "north": round(float(lat.max()), 2),
            "south": round(float(lat.min()), 2), "source": "NOAA GMGSI longwave infrared (public domain)",
            "width": W, "height": H}
    (out / "latest.json").write_text(json.dumps(meta))
    print(f"clouds.jpg {(out / 'clouds.jpg').stat().st_size / 1e3:.0f} kB, cloud cover {img.mean() / 2.55:.0f}% (scan {meta['time']})")


if __name__ == "__main__":
    main(*sys.argv[1:3])

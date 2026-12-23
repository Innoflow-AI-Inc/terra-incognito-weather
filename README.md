# terra-incognito-weather

Live cloud map for **Terra Incognito 5D**, built every hour from NOAA satellite data (public domain).

Every hour a GitHub Actions job takes the newest **Global Mosaic of Geostationary Satellite Imagery (GMGSI)**,
longwave infrared, from NOAA's open data on AWS, turns it into a plain cloud picture and publishes it here:

- `https://innoflow-ai-inc.github.io/terra-incognito-weather/clouds.jpg`: 4096 × 2048, equirectangular, white = cloud
- `https://innoflow-ai-inc.github.io/terra-incognito-weather/latest.json`: scan time and the latitude band covered

Data: NOAA/NESDIS GMGSI, a work of the US government, public domain. The app downloads these two files only while
a customer has the Live Weather layer switched on; nothing is sent to us.

Scripts © 2026 Innoflow AI Inc. All rights reserved.

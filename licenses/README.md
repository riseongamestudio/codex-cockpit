The WebView2 license and notice files are copied verbatim from Microsoft's
`Microsoft.Web.WebView2` NuGet package, version **1.0.3856.49**:

https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3856.49/microsoft.web.webview2.1.0.3856.49.nupkg

The package's Core DLL SHA-256 was checked against the DLL supplied by the pinned
pywebview 6.2.1 wheel; they match. The browser Runtime itself is not bundled.

Additional Python distribution licenses are copied from installed metadata by
`scripts/collect-notices.py` during the build, including the Python runtime license.
This includes Pillow 12.0.0's complete LICENSE file with notices for its bundled
image codec components; the application uses it for local pet image decoding.

LAN discovery uses unmodified **python-zeroconf 0.154.1**, LGPL-2.1-or-later.
Its complete upstream source archive is included here and in the portable notices:

https://files.pythonhosted.org/packages/66/84/bfbf32f777495ff9d96aff380570cd1b38e05f8787c0d6d4cc6a144c2033/zeroconf-0.154.1.tar.gz

SHA-256: `2fca3578ef75cbb4d623b35679849b7dfbb2ed956910153039354d297e1910b9`.
The build keeps the zeroconf package outside the executable/PYZ archive under
`_internal/zeroconf/`; it may be replaced with a compatible build. Its license and
copyright notices are collected from the installed wheel as well.

# Cardholder

A GTK 4 / libadwaita loyalty card wallet for Linux phones and desktops.
It is a port of [Catima](https://github.com/CatimaLoyalty/Android) and reads and writes Catima backups.

<p>
  <img src="data/screenshots/list.png" width="200">
  <img src="data/screenshots/card.png" width="200">
  <img src="data/screenshots/edit.png" width="200">
</p>

## Features

| Catima feature | Cardholder |
|---|---|
| Cards with store, note, card ID, separate barcode value | ✅ |
| 13 barcode types (Aztec, Codabar, Code 39/93/128, Data Matrix, EAN-8/13, ITF, PDF 417, QR, UPC-A/E) | ✅ via zxing-cpp |
| Barcode text encoding (ISO-8859-1 / UTF-8) | ✅ |
| Balance (points or currency), valid-from and expiry dates | ✅ |
| Card colour, front/back/icon images | ✅ |
| Groups, starring, archive, search, sort | ✅ |
| Scan with the camera | ✅ through the xdg camera portal (PipeWire) |
| Scan from an image or screenshot | ✅ |
| Import and export Catima `.zip` backups, including password-protected ones | ✅ CSV format v1 and v2 |
| Keep the screen on while a barcode is shown | ✅ idle inhibit |
| Maximum screen brightness | ❌ no portal for this on Linux |
| Import from FidMe / Voucher Vault / Loyalty Card Keychain | ❌ not yet |
| pkpass (Apple Wallet) files, Wear OS / Gadgetbridge | ❌ not yet |

Barcodes are drawn with nearest-neighbour scaling, so modules stay sharp at any size.
UPC-A/UPC-E scan results are normalised to what Android's ZXing returns, so card numbers
match those in Catima.

## Move your cards from Android

In Catima: *Menu → Import/Export → Export*. Copy the `.zip` to your phone.
In Cardholder: *Menu → Import Backup…*. Importing the same backup again skips cards you already have.

## Run from source

Dependencies: Python ≥ 3.11, PyGObject, GTK ≥ 4.14, libadwaita ≥ 1.5, GStreamer (base/good + pipewire), zxing-cpp ≥ 3.0, optionally pyzipper.

```sh
pip install --user zxing-cpp pyzipper pytest   # or your distro's packages
meson setup _build && meson test -C _build     # validates desktop/metainfo/schema + unit tests
PYTHONPATH=src python3 -c 'from cardholder.main import main; main()'   # run from the source tree
```

To install system-wide (e.g. natively on postmarketOS/Mobian): `meson setup _build --prefix=/usr && sudo meson install -C _build`.

Screenshots at phone size: `xvfb-run -a python3 tools/screenshots.py /tmp/shots`.

## Flatpak

```sh
flatpak install flathub org.gnome.Sdk//51 org.gnome.Platform//51
flatpak-builder --user --install --force-clean build-dir build-aux/flatpak/io.github.woidboy.Cardholder.json
flatpak run io.github.woidboy.Cardholder
```

Cardholder is built for aarch64 (Linux phones) only. The easiest route is CI: every push builds
`cardholder-aarch64.flatpak` as a workflow artifact. Copy it to the phone and run
`flatpak install cardholder-aarch64.flatpak`. To build on the phone itself, use the
`flatpak-builder` command above.

The sandbox needs no filesystem or device permissions. Files go through the file chooser portal,
and the camera goes through the camera portal. The portal hands over a PipeWire connection, and PipeWire
on the host reads the sensor through its libcamera plugin. Cardholder prefers the libcamera nodes
(back camera first), because phones often also expose the sensor as V4L2 nodes that don't work.
Native installs use the same portal route, and fall back to `libcamerasrc` without a portal.

The host needs PipeWire with its libcamera plugin and xdg-desktop-portal with the Camera portal.
Check with `pw-cli ls Node | grep -B2 -A8 libcamera`. If GNOME Snapshot shows the camera, Cardholder will too.

## Flathub checklist

- [ ] The repo is public at https://github.com/woidboy/cardholder
- [ ] Tag a release (`v0.1.0`) and match `<release>` in the metainfo
- [ ] Retake screenshots on the real app (Flathub prefers them without window controls; a phone screenshot is ideal)
- [ ] `flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest build-aux/flatpak/*.json`
- [ ] `flatpak run --command=flatpak-builder-lint org.flatpak.Builder repo repo`
- [ ] Fork [flathub/flathub](https://github.com/flathub/flathub), branch from `new-pr`, add the manifest, `python3-modules.json`
      and `flathub.json` (limits the build to aarch64; say in the PR that the app targets Linux phones).
      In the submitted manifest, replace the `"type": "dir"` source with
      `{"type": "git", "url": "https://github.com/<user>/cardholder.git", "tag": "v0.1.0", "commit": "<sha>"}`
- [ ] Open the PR against `new-pr` and follow the review

To update the Python dependencies later, rerun `flatpak-pip-generator` or bump the URLs/hashes in `build-aux/flatpak/python3-modules.json`.

## Layout

```
src/cardholder/
  models.py        Card dataclass (fields/units match Catima)
  db.py            SQLite store, Catima column names, images as card_<id>_<kind>.png
  catima_io.py     Catima backup import/export (zip + catima.csv v1/v2, AES via pyzipper)
  barcodes.py      zxing-cpp rendering/decoding, Catima ↔ zxing format names
  widgets.py       CardFace (crisp barcode), CardBadge, image helpers
  window.py        Main window: card list, groups, search, import/export
  card_page.py     Card view and fullscreen barcode
  edit_page.py     Card editor
  scanner.py       Camera scanner (portal → PipeWire → GStreamer → zxing-cpp)
  groups_dialog.py Group management
data/              desktop file, metainfo, GSettings schema, icons, CSS
build-aux/flatpak/ Flatpak manifest + vendored Python modules
tests/             Unit tests, including Catima's own CSV fixtures
```

## Credits

Cardholder was developed with the help of [Claude](https://claude.ai/), an AI assistant by [Anthropic](https://www.anthropic.com/): from the first version and the Flatpak packaging to the Catima backup compatibility, barcode rendering and camera scanning.

## License

GPL-3.0-or-later, like Catima. Test fixtures in `tests/data` are from the Catima project.

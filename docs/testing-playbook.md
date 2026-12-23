# Testing playbook

Manual checks in QGIS 4.x against a local GeoHub stack. Automated coverage: `pytest` for the pure modules and the client (see [development.md](development.md)), and the headless QGIS checks in `scripts/`.

## Manual tests

Run in QGIS 4.x against a local stack, with the plugin installed from
`scripts/make_zip.py` output (*Plugins > Manage and Install Plugins > Install from ZIP*).
Prepare: a dataset with a row/field policy (e.g. only `district = Cikarang`,
only fields `name`, `district`) for a non-owner user who has it shared, and an
API key for that user and one for the owner (*Profil > API key* in GeoHub).

Connect, browse and view:

1. *Plugins > GeoHub > Hubungkan…* with name, portal URL and a valid key →
   "Terhubung sebagai {display_name}"; a *GeoHub* node with the connection
   appears in the Browser panel. *Settings > Options > Authentication* lists a
   "GeoHub - {name}" config of type API Header; the key is not in
   `QGIS3.ini`/`QGIS.ini`.
2. Same dialog with a wrong key → error "API key ditolak oleh server: …", the
   dialog stays open and no connection or auth config is left behind.
3. Same dialog with an unreachable URL → "Tidak dapat menghubungi portal: …".
4. Browser: expand the connection → *Konten Saya* (folders, then datasets
   outside folders), *Dibagikan ke saya*, *Organisasi* each list the expected
   datasets; tables show a table icon and only *Clone untuk edit…*.
5. Right-click a vector dataset → *Tambahkan ke peta* (and double-click) adds
   an OAPIF layer named after the dataset; its features match the web map.
6. Connected as the restricted user, add the policy-restricted dataset → only
   the permitted rows are shown and the attribute table only has the permitted
   columns.
7. Right-click the connection → *Hapus koneksi* removes it from the Browser and
   its auth config from the Auth Manager.

Portal tools (prepare: a team in GeoHub, and a dataset you own):

7a. Browser: *Favorit* lists your favourites; *Organisasi* and *Publik* list
    other users' datasets shared with the organisation or the public, never
    your own.
7b. *Plugins > GeoHub > Cari di GeoHub…* → the dock opens; a keyword finds the
    dataset; double-click adds it to the map; *Semua tipe* also lists maps and
    apps (only *Properti…* and *Buka di portal* are enabled for them).
7c. Right-click a dataset → *Properti…* → change the title, tags and
    *Favorit*, *Save* → the Browser and GeoHub show the new values. As a user
    with view permission the fields are read-only and *Berbagi…* is disabled.
7d. *Berbagi…* → *Publik* + *Terapkan akses* asks for confirmation, then the
    item is public in GeoHub; share with the team as *Edit*, then *Hapus
    berbagi* → GeoHub shows the share appear and disappear.
7e. Layers panel: right-click an OGC layer from GeoHub → *GeoHub* has
    *Properti item GeoHub…*, *Berbagi…*, *Buka di portal* and *Clone untuk
    edit…*; a clone layer has the first three plus the sync actions; other
    layers have none.
7f. Right-click the connection → *Keluar* → the connection shows "Belum
    masuk"; the auth config is gone from the Auth Manager. *Masuk…* with a new
    key → the GeoHub layers in the project load again with the new key. Save
    the project, sign out and in once more, reopen the project → its layers
    load and the message bar says they use the current key.

Clone to GeoPackage (prepare a dataset with points, polygons, one feature
without geometry and one GeometryCollection; a coded-value domain on one field;
a policy that hides one field from the restricted user, who has the dataset
shared with *view* permission; and an imported dataset):

8. Right-click the mixed dataset → *Clone untuk edit…* → the folder defaults to
   `<QGIS profile>/GeoHub`; *Clone* → progress in the task bar, then a group
   named after the dataset with 3 layers `<title>_titik`, `<title>_area`,
   `<title>_tanpa_geometri`; message bar "Clone selesai: 3 layer di …" and
   "1 fitur GeometryCollection tidak di-clone.".
9. Open a feature form → the coded-domain field is a dropdown showing the
   labels; the range field is a spin box; `geohub_id`, `geohub_version`,
   `geohub_geomtype` are not shown in the form or the attribute table; an
   unregistered property is visible but not editable; a required field is
   flagged when left empty.
10. Add a feature → it gets a `geohub_id` UUID automatically (Identify shows it).
11. Connected as the restricted user, clone the same dataset → the hidden field
    is not in the layers; the group is named "<title> (hanya baca)", the layers
    cannot be put into edit mode, and the message bar says "Anda hanya punya
    akses baca ke dataset ini; clone dibuka hanya baca.".
12. Clone the imported dataset → group "<title> (hanya baca)", layers read-only,
    message bar "Diimpor dari sumber data — bisa diedit setelah dilepas dari
    sumber".
13. Cloning the same dataset twice creates a second file (`<title> (2).gpkg`);
    cancelling a clone in the task manager leaves no file behind.

Push, pull, conflicts and re-clone (pending: GUI only; the non-GUI parts are
covered by `scripts/headless_check_task8.py`). Use a writable clone in the
project and Map Studio in GeoHub as "someone else":

14. Add, change and delete a feature, save, *GeoHub > Kirim edit* → summary
    "1 dibuat / 1 diubah / 1 dihapus"; *Yes* → "3 edit terkirim ke GeoHub.";
    the changes are visible in GeoHub and each feature has a history entry.
15. With an edit session open and unsaved changes, *Kirim edit* asks
    "… Simpan edit sekarang?"; *Yes* saves and continues, *No* stops.
16. Edit a feature in Map Studio, then edit the same feature in QGIS and
    *Kirim edit* → the result dialog shows 1 konflik; it is listed in GeoHub
    under *Pengaturan → Konflik sinkron*. *GeoHub > Konflik…* lists it with
    *Milik saya* and *Server* side by side.
17. *Pakai versi server* → the QGIS feature shows the server values and
    nothing is pending. Repeat 16 and choose *Pakai versi saya* → the next
    *Kirim edit* is accepted and GeoHub shows the QGIS values.
18. Edit feature A in Map Studio and feature B in QGIS (saved, not pushed),
    *Ambil terbaru* → A shows the new values, B keeps the local edit; editing
    the same feature on both sides reports a conflict (source *ambil*). A new
    geometry type added in GeoHub appears as a new layer in the clone's group.
19. Make 1 500 edits (e.g. field calculator), *Kirim edit* and disconnect the
    network after the first batch → the result dialog says the push stopped;
    reconnect and *Kirim edit* again → only the remaining edits are sent.
20. Close and reopen QGIS (project saved) with pending edits → *Kirim edit*
    still lists them.
21. As a user whose row policy allows editing only some rows, edit a row
    outside the scope and push → the row is listed as "ditolak (akses)" with
    *Hapus dari salinan lokal*, which removes it from the clone only.
22. Clone an imported dataset, detach it in GeoHub, *Ambil terbaru* → offers
    *Aktifkan edit*; *Yes* makes the layers editable and drops "(hanya baca)"
    from the group name.
23. With a clone made with a read-only key, *Kirim edit* is disabled (menu and
    layer context menu).
24. *Clone ulang* with pending edits → the group is rebuilt from the server
    and the pending edits are still pending (same `geohub_id`s); no `.bak`
    file remains.
25. The layer context menu of a clone layer has *GeoHub > Kirim edit / Ambil
    terbaru / Konflik… / Clone ulang*; other layers do not.
26. Copy/paste a clone feature within its layer, and *Split Features* on a
    clone feature → the new feature gets a new `geohub_id`; saving works.

Vector tiles, publish and Processing:

27. A dataset with 50,000+ features: *Tambahkan ke peta* adds a vector tile
    layer (pan and zoom stay fast; polygons, lines and points are styled). The
    context menu offers *Tambahkan sebagai layer fitur*; a small dataset
    shows *Tambahkan sebagai vector tile*. The same entry exists in the search
    dock and on a GeoHub layer in the Layers panel.
28. Sign out and in again, then reopen a project with a tile layer → it loads
    with the new key (no login prompt).
29. *GeoHub > Publikasikan layer ke GeoHub…* with a polygon layer in another
    CRS, with Z values and a field named `Nama Jalan` → a dataset appears in
    *Konten Saya*; shapes line up with the basemap in the web map, the field
    is `Nama_Jalan`, and the message bar has *Buka di portal*.
30. Publish with only selected features, and with a layer holding a list or
    binary field → only the selection is sent; the dialog names the skipped
    field. A layer without a CRS or a geometry-less table is refused.
31. Publish 5,000+ features and press *Cancel* in the task manager → the
    message says what was already sent; the dataset stays in GeoHub.
32. Drag a vector layer from the Layers panel (or a file from the Browser)
    onto *Konten Saya* → the publish dialog opens with it; dropping on other
    nodes does nothing.
33. Processing toolbox > GeoHub: *Clone dataset* (connection, dataset id,
    folder) adds the group; *Kirim edit* and *Ambil data terbaru* on a clone
    layer report counts in the log; on a normal layer they fail with a clear
    message. Run *Clone dataset* in batch mode for two ids.

Map Studio maps:

34. In GeoHub's Map Studio, save a map with a hosted dataset, an uploaded
    GeoJSON layer with unique-value symbology and labels, a basemap (e.g. ESRI
    satellite) and an XYZ or WMS layer. In QGIS, Browser > *Peta* lists it;
    double-click (or *Buka peta di QGIS*) adds a group of that name with the
    layers in the same order, basemap at the bottom, canvas at the saved view.
35. Opacity, hidden layers, fill/stroke colours, categories and labels match
    the web map; the message bar lists anything not applied (filters, rasters,
    live layers, a dataset you cannot read).
36. The search dock, type *Peta*: the button reads *Buka peta* and opens it too.
37. In QGIS, arrange a project with one GeoHub layer, one local vector layer
    (under 5,000 features) with a categorized style, and an OpenStreetMap XYZ
    layer. *GeoHub > Simpan proyek sebagai peta GeoHub…* lists the layers, then
    the new map opens in Map Studio with the same layers, style, basemap and
    view. A local layer over 5,000 features and a raster are listed as left out.

Language:

38. *Settings > Options > General > Override system locale* = American English,
    restart QGIS → menus, Browser nodes, dialogs, messages and the Processing
    algorithms are in English. Set it to Indonesian and restart → Indonesian.

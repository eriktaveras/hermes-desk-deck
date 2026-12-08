# CrowDeck Advance V1.5 enclosure

Designed for the **[Elecrow CrowPanel Advance 7-inch V1.5](https://www.elecrow.com/display/esp-hmi-display/esp32-hmi-display-advance-series.html?idd=5)**. Units are millimeters.
The engraved **Erik Taveras** name is intentionally included, with the author's permission.

| File | Purpose |
| --- | --- |
| [bezel-erik-taveras.stl](stl/bezel-erik-taveras.stl) | Front bezel with engraved author name; 204.9 × 132.4 × 4.4 mm |
| [tray.stl](stl/tray.stl) | Rear electronics tray |
| [stand.stl](stl/stand.stl) | Desktop stand |
| [fit-coupon.stl](stl/fit-coupon.stl) | Small mechanical fit check |
| [fit-usb-coupon.stl](stl/fit-usb-coupon.stl) | USB clearance check |
| [engraving-coupon.stl](stl/engraving-coupon.stl) | Small lettering/engraving test |
| [CrowDeck-Advance-V15-Erik-Taveras.3mf](3mf/CrowDeck-Advance-V15-Erik-Taveras.3mf) | Editable slicer project with all six meshes, placements and print settings |

The 3MF retains the source project's **Elegoo Centauri Carbon 2 / 0.4 mm nozzle /
0.20 mm layer** presets. It contains **no sliced G-code**, connection settings,
printer serial number, previews or local source paths. Open it as a project in a
compatible Orca/Elegoo slicer; select your own printer, material and bed before
slicing. Other slicers can import the separate STLs. Check the complete plate
layout: fit/engraving coupons are separate test objects, not assembly parts.

Print the fit coupons first and check your actual PCB revision, USB connector,
fasteners and screen clearance. Confirm mesh orientation and supports in the
slicer. These exports have been checked for mesh integrity and matching geometry;
the public export has not been newly printed as part of this release.

`manifest.json` records triangle counts, dimensions and SHA-256 checksums.
The public STLs are extracted from the same 3MF meshes. The source slicer file
is not stored in this repository. To regenerate from your own source file:

```sh
python tools/export_models.py /path/to/your-project.3mf
```

Geometry and project code are distributed under the repository's MIT license.
